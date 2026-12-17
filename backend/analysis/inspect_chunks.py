"""Print chunks of one document from chunks.jsonl, one at a time, to eyeball chunking quality.

Usage:
  uv run python backend/analysis/inspect_chunks.py DOC_ID [START [END]] [--no-pause] [--chunks-path PATH]

START / END are 0-based positions of the chunk within the document (in file order),
with END exclusive, like a Python slice: `DOC_ID 3 6` shows chunks 3, 4, 5.
  - START omitted -> 0       - END omitted -> START + 1 (just one chunk)
  - `DOC_ID` only            -> chunk 0 and the document's chunk count
Between chunks it waits for Enter (q + Enter quits). With --no-pause, or when stdout is
not a terminal, all chunks in the range are printed at once.
"""
import argparse
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from parsing.chunking import CHUNKS_JSONL_PATH  # noqa: E402
from schemas import Chunk  # noqa: E402

DIVIDER = "=" * 80


def load_chunks_of_document(chunks_path: Path, doc_id: str) -> list[Chunk]:
    document_chunks: list[Chunk] = []

    # keep file order, so the index matches the chunk's position within the document
    with chunks_path.open(encoding="utf-8") as chunks_file:
        for line in chunks_file:
            if not line.strip():
                continue
            chunk_record = json.loads(line)
            if chunk_record["doc_id"] == doc_id:
                document_chunks.append(Chunk(**chunk_record))

    return document_chunks


def list_doc_ids_in_chunks_file(chunks_path: Path) -> list[str]:
    doc_ids: list[str] = []

    with chunks_path.open(encoding="utf-8") as chunks_file:
        for line in chunks_file:
            if not line.strip():
                continue
            doc_id = json.loads(line)["doc_id"]
            if not doc_ids or doc_ids[-1] != doc_id:
                doc_ids.append(doc_id)

    return doc_ids


def format_chunk_for_display(chunk: Chunk, chunk_index: int, chunk_count: int) -> str:
    article_label = f"{chunk.article} {chunk.article_title}".strip() or "(조항 없음)"
    page_label = str(chunk.page_start) if chunk.page_start == chunk.page_end else f"{chunk.page_start}-{chunk.page_end}"

    header_lines = [
        DIVIDER,
        f"[{chunk_index}/{chunk_count - 1}] {chunk.chunk_id}",
        f"article: {article_label} | seq: {chunk.seq} | pages: {page_label} | chars: {chunk.n_chars} (len={len(chunk.text)})",
        f"meta: {json.dumps(chunk.meta, ensure_ascii=False)}",
        "-" * 80,
    ]

    return "\n".join(header_lines) + "\n" + chunk.text


def ask_whether_to_continue() -> bool:
    try:
        user_answer = input("\n[Enter] next / [q] quit > ")
    except EOFError:
        return False

    return user_answer.strip().lower() != "q"


def parse_command_line_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    argument_parser.add_argument("doc_id")
    argument_parser.add_argument("start", nargs="?", type=int, default=0, help="0-based first chunk index (default 0)")
    argument_parser.add_argument("end", nargs="?", type=int, default=None, help="0-based end index, exclusive (default start+1)")
    argument_parser.add_argument("--no-pause", action="store_true", help="print the whole range without waiting for Enter")
    argument_parser.add_argument("--chunks-path", type=Path, default=CHUNKS_JSONL_PATH)

    return argument_parser.parse_args()


def main() -> None:
    command_line_arguments = parse_command_line_arguments()

    # load this document's chunks
    document_chunks = load_chunks_of_document(command_line_arguments.chunks_path, command_line_arguments.doc_id)
    if not document_chunks:
        known_doc_ids = list_doc_ids_in_chunks_file(command_line_arguments.chunks_path)
        sys.exit(f"no chunks for doc_id '{command_line_arguments.doc_id}'. available doc_ids:\n  " + "\n  ".join(known_doc_ids))

    # resolve and validate the index range
    chunk_count = len(document_chunks)
    start_index = command_line_arguments.start
    end_index = command_line_arguments.end if command_line_arguments.end is not None else start_index + 1
    if not 0 <= start_index < chunk_count:
        sys.exit(f"start index {start_index} out of range: '{command_line_arguments.doc_id}' has {chunk_count} chunks (0..{chunk_count - 1})")
    end_index = min(end_index, chunk_count)
    if end_index <= start_index:
        sys.exit(f"empty range: start={start_index}, end={end_index}")

    # print chunks one by one
    should_pause = not command_line_arguments.no_pause and sys.stdout.isatty()
    print(f"{command_line_arguments.doc_id}: {chunk_count} chunks, showing [{start_index}, {end_index})")
    for chunk_index in range(start_index, end_index):
        print(format_chunk_for_display(document_chunks[chunk_index], chunk_index, chunk_count))

        is_last_chunk_in_range = chunk_index == end_index - 1
        if should_pause and not is_last_chunk_in_range and not ask_whether_to_continue():
            break


if __name__ == "__main__":
    main()
