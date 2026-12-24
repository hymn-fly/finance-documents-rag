from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal, cast

from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from parsing.chunking import chunk_document
from graph.schemas import (
    DocumentParseGraphState,
    DocumentParseGraphUpdate,
    LlmPageExtractionRequest,
    PageExtraction,
)
from parsing.llm_page_extraction import extract_page_text_with_llm, log_pages_requiring_llm_recovery
from parsing.ocr_cache import get_cached_ocr_page_text, load_document_ocr_cache
from parsing.parse_judgement import judge_page, judge_parsed_result
from parsing.parsers import PDF_PAGE_REPARSERS, count_pdf_pages, parse_document_with_default_parser
from parsing.text_quality import compute_text_quality_metrics, strip_markdown_table_syntax
from schemas import DocReport, DocumentRecord, PageExtractor, PageReport, PageVerdict, ParseResult

LLM_PAGE_WORKERS = 4

type TerminalRoute = Literal["chunk", "fail"]
type RecoveryRoute = Literal["reparse", "ocr"]


def parse_default(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    return {"default_parse_result": parse_document_with_default_parser(state["document"])}


def build_default_page_extractions(
    result: ParseResult, report: DocReport, *, is_pdf: bool,
) -> dict[int, PageExtraction]:
    pages: dict[int, PageExtraction] = {}
    for page_report in report.page_reports:
        # Older ParseResult objects may only carry the document-level parser name.
        index = page_report.page - 1
        extractor = result.page_extractors[index] if result.page_extractors else cast(PageExtractor, result.parser_name)
        status = page_report.verdict
        reasons = page_report.reasons

        # Only PDFs can use page recovery.
        if not is_pdf and status in ("reparse", "ocr"):
            status = "fail"
            reasons = [*reasons, "PDF가 아닌 파일의 페이지 복구 미지원"]

        pages[page_report.page] = PageExtraction(
            page=page_report.page, text=result.page_texts[index], extractor=extractor,
            attempted_extractors=[extractor], reading_order=page_report.reading_order,
            status=status, reasons=reasons,
        )

    return pages


def judge_default(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    # Convert the default judgement into the graph's per-page state.
    document = state["document"]
    result = state["default_parse_result"]
    report = judge_parsed_result(document, result)
    is_pdf = document.path.suffix.lower() == ".pdf"
    if result.succeeded or not is_pdf:
        return {"default_report": report, "pages": build_default_page_extractions(result, report, is_pdf=is_pdf)}

    # A failed PDF parser can still leave the physical page count readable.
    try:
        page_count = count_pdf_pages(document.path)
    except Exception as error:
        return {
            "default_report": report, "pages": {},
            "failure_reasons": [f"PDF 페이지 수 확인 실패: {type(error).__name__}: {error}"],
        }

    # Give each page its original number before starting recovery.
    extractor = cast(PageExtractor, result.parser_name)
    return {
        "default_report": report,
        "pages": {
            page: PageExtraction(
                page=page, text="", extractor=extractor, attempted_extractors=[extractor],
                reading_order=None, status="reparse", reasons=report.reasons,
            )
            for page in range(1, page_count + 1)
        },
    }


def get_pages_with_status(state: DocumentParseGraphState, status: PageVerdict) -> list[PageExtraction]:
    return [page for page in sorted(state["pages"].values(), key=lambda item: item.page) if page.status == status]


def route_after_default_judge(state: DocumentParseGraphState) -> TerminalRoute | list[RecoveryRoute]:
    statuses = {page.status for page in state["pages"].values()}
    recovery_routes: list[RecoveryRoute] = []
    if "reparse" in statuses:
        recovery_routes.append("reparse")
    if "ocr" in statuses:
        recovery_routes.append("ocr")

    return recovery_routes or route_after_llm_fallback(state)


def route_after_recovery(state: DocumentParseGraphState) -> Literal["llm"] | TerminalRoute:
    if any(page.status == "llm" for page in state["pages"].values()):
        return "llm"

    return route_after_llm_fallback(state)


def route_after_llm_fallback(state: DocumentParseGraphState) -> TerminalRoute:
    return "chunk" if any(page.status == "pass" for page in state["pages"].values()) else "fail"


def judge_recovered_page_text(
    page: PageExtraction, extractor: PageExtractor, text: str | None, *,
    next_status: Literal["llm", "fail"], missing_reason: str,
) -> PageExtraction:
    # Require text even for short pages that the default judge might treat as blank.
    if text is None:
        status, reasons = next_status, [missing_reason]
    else:
        verdict, reasons = judge_page(compute_text_quality_metrics(text.strip()), has_image=True)
        status = "pass" if verdict == "pass" else next_status
        reasons = [f"{extractor}: {reason}" for reason in reasons]

    # Preserve the previous extraction until a candidate passes judgement.
    updates = {
        "attempted_extractors": [*page.attempted_extractors, extractor],
        "status": status,
        "reasons": [*page.reasons, *reasons],
    }
    if status == "pass":
        updates.update(text=text, extractor=extractor, reading_order=None)

    return page.model_copy(update=updates)


def reparse_pdf_page(state: DocumentParseGraphState, page: PageExtraction) -> PageExtraction:
    # Try each parser on the original page and keep going after extraction errors.
    pdf_path = state["document"].path
    for extractor, extract in PDF_PAGE_REPARSERS:
        try:
            text = extract(pdf_path, page.page)
        except Exception as error:
            page = judge_recovered_page_text(
                page, extractor, None, next_status="llm",
                missing_reason=f"{extractor}: {type(error).__name__}: {error}",
            )
            continue

        # Stop at the first candidate accepted by the quality judge.
        page = judge_recovered_page_text(page, extractor, text, next_status="llm", missing_reason="")
        if page.status == "pass":
            break

    return page


def reparse_pages(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    return {"pages": {page.page: reparse_pdf_page(state, page) for page in get_pages_with_status(state, "reparse")}}


def ocr_pages(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    # Read and verify the document cache once for all selected pages.
    cache = load_document_ocr_cache(state["document"])
    missing_reason = "사용 가능한 OCR 캐시 없음" if cache is None else "OCR 캐시에 해당 페이지 없음"

    return {"pages": {
        page.page: judge_recovered_page_text(
            page, "ocr_cache", get_cached_ocr_page_text(cache, page.page),
            next_status="llm", missing_reason=missing_reason,
        )
        for page in get_pages_with_status(state, "ocr")
    }}


def merge_recovery_results(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    return {}


def recover_page_with_llm(document: DocumentRecord, page: PageExtraction) -> PageExtraction:
    request = LlmPageExtractionRequest(
        doc_id=document.doc_id, pdf_path=document.path, page=page.page, reasons=page.reasons,
    )

    # One failed request must not stop the other pages or documents.
    try:
        text = extract_page_text_with_llm(request)
    except Exception as error:
        return judge_recovered_page_text(
            page, "llm", None, next_status="fail", missing_reason=f"llm: {type(error).__name__}: {error}",
        )

    return judge_recovered_page_text(page, "llm", text, next_status="fail", missing_reason="")


def llm_fallback(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    # Log the full list once before making individual requests.
    document = state["document"]
    pages = get_pages_with_status(state, "llm")
    log_pages_requiring_llm_recovery(document.doc_id, pages)

    # Each page takes several seconds of network wait, so request a few at once.
    with ThreadPoolExecutor(max_workers=LLM_PAGE_WORKERS) as executor:
        recovered_pages = list(executor.map(lambda page: recover_page_with_llm(document, page), pages))

    return {"pages": {page.page: page for page in recovered_pages}}


def build_final_parse_result(state: DocumentParseGraphState) -> ParseResult:
    # Keep empty slots for excluded pages so chunk offsets use physical page numbers.
    pages = sorted(state["pages"].values(), key=lambda page: page.page)
    page_texts = [page.text if page.status == "pass" else "" for page in pages]
    succeeded = any(page.status == "pass" for page in pages)
    default_result = state["default_parse_result"]

    return ParseResult(
        doc_id=default_result.doc_id, parser_name=default_result.parser_name, succeeded=succeeded,
        page_texts=page_texts, page_reading_orders=[page.reading_order for page in pages],
        page_extractors=[page.extractor for page in pages], total_chars=sum(map(len, page_texts)),
        elapsed_seconds=default_result.elapsed_seconds,
        error_message=" | ".join(state.get("failure_reasons", [])),
    )


def chunk(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    result = build_final_parse_result(state)
    usable_pages = {page.page for page in get_pages_with_status(state, "pass")}

    return {
        "final_parse_result": result,
        "chunks": chunk_document(state["document"], result, usable_pages=usable_pages),
    }


def fail(state: DocumentParseGraphState) -> DocumentParseGraphUpdate:
    # Keep document-level errors even when the source could not yield any pages.
    reasons = ["통과 페이지 없음"]
    if not state["default_parse_result"].succeeded or not state["pages"]:
        reasons.extend(state["default_report"].reasons)
    reasons.extend(state.get("failure_reasons", []))
    failed_pages = get_pages_with_status(state, "fail")
    if failed_pages:
        reasons.append(f"복구 실패 {len(failed_pages)}쪽")

    # Emit an empty chunk list and keep the same result shape as the success path.
    print(f"[PARSE FAILED] {state['document'].doc_id}: {' | '.join(reasons)}")
    return {
        "failure_reasons": reasons,
        "final_parse_result": build_final_parse_result({**state, "failure_reasons": reasons}),
        "chunks": [],
    }


def build_final_page_report(page: PageExtraction, default_report: PageReport | None) -> PageReport:
    text = strip_markdown_table_syntax(page.text) if page.reading_order else page.text

    return PageReport(
        page=page.page, reading_order=page.reading_order, verdict=page.status, reasons=page.reasons,
        metrics=compute_text_quality_metrics(text), extractor=page.extractor,
        attempted_extractors=page.attempted_extractors,
        has_image=default_report.has_image if default_report else False,
        image_count=default_report.image_count if default_report else 0,
    )


def build_final_document_report(state: DocumentParseGraphState) -> DocReport:
    # Keep image evidence from the default judgement and add final extraction provenance.
    default_report = state["default_report"]
    original_pages = {page.page: page for page in default_report.page_reports}
    final_pages = [
        build_final_page_report(page, original_pages.get(page.page))
        for page in sorted(state["pages"].values(), key=lambda page: page.page)
    ]

    # A document succeeds when at least one page is usable.
    usable_page_count = sum(page.verdict == "pass" for page in final_pages)
    failed_page_count = len(final_pages) - usable_page_count
    reasons = state.get("failure_reasons", [])
    if usable_page_count and failed_page_count:
        reasons = [f"복구 실패 {failed_page_count}쪽"]

    return DocReport(
        doc_id=default_report.doc_id, parser_name=default_report.parser_name,
        verdict="pass" if usable_page_count else "fail", reasons=reasons,
        usable_page_count=usable_page_count, reparse_page_count=0, ocr_page_count=0, page_reports=final_pages,
    )


def build_document_parse_graph() -> CompiledStateGraph:
    # Register stage nodes and defer the recovery join until all selected branches finish.
    graph = StateGraph(DocumentParseGraphState)
    graph.add_node(parse_default)
    graph.add_node(judge_default)
    graph.add_node(reparse_pages)
    graph.add_node(ocr_pages)
    graph.add_node(merge_recovery_results, defer=True)
    graph.add_node(llm_fallback)
    graph.add_node(chunk)
    graph.add_node(fail)

    # Map route decisions to node names, with a shared join for both recovery branches.
    terminal_routes = {"chunk": "chunk", "fail": "fail"}
    graph.add_edge(START, "parse_default")
    graph.add_edge("parse_default", "judge_default")
    graph.add_conditional_edges("judge_default", route_after_default_judge, {
        **terminal_routes, "reparse": "reparse_pages", "ocr": "ocr_pages",
    })
    graph.add_edge("reparse_pages", "merge_recovery_results")
    graph.add_edge("ocr_pages", "merge_recovery_results")
    graph.add_conditional_edges("merge_recovery_results", route_after_recovery, {
        **terminal_routes, "llm": "llm_fallback",
    })
    graph.add_conditional_edges("llm_fallback", route_after_llm_fallback, terminal_routes)
    graph.add_edge("chunk", END)
    graph.add_edge("fail", END)

    return graph.compile()
    

if __name__ == "__main__":
    graph = build_document_parse_graph()
    image_path = Path("parse_graph.png")

    graph.get_graph().draw_mermaid_png(output_file_path=str(image_path))
    print(f"Saved graph image to {image_path.resolve()}")
