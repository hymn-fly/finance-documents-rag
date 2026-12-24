"""Retrieval steps of the customer answer agent: several queries, filter relaxation, validity dates, split tables."""

import re
from collections.abc import Callable, Sequence
from datetime import date

from index.qdrant_store import DEFAULT_COLLECTION_NAME, load_chunk_payloads_by_chunk_ids
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.dense_search import get_local_qdrant_client
from retrieval.hybrid_search import fuse_retrieved_chunks_by_reciprocal_rank, search_chunks_by_hybrid_query
from retrieval.query_filters import (
    LATEST_EFFECTIVE_ON,
    get_effective_date,
    keep_latest_document_versions,
    payload_is_effective_on_date,
    relax_query_filters_one_step,
)
from retrieval.schemas import QueryFilters, RelaxedSearchResult

# PDF table rows are written as "머리글: 값, 머리글: 값" (parsing/pdf_tables.py).
LEADING_TABLE_HEADER_PATTERN = re.compile(r"\s*([^:\n]{1,30}:)\s")
MAX_SPLIT_TABLE_NEIGHBORS = 4


def search_chunks_by_multiple_queries(
    queries: Sequence[str],
    top_k: int,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    query_filters: QueryFilters | None = None,
    search_function: Callable[..., list[RetrievedChunk]] = search_chunks_by_hybrid_query,
) -> list[RetrievedChunk]:
    """Search once per distinct query and fuse the rankings with RRF.

    A retry searches with the rewritten query and the question together, so the chunks the
    question found are not lost to a distorted rewrite.
    """
    ranked_lists = [
        search_function(query, top_k=top_k, collection_name=collection_name, query_filters=query_filters)
        for query in dict.fromkeys(queries)
    ]

    return ranked_lists[0] if len(ranked_lists) == 1 else fuse_retrieved_chunks_by_reciprocal_rank(ranked_lists, top_k)


def search_with_filter_relaxation(queries: Sequence[str], top_k: int, query_filters: QueryFilters) -> RelaxedSearchResult:
    """Drop one keyword filter at a time while nothing matches; the reference date always stays."""
    applied_filters = query_filters
    while True:
        retrieved_chunks = search_chunks_by_multiple_queries(queries, top_k, query_filters=applied_filters)
        relaxed_filters = relax_query_filters_one_step(applied_filters)
        if retrieved_chunks or relaxed_filters is None:
            return RelaxedSearchResult(retrieved_chunks=retrieved_chunks, applied_filters=applied_filters)

        applied_filters = relaxed_filters


def keep_chunks_valid_on_date(retrieved_chunks: list[RetrievedChunk], effective_date: date) -> list[RetrievedChunk]:
    return [chunk for chunk in retrieved_chunks if payload_is_effective_on_date(chunk.payload, effective_date)]


def keep_versions_for_effective_on(
    retrieved_chunks: list[RetrievedChunk], query_filters: QueryFilters, today: date,
) -> list[RetrievedChunk]:
    """Keep the newest version in force on the reference date; all versions when the question names no date.

    The date filter alone is not enough: an old version without effective_to still counts as in force.
    """
    is_latest = query_filters.effective_on == LATEST_EFFECTIVE_ON
    reference_date = today if is_latest else get_effective_date(query_filters)
    if reference_date is None:
        return retrieved_chunks

    return keep_latest_document_versions(keep_chunks_valid_on_date(retrieved_chunks, reference_date))


def build_neighbor_chunk_id(chunk_id: str, seq_offset: int) -> str:
    """chunk_id is "{doc_id}#{article}#{seq}", so a neighbor always shares the document and the article."""
    chunk_id_prefix, _, seq = chunk_id.rpartition("#")

    return f"{chunk_id_prefix}#{int(seq) + seq_offset}"


def table_continues_on_next_page(chunk_payload: ChunkPointPayload, next_payload: ChunkPointPayload) -> bool:
    """Whether the next chunk opens the following page with a table header the first chunk already has."""
    if next_payload.page_start != chunk_payload.page_end + 1:
        return False

    leading_header = LEADING_TABLE_HEADER_PATTERN.match(next_payload.text)

    return leading_header is not None and leading_header[1] in chunk_payload.text


def add_split_table_neighbors(
    evidence_chunks: list[RetrievedChunk],
    collection_name: str = DEFAULT_COLLECTION_NAME,
    max_neighbors: int = MAX_SPLIT_TABLE_NEIGHBORS,
) -> list[RetrievedChunk]:
    """Insert the chunk before or after each evidence chunk when a page break cut one table into both."""
    if not evidence_chunks:
        return []

    # Look up every possible neighbor at once.
    neighbor_chunk_ids = [
        build_neighbor_chunk_id(chunk.payload.chunk_id, seq_offset)
        for chunk in evidence_chunks for seq_offset in (-1, 1)
    ]
    payload_by_chunk_id = load_chunk_payloads_by_chunk_ids(
        get_local_qdrant_client(), collection_name, list(dict.fromkeys(neighbor_chunk_ids)),
    )

    # Following pages come first for every chunk: a cut table keeps its amounts there, and previous pages
    # must not use up the limit before them.
    seen_chunk_ids = {chunk.payload.chunk_id for chunk in evidence_chunks}
    neighbor_by_source: dict[tuple[str, int], RetrievedChunk] = {}
    for seq_offset in (1, -1):
        for chunk in evidence_chunks:
            neighbor = payload_by_chunk_id.get(build_neighbor_chunk_id(chunk.payload.chunk_id, seq_offset))
            if neighbor is None or neighbor.chunk_id in seen_chunk_ids or len(neighbor_by_source) == max_neighbors:
                continue

            earlier, later = (chunk.payload, neighbor) if seq_offset == 1 else (neighbor, chunk.payload)
            if table_continues_on_next_page(earlier, later):
                seen_chunk_ids.add(neighbor.chunk_id)
                neighbor_by_source[chunk.payload.chunk_id, seq_offset] = RetrievedChunk(
                    score=chunk.score, payload=neighbor,
                )

    # Put each neighbor next to the chunk it continues.
    expanded_chunks: list[RetrievedChunk] = []
    for chunk in evidence_chunks:
        chunk_id = chunk.payload.chunk_id
        surrounding_chunks = [neighbor_by_source.get((chunk_id, -1)), chunk, neighbor_by_source.get((chunk_id, 1))]
        expanded_chunks += [item for item in surrounding_chunks if item is not None]

    return expanded_chunks
