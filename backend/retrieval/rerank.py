"""Cross-encoder reranking of retrieved chunks: bge-reranker-v2-m3 locally, or bge-reranker-base on Cloudflare."""

from functools import cache

import torch
from sentence_transformers import CrossEncoder

from index.schemas import RetrievedChunk
from index.search_text import build_search_text
from retrieval.cloudflare_rerank import score_texts_with_cloudflare_bge_reranker
from retrieval.dense_search import get_cloudflare_credentials
from retrieval.schemas import RerankProvider

RERANKER_MODEL_NAME = "BAAI/bge-reranker-v2-m3"
# Chunks are at most 1,200 characters, which fits in 1,024 tokens with the query.
RERANKER_MAX_LENGTH = 1024
# Small batches keep MPS memory near 2.3 GB with fp16 weights; 50 long candidates take about 20 s.
RERANKER_BATCH_SIZE = 8
DEFAULT_RERANK_CANDIDATE_K = 50


@cache
def get_bge_reranker() -> CrossEncoder:
    # fp16 halves memory on GPU; CPU keeps fp32 because its fp16 kernels are slow.
    gpu_available = torch.cuda.is_available() or torch.backends.mps.is_available()
    model_dtype = torch.float16 if gpu_available else torch.float32
    model_options = {"max_length": RERANKER_MAX_LENGTH, "model_kwargs": {"torch_dtype": model_dtype}}

    # Load from the local cache first: the Hub metadata request can hang without a timeout.
    # Only the first run, before the model is cached, downloads it.
    try:
        return CrossEncoder(RERANKER_MODEL_NAME, local_files_only=True, **model_options)
    except OSError:
        return CrossEncoder(RERANKER_MODEL_NAME, **model_options)


def sort_chunks_by_rerank_scores(
    candidate_chunks: list[RetrievedChunk],
    rerank_scores: list[float],
    top_k: int,
) -> list[RetrievedChunk]:
    # Replace each chunk's retrieval score with its rerank score; sorted() keeps retrieval order on ties.
    rescored_chunks = [
        RetrievedChunk(score=rerank_score, payload=candidate_chunk.payload)
        for candidate_chunk, rerank_score in zip(candidate_chunks, rerank_scores, strict=True)
    ]

    return sorted(rescored_chunks, key=lambda chunk: chunk.score, reverse=True)[:top_k]


def list_search_texts(chunks: list[RetrievedChunk]) -> list[str]:
    return [build_search_text(chunk.payload.section_title, chunk.payload.text) for chunk in chunks]


def rerank_chunks_by_bge_reranker(query: str, candidate_chunks: list[RetrievedChunk], top_k: int) -> list[RetrievedChunk]:
    if not candidate_chunks:
        return []

    query_chunk_pairs = [(query, chunk_text) for chunk_text in list_search_texts(candidate_chunks)]
    rerank_scores = get_bge_reranker().predict(query_chunk_pairs, batch_size=RERANKER_BATCH_SIZE).tolist()

    return sort_chunks_by_rerank_scores(candidate_chunks, rerank_scores, top_k)


def rerank_chunks_by_cloudflare_bge_reranker(
    query: str, candidate_chunks: list[RetrievedChunk], top_k: int,
) -> list[RetrievedChunk]:
    if not candidate_chunks:
        return []

    chunk_texts = list_search_texts(candidate_chunks)
    rerank_scores = score_texts_with_cloudflare_bge_reranker(query, chunk_texts, get_cloudflare_credentials())

    return sort_chunks_by_rerank_scores(candidate_chunks, rerank_scores, top_k)


def rerank_chunks_by_provider(
    query: str, candidate_chunks: list[RetrievedChunk], top_k: int, provider: RerankProvider,
) -> list[RetrievedChunk]:
    if provider == "cloudflare":
        return rerank_chunks_by_cloudflare_bge_reranker(query, candidate_chunks, top_k)

    return rerank_chunks_by_bge_reranker(query, candidate_chunks, top_k)
