"""Embed chunks with Cloudflare bge-m3 and index them into a local Qdrant collection.

Usage:
  uv run python backend/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...]
  uv run python backend/run_index_chunks.py --delete-doc DOC_ID ...

Each document found in the chunks file replaces its previous points (delete by doc_id, then upsert).
Documents absent from the chunks file are left untouched; remove them explicitly with --delete-doc.
Requires CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN in the environment or .env.
"""
import argparse
from pathlib import Path

from dotenv import load_dotenv
from qdrant_client import QdrantClient

from parsing.chunking import CHUNKS_JSONL_PATH, load_chunks_from_jsonl
from index.cloudflare_client import load_cloudflare_credentials_from_env
from index.cloudflare_embedding import embed_texts_with_cloudflare_bge_m3
from index.qdrant_store import (
    DEFAULT_COLLECTION_NAME,
    QDRANT_LOCAL_PATH,
    create_collection_if_missing,
    create_payload_indexes,
    delete_points_by_doc_ids,
    upsert_chunk_points,
)
from index.search_text import build_search_text
from schemas import Chunk

# Format duplicates of documents already indexed from their canonical source.
EXCLUDED_DOC_IDS = frozenset({
    "kakao_deposit_2026_txt",  # same content as kakao_deposit_2026_pdf
    "law_silson_std_hwp",  # same content as law_silson_std_pdf, with broken characters in the TOC
})


def parse_index_arguments() -> argparse.Namespace:
    argument_parser = argparse.ArgumentParser()
    argument_parser.add_argument("--chunks-path", type=Path, default=CHUNKS_JSONL_PATH)
    argument_parser.add_argument("--collection", default=DEFAULT_COLLECTION_NAME)
    argument_parser.add_argument("--qdrant-path", type=Path, default=QDRANT_LOCAL_PATH)
    argument_parser.add_argument("--only", nargs="*", help="index only these doc_ids")
    argument_parser.add_argument("--delete-doc", nargs="+", help="delete these doc_ids from the collection and exit")

    return argument_parser.parse_args()


def filter_chunks_by_doc_ids(chunks: list[Chunk], doc_ids: list[str] | None) -> list[Chunk]:
    if not doc_ids:
        return chunks

    return [chunk for chunk in chunks if chunk.doc_id in doc_ids]


def exclude_chunks_of_excluded_docs(chunks: list[Chunk]) -> list[Chunk]:
    return [chunk for chunk in chunks if chunk.doc_id not in EXCLUDED_DOC_IDS]


def get_unique_doc_ids(chunks: list[Chunk]) -> list[str]:
    return list(dict.fromkeys(chunk.doc_id for chunk in chunks))


def main() -> None:
    # Read settings and open the local Qdrant storage.
    load_dotenv()
    command_line_arguments = parse_index_arguments()
    client = QdrantClient(path=str(command_line_arguments.qdrant_path))
    collection_name = command_line_arguments.collection

    # Explicit removal of documents that should no longer be searchable.
    if command_line_arguments.delete_doc:
        delete_points_by_doc_ids(client, collection_name, command_line_arguments.delete_doc)
        print(f"[DELETE] {collection_name}: {', '.join(command_line_arguments.delete_doc)}")
        return

    # Load the chunks to index, skipping duplicate documents and optionally limiting to selected ones.
    chunks = load_chunks_from_jsonl(command_line_arguments.chunks_path)
    chunks = exclude_chunks_of_excluded_docs(chunks)
    chunks = filter_chunks_by_doc_ids(chunks, command_line_arguments.only)
    doc_ids = get_unique_doc_ids(chunks)
    if not chunks:
        print("[SKIP] no chunks to index")
        return

    # Embed everything first so a failed API call leaves the collection unchanged.
    credentials = load_cloudflare_credentials_from_env()
    dense_vectors = embed_texts_with_cloudflare_bge_m3(
        [build_search_text(chunk.section_title, chunk.text) for chunk in chunks], credentials,
    )

    # Replace each document's points so chunks removed by re-parsing do not linger.
    create_collection_if_missing(client, collection_name)
    create_payload_indexes(client, collection_name)
    delete_points_by_doc_ids(client, collection_name, doc_ids)
    upsert_chunk_points(client, collection_name, chunks, dense_vectors)

    point_count = client.count(collection_name).count
    print(f"[INDEX] {collection_name}: {len(chunks)} chunks from {len(doc_ids)} documents, {point_count} points total")


if __name__ == "__main__":
    main()
