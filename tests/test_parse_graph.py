import json
from hashlib import sha256
from threading import Barrier

import pymupdf
import pytest

from graph import parse_graph
from graph.schemas import PageExtraction
from parsing import ocr_cache, parse_judgement
from parsing.parsers import DEFAULT_PDF_PARSER_NAME
from parsing.schemas import PageImageInfo
from schemas import DocumentRecord, ParseResult

GOOD_TEXT = "제11조(보험수익자의 지정) 보험수익자는 계약자가 정할 수 있습니다."
BROKEN_TEXT = "(cid:23)" * 5


# 페이지 상태 조합에 따라 최초 판정이 복구 분기 또는 종료 노드를 선택하는지 확인
@pytest.mark.parametrize(("statuses", "expected"), [
    ([], "fail"),
    (["fail"], "fail"),
    (["pass", "fail"], "chunk"),
    (["reparse"], ["reparse"]),
    (["ocr"], ["ocr"]),
    (["pass", "reparse", "ocr"], ["reparse", "ocr"]),
])
def test_route_default(statuses, expected):
    assert parse_graph.route_after_default_judge(make_route_state(statuses)) == expected


# 복구 후 LLM 대상이 우선하며, 없으면 통과 여부에 따라 종료하는지 확인
@pytest.mark.parametrize(("statuses", "expected"), [
    (["pass", "llm"], "llm"), (["pass", "fail"], "chunk"), (["fail"], "fail"),
])
def test_route_recovery(statuses, expected):
    assert parse_graph.route_after_recovery(make_route_state(statuses)) == expected


# LLM 이후 통과 페이지가 하나 이상일 때만 청킹으로 가는지 확인
@pytest.mark.parametrize(("statuses", "expected"), [(["pass", "fail"], "chunk"), (["fail"], "fail")])
def test_route_llm(statuses, expected):
    assert parse_graph.route_after_llm_fallback(make_route_state(statuses)) == expected


def make_route_state(statuses):
    return {"pages": {
        number: PageExtraction(
            page=number, status=status, text="", reasons=[], reading_order=None,
            extractor="plain_text", attempted_extractors=["plain_text"],
        )
        for number, status in enumerate(statuses, start=1)
    }}


def mock_default_parser(monkeypatch, document, texts, *, image_pages=()):
    extractor = DEFAULT_PDF_PARSER_NAME if document.path.suffix == ".pdf" else "plain_text"
    result = ParseResult(
        doc_id=document.doc_id, parser_name=extractor, succeeded=True, page_texts=texts,
        page_extractors=[extractor] * len(texts),
    )
    monkeypatch.setattr(parse_graph, "parse_document_with_default_parser", lambda document: result)
    monkeypatch.setattr(parse_judgement, "detect_page_visual_objects", lambda path: [
        PageImageInfo(page=page, has_image=page in image_pages, image_count=int(page in image_pages))
        for page in range(1, len(texts) + 1)
    ])


def write_test_cache(monkeypatch, document, tmp_path, pages):
    monkeypatch.setattr(ocr_cache, "OCR_CACHE_DIR", tmp_path)

    cache_path = tmp_path / f"{document.doc_id}.json"
    cache_path.write_text(json.dumps({
        "source_sha256": sha256(document.path.read_bytes()).hexdigest(),
        "pages": {str(number): {"text": text} for number, text in pages.items()},
    }))


def invoke_parse_graph(document):
    return parse_graph.build_document_parse_graph().invoke({"document": document})


# 통과 페이지만 있으면 복구를 거치지 않고 바로 청킹하는지 확인
def test_graph_pass(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="pass", format="pdf", path=tmp_path / "pass.pdf")
    mock_default_parser(monkeypatch, document, [GOOD_TEXT])

    updates = list(parse_graph.build_document_parse_graph().stream({"document": document}))

    assert [next(iter(update)) for update in updates] == ["parse_default", "judge_default", "chunk"]
    assert updates[-1]["chunk"]["chunks"][0].text.strip() == GOOD_TEXT


