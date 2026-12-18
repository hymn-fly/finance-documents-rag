"""Rerank scores from BAAI/bge-reranker-base served by Cloudflare Workers AI."""

from collections.abc import Sequence

import httpx

from index.cloudflare_client import REQUEST_TIMEOUT_SECONDS, post_cloudflare_model_request_with_retry
from index.schemas import (
    CloudflareCredentials,
    CloudflareRerankContext,
    CloudflareRerankRequest,
    CloudflareRerankResponse,
)

CLOUDFLARE_BGE_RERANKER_MODEL = "@cf/baai/bge-reranker-base"


def parse_cloudflare_rerank_response(response: httpx.Response, expected_count: int) -> list[float]:
    """Scores in the order of the request's contexts; the response refers to each context by its index."""
    rerank_response = CloudflareRerankResponse.model_validate(response.json())

    if not rerank_response.success or rerank_response.result is None:
        error_messages = "; ".join(error.message for error in rerank_response.errors)
        raise RuntimeError(f"Cloudflare rerank request failed: {error_messages or 'no result'}")

    # Every context must be scored exactly once.
    context_scores = sorted(rerank_response.result.response, key=lambda context_score: context_score.id)
    context_ids = [context_score.id for context_score in context_scores]
    if context_ids != list(range(expected_count)):
        raise RuntimeError(f"Unexpected rerank context ids {context_ids}; expected 0 to {expected_count - 1}")

    return [context_score.score for context_score in context_scores]


def score_texts_with_cloudflare_bge_reranker(
    query: str, texts: Sequence[str], credentials: CloudflareCredentials,
) -> list[float]:
    # The default of top_k is undocumented, so ask for every context explicitly.
    rerank_request = CloudflareRerankRequest(
        query=query, contexts=[CloudflareRerankContext(text=text) for text in texts], top_k=len(texts),
    )

    with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as http_client:
        response = post_cloudflare_model_request_with_retry(
            http_client, credentials, CLOUDFLARE_BGE_RERANKER_MODEL, rerank_request,
        )

    return parse_cloudflare_rerank_response(response, len(texts))
