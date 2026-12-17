"""Dense embeddings from BAAI/bge-m3 served by Cloudflare Workers AI."""

import os
import time
from collections.abc import Iterator, Sequence

import httpx

from index.schemas import CloudflareCredentials, CloudflareEmbeddingResponse

CLOUDFLARE_BGE_M3_MODEL = "@cf/baai/bge-m3"
BGE_M3_DENSE_DIMENSION = 1024
EMBEDDING_BATCH_SIZE = 32
MAX_REQUEST_ATTEMPTS = 5
MAX_RETRY_WAIT_SECONDS = 30.0
REQUEST_TIMEOUT_SECONDS = 60.0
RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


def load_cloudflare_credentials_from_env() -> CloudflareCredentials:
    account_id = os.environ.get("CLOUDFLARE_ACCOUNT_ID", "")
    api_token = os.environ.get("CLOUDFLARE_API_TOKEN", "")

    if not account_id or not api_token:
        raise RuntimeError("Set CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN (e.g. in .env).")

    return CloudflareCredentials(account_id=account_id, api_token=api_token)


def build_cloudflare_embedding_url(account_id: str) -> str:
    return f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{CLOUDFLARE_BGE_M3_MODEL}"


def split_texts_into_batches(texts: Sequence[str], batch_size: int) -> Iterator[list[str]]:
    for start in range(0, len(texts), batch_size):
        yield list(texts[start:start + batch_size])


def post_embedding_request_with_retry(
    http_client: httpx.Client, credentials: CloudflareCredentials, texts: list[str],
) -> httpx.Response:
    url = build_cloudflare_embedding_url(credentials.account_id)
    headers = {"Authorization": f"Bearer {credentials.api_token.get_secret_value()}"}

    # Retry rate limits, server errors and network failures with exponential backoff.
    for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
        try:
            response = http_client.post(url, headers=headers, json={"text": texts})
        except httpx.TransportError:
            if attempt == MAX_REQUEST_ATTEMPTS:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUS_CODES or attempt == MAX_REQUEST_ATTEMPTS:
                response.raise_for_status()
                return response

        # Wait before the next attempt.
        wait_seconds = min(2.0 ** attempt, MAX_RETRY_WAIT_SECONDS)
        print(f"[EMBED RETRY] attempt {attempt} failed, retrying in {wait_seconds:.0f}s")
        time.sleep(wait_seconds)

    raise AssertionError("unreachable")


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