# 재추출 예외와 품질 불합격 후 마지막 파서가 통과하면 그 결과로 청킹하는지 확인
def test_graph_reparse(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="reparse", format="pdf", path=tmp_path / "reparse.pdf")
    mock_default_parser(monkeypatch, document, [BROKEN_TEXT])

    def fail_to_extract(path, page):
        raise ValueError("parser failed")

    monkeypatch.setattr(parse_graph, "PDF_PAGE_REPARSERS", (
        ("pdfplumber_layout", fail_to_extract),
        ("pymupdf", lambda path, page: ""),
        ("pypdf", lambda path, page: GOOD_TEXT),
    ))

    state = invoke_parse_graph(document)

    assert state["chunks"][0].text.strip() == GOOD_TEXT
    assert state["pages"][1].extractor == "pypdf"
    assert state["pages"][1].attempted_extractors == [
        DEFAULT_PDF_PARSER_NAME, "pdfplumber_layout", "pymupdf", "pypdf",
    ]
    assert any("parser failed" in reason for reason in state["pages"][1].reasons)


# OCR 대상 페이지가 유효한 캐시로 복구되면 청킹에 포함되는지 확인
def test_graph_ocr(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="ocr", format="pdf", path=tmp_path / "ocr.pdf")
    document.path.write_bytes(b"test source")
    mock_default_parser(monkeypatch, document, [""], image_pages=[1])
    write_test_cache(monkeypatch, document, tmp_path, {1: GOOD_TEXT})

    state = invoke_parse_graph(document)

    assert state["chunks"][0].text.strip() == GOOD_TEXT
    assert state["pages"][1].attempted_extractors == [DEFAULT_PDF_PARSER_NAME, "ocr_cache"]
    assert state["final_parse_result"].page_extractors == ["ocr_cache"]


# 재추출과 OCR 분기가 병렬로 실행되고 두 결과를 합친 뒤 합류가 한 번만 실행되는지 확인
def test_graph_parallel_merge(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="parallel", format="pdf", path=tmp_path / "parallel.pdf")
    document.path.write_bytes(b"test source")
    mock_default_parser(monkeypatch, document, [BROKEN_TEXT, ""], image_pages=[2])
    write_test_cache(monkeypatch, document, tmp_path, {2: GOOD_TEXT})
    branches_running = Barrier(2, timeout=5)

    def extract_reparse_page(path, page):
        branches_running.wait()

        return GOOD_TEXT

    def load_ocr_cache(document):
        branches_running.wait()

        return ocr_cache.load_document_ocr_cache(document)

    monkeypatch.setattr(parse_graph, "PDF_PAGE_REPARSERS", (("pdfplumber_layout", extract_reparse_page),))
    monkeypatch.setattr(parse_graph, "load_document_ocr_cache", load_ocr_cache)

    updates = list(parse_graph.build_document_parse_graph().stream({"document": document}))

    assert sum("merge_recovery_results" in update for update in updates) == 1
    assert updates[-1]["chunk"]["final_parse_result"].page_extractors == ["pdfplumber_layout", "ocr_cache"]


# 짧은 OCR과 LLM 결과는 제외하고, LLM이 복구한 페이지는 원래 번호로 청킹하는지 확인
def test_graph_partial_llm(monkeypatch, tmp_path, capsys):
    document = DocumentRecord(doc_id="partial", format="pdf", path=tmp_path / "partial.pdf")
    document.path.write_bytes(b"test source")
    mock_default_parser(monkeypatch, document, [GOOD_TEXT, "", ""], image_pages=[2, 3])
    write_test_cache(monkeypatch, document, tmp_path, {2: "짧음"})
    requests = []

    def extract_llm_page(request):
        requests.append(request)

        return "짧음" if request.page == 2 else GOOD_TEXT

    monkeypatch.setattr(parse_graph, "extract_page_text_with_llm", extract_llm_page)

    state = invoke_parse_graph(document)

    # Pages are requested in parallel, so the call order is not fixed.
    assert sorted((request.doc_id, request.pdf_path, request.page) for request in requests) == [
        (document.doc_id, document.path, 2), (document.doc_id, document.path, 3),
    ]
    assert "[LLM NEEDED] partial: pages [2, 3]" in capsys.readouterr().out
    assert [page.status for page in state["pages"].values()] == ["pass", "fail", "pass"]
    assert [(chunk.page_start, chunk.page_end) for chunk in state["chunks"]] == [(1, 1), (3, 3)]
    assert state["final_parse_result"].page_texts == [GOOD_TEXT, "", GOOD_TEXT]
    assert state["pages"][3].extractor == "llm"


