"""Dense embeddings from BAAI/bge-m3 served by Cloudflare Workers AI."""

from collections.abc import Iterator, Sequence

import httpx

from index.cloudflare_client import REQUEST_TIMEOUT_SECONDS, post_cloudflare_model_request_with_retry
from index.schemas import CloudflareCredentials, CloudflareEmbeddingRequest, CloudflareEmbeddingResponse

CLOUDFLARE_BGE_M3_MODEL = "@cf/baai/bge-m3"
BGE_M3_DENSE_DIMENSION = 1024
EMBEDDING_BATCH_SIZE = 32


def split_texts_into_batches(texts: Sequence[str], batch_size: int) -> Iterator[list[str]]:
    for start in range(0, len(texts), batch_size):
        yield list(texts[start:start + batch_size])


def post_embedding_request_with_retry(
    http_client: httpx.Client, credentials: CloudflareCredentials, texts: list[str],
) -> httpx.Response:
    return post_cloudflare_model_request_with_retry(
        http_client, credentials, CLOUDFLARE_BGE_M3_MODEL, CloudflareEmbeddingRequest(text=texts),
    )


def parse_cloudflare_embedding_response(response: httpx.Response, expected_count: int) -> list[list[float]]:
    embedding_response = CloudflareEmbeddingResponse.model_validate(response.json())

    if not embedding_response.success or embedding_response.result is None:
        error_messages = "; ".join(error.message for error in embedding_response.errors)
        raise RuntimeError(f"Cloudflare embedding request failed: {error_messages or 'no result'}")

    vectors = embedding_response.result.data
    if len(vectors) != expected_count or any(len(vector) != BGE_M3_DENSE_DIMENSION for vector in vectors):
        raise RuntimeError(
            f"Unexpected embedding shape {embedding_response.result.shape}; "
            f"expected [{expected_count}, {BGE_M3_DENSE_DIMENSION}]"
        )

    return vectors


def embed_texts_with_cloudflare_bge_m3(
    texts: Sequence[str], credentials: CloudflareCredentials, batch_size: int = EMBEDDING_BATCH_SIZE,
) -> list[list[float]]:
    dense_vectors: list[list[float]] = []

    with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as http_client:
        for batch_index, batch_texts in enumerate(split_texts_into_batches(texts, batch_size), start=1):
            response = post_embedding_request_with_retry(http_client, credentials, batch_texts)
            dense_vectors.extend(parse_cloudflare_embedding_response(response, len(batch_texts)))
            print(f"[EMBED] batch {batch_index}: {len(dense_vectors)}/{len(texts)} texts")

    return dense_vectors


def embed_query_with_cloudflare_bge_m3(query: str, credentials: CloudflareCredentials) -> list[float]:
    with httpx.Client(timeout=REQUEST_TIMEOUT_SECONDS) as http_client:
        response = post_embedding_request_with_retry(http_client, credentials, [query])

    return parse_cloudflare_embedding_response(response, expected_count=1)[0]
