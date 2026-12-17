"""Hybrid retrieval: fuse dense and BM25 rankings with Reciprocal Rank Fusion."""

from collections.abc import Sequence

from index.qdrant_store import DEFAULT_COLLECTION_NAME
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.bm25_search import search_chunks_by_bm25
from retrieval.dense_search import DEFAULT_TOP_K, search_chunks_by_query
from retrieval.schemas import QueryFilters

DEFAULT_RRF_K = 60
DEFAULT_CANDIDATE_K = 50


def fuse_retrieved_chunks_by_reciprocal_rank(
    ranked_lists: Sequence[list[RetrievedChunk]],
    top_k: int,
    rrf_k: int = DEFAULT_RRF_K,
) -> list[RetrievedChunk]:
    # Sum 1 / (rrf_k + rank) per chunk; dicts keep first-seen order for stable ties.
    fused_score_by_chunk_id: dict[str, float] = {}
    payload_by_chunk_id: dict[str, ChunkPointPayload] = {}
    for ranked_list in ranked_lists:
        for rank, retrieved_chunk in enumerate(ranked_list, start=1):
            chunk_id = retrieved_chunk.payload.chunk_id
            payload_by_chunk_id.setdefault(chunk_id, retrieved_chunk.payload)
            fused_score_by_chunk_id[chunk_id] = fused_score_by_chunk_id.get(chunk_id, 0.0) + 1 / (rrf_k + rank)

    # Highest fused score first; sorted() is stable, so ties keep first appearance.
    ranked_chunk_ids = sorted(fused_score_by_chunk_id, key=fused_score_by_chunk_id.__getitem__, reverse=True)

    return [
        RetrievedChunk(score=fused_score_by_chunk_id[chunk_id], payload=payload_by_chunk_id[chunk_id])
        for chunk_id in ranked_chunk_ids[:top_k]
    ]


def search_chunks_by_hybrid_query(
    query: str,
    top_k: int = DEFAULT_TOP_K,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    candidate_k: int = DEFAULT_CANDIDATE_K,
    query_filters: QueryFilters | None = None,
) -> list[RetrievedChunk]:
    dense_chunks = search_chunks_by_query(
        query, top_k=candidate_k, collection_name=collection_name, query_filters=query_filters,
    )
    bm25_chunks = search_chunks_by_bm25(
        query, top_k=candidate_k, collection_name=collection_name, query_filters=query_filters,
    )

    return fuse_retrieved_chunks_by_reciprocal_rank([dense_chunks, bm25_chunks], top_k)
