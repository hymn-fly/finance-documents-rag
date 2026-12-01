"""Parse and chunk every file listed in data/documents.csv.

Usage: uv run python src/run_parse_documents.py [--only DOC_ID ...] [--output PATH]
Outputs: data/parsed/<doc_id>_<parser_name>.txt, data/parsed/parse_summary.csv,
data/parsed/parse_report.csv, data/parsed/parse_page_report.csv, and the chunks JSONL file.
The default chunks JSONL path is src/data/chunks/chunks.jsonl.
"""
import argparse
import csv
from collections import Counter
from pathlib import Path

from parsing.chunking import CHUNKS_JSONL_PATH, save_chunks_to_jsonl
from graph.parse_graph import build_document_parse_graph, build_final_document_report
from parsing.parse_judgement import save_parse_page_report_csv, save_parse_report_csv
from schemas import Chunk, DocReport, DocumentRecord, DocumentRunReport, ParseResult

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DOCUMENTS_CSV_PATH = PROJECT_ROOT / "data" / "documents.csv"
PARSED_OUTPUT_DIR = PROJECT_ROOT / "data" / "parsed"
PAGE_SEPARATOR = "\n\n----- page break -----\n\n"

def load_document_records_from_csv(csv_path: Path) -> list[DocumentRecord]:
    with csv_path.open(encoding="utf-8-sig", newline="") as csv_file:
        csv_rows = list(csv.DictReader(csv_file))

    return [
        DocumentRecord(**{**row, "path": PROJECT_ROOT / row["path"]})
        for row in csv_rows
    ]


def save_parse_result_text(parse_result: ParseResult) -> None:
    output_path = PARSED_OUTPUT_DIR / f"{parse_result.doc_id}_{parse_result.parser_name}.txt"
    output_path.parent.mkdir(parents=True, exist_ok=True)

    output_path.write_text(PAGE_SEPARATOR.join(parse_result.page_texts), encoding="utf-8")


def save_parse_summary_csv(parse_results: list[ParseResult]) -> None:
    PARSED_OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    with (PARSED_OUTPUT_DIR / "parse_summary.csv").open("w", encoding="utf-8-sig", newline="") as summary_file:
        summary_writer = csv.writer(summary_file)
        summary_writer.writerow(["doc_id", "parser", "succeeded", "pages", "chars", "seconds", "error"])

        for result in parse_results:
            summary_writer.writerow([
                result.doc_id, result.parser_name, result.succeeded, len(result.page_texts),
                result.total_chars, f"{result.elapsed_seconds:.2f}", result.error_message,
            ])


def log_document_result(parse_result: ParseResult, report: DocReport, chunk_count: int) -> None:
    reasons = " | ".join(report.reasons) or "기준 충족"
    print(f"[JUDGE] {report.doc_id}: {report.verdict} ({reasons})")

    status = "OK  " if parse_result.succeeded else "FAIL"
    print(f"[{status}] {parse_result.doc_id} / {parse_result.parser_name}: {parse_result.total_chars} chars, "
          f"{parse_result.elapsed_seconds:.1f}s, {chunk_count} chunks {parse_result.error_message}".rstrip())


def log_verdict_distribution(doc_reports: list[DocReport]) -> None:
    counts = Counter(report.verdict for report in doc_reports)
    verdict_counts = ", ".join(f"{verdict}={counts[verdict]}" for verdict in ("pass", "reparse", "ocr", "fail"))

    print(f"[JUDGE SUMMARY] {len(doc_reports)} documents: {verdict_counts}")


def main() -> None:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--only", nargs="*", help="parse only these doc_ids")
    argument_parser.add_argument(
        "--output", type=Path, default=CHUNKS_JSONL_PATH, metavar="PATH", help="chunks JSONL output path",
    )
    command_line_arguments = argument_parser.parse_args()

    # load records, optionally filtered by doc_id
    documents = load_document_records_from_csv(DOCUMENTS_CSV_PATH)
    if command_line_arguments.only:
        documents = [doc for doc in documents if doc.doc_id in command_line_arguments.only]

    # Parse, judge and chunk each available document once.
    graph = build_document_parse_graph()
    run_reports: list[DocumentRunReport] = []
    all_chunks: list[Chunk] = []
    for document in documents:
        if not document.path.exists():
            print(f"[SKIP] {document.doc_id}: file not found ({document.path.name})")
            continue

        state = graph.invoke({"document": document})
        parse_result = state["final_parse_result"]
        report = build_final_document_report(state)
        document_chunks = state["chunks"]
        if parse_result.succeeded:
            save_parse_result_text(parse_result)

        # Keep both initial recovery assignments and final outcomes for the reports.
        run_reports.append(DocumentRunReport(
            parse_result, report, len(document_chunks), state["default_report"],
        ))
        all_chunks.extend(document_chunks)
        log_document_result(parse_result, report, len(document_chunks))

    # Replace the batch outputs after processing the selected documents.
    doc_judgements = [run_report.judgement for run_report in run_reports]
    save_parse_summary_csv([run_report.parse_result for run_report in run_reports])
    save_parse_report_csv(run_reports, PARSED_OUTPUT_DIR / "parse_report.csv")
    save_parse_page_report_csv(doc_judgements, PARSED_OUTPUT_DIR / "parse_page_report.csv")
    save_chunks_to_jsonl(all_chunks, output_path=command_line_arguments.output)
    log_verdict_distribution(doc_judgements)


if __name__ == "__main__":
    main()
