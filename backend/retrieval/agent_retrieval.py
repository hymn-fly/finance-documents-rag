"""Retrieval steps of the customer answer agent: several queries, filter relaxation, and validity dates."""

from collections.abc import Callable, Sequence
from datetime import date

from index.qdrant_store import DEFAULT_COLLECTION_NAME
from index.schemas import RetrievedChunk
from retrieval.hybrid_search import fuse_retrieved_chunks_by_reciprocal_rank, search_chunks_by_hybrid_query
from retrieval.query_filters import (
    LATEST_EFFECTIVE_ON,
    get_effective_date,
    keep_latest_document_versions,
    payload_is_effective_on_date,
    relax_query_filters_one_step,
)
from retrieval.schemas import QueryFilters, RelaxedSearchResult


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