# OCR 캐시가 없고 LLM 호출도 실패하면 사유를 남기고 fail 노드에서 종료하는지 확인
def test_graph_fail(monkeypatch, tmp_path, capsys):
    document = DocumentRecord(doc_id="fail", format="pdf", path=tmp_path / "fail.pdf")
    mock_default_parser(monkeypatch, document, [""], image_pages=[1])
    monkeypatch.setattr(ocr_cache, "OCR_CACHE_DIR", tmp_path)

    state = invoke_parse_graph(document)

    assert state["pages"][1].status == "fail"
    assert any(reason.startswith("llm: RuntimeError") for reason in state["pages"][1].reasons)
    assert not state["final_parse_result"].succeeded
    assert state["chunks"] == []
    assert "통과 페이지 없음" in state["failure_reasons"]
    assert "[PARSE FAILED] fail" in capsys.readouterr().out


# PDF가 아닌 파일의 불량 쪽을 복구 단계 없이 제외하는지 확인
def test_graph_non_pdf(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="text", format="text", path=tmp_path / "test.txt")
    mock_default_parser(monkeypatch, document, [BROKEN_TEXT, GOOD_TEXT])

    state = invoke_parse_graph(document)

    assert [page.status for page in state["pages"].values()] == ["fail", "pass"]
    assert state["pages"][1].attempted_extractors == ["plain_text"]
    assert [(chunk.page_start, chunk.page_end) for chunk in state["chunks"]] == [(2, 2)]


# 기본 PDF 파싱에 실패해도 실제 PDF 쪽 수를 읽어 모든 쪽을 재추출하는지 확인
def test_graph_default_pdf_error(monkeypatch, tmp_path):
    document = DocumentRecord(doc_id="default-error", format="pdf", path=tmp_path / "test.pdf")
    with pymupdf.open() as pdf:
        for text in ("First PDF page with searchable text.", "Second PDF page with searchable text."):
            pdf.new_page().insert_text((72, 72), text)
        pdf.save(document.path)
    monkeypatch.setattr(parse_graph, "parse_document_with_default_parser", lambda document: ParseResult(
        doc_id=document.doc_id, parser_name=DEFAULT_PDF_PARSER_NAME, succeeded=False, error_message="default failed",
    ))

    state = invoke_parse_graph(document)

    assert state["final_parse_result"].succeeded
    assert list(state["pages"]) == [1, 2]
    assert state["final_parse_result"].page_extractors == ["pdfplumber_layout", "pdfplumber_layout"]
    assert all(page.status == "pass" for page in state["pages"].values())


# 손상된 PDF의 쪽 수를 셀 수 없으면 두 단계의 오류와 함께 실패로 기록하는지 확인
def test_graph_unreadable_pdf(tmp_path):
    document = DocumentRecord(doc_id="unreadable", format="pdf", path=tmp_path / "test.pdf")
    document.path.write_bytes(b"not a PDF")

    state = invoke_parse_graph(document)

    assert not state["final_parse_result"].succeeded
    assert state["pages"] == {}
    assert state["chunks"] == []
    assert any(reason.startswith("파싱 실패:") for reason in state["failure_reasons"])
    assert any(reason.startswith("PDF 페이지 수 확인 실패:") for reason in state["failure_reasons"])
