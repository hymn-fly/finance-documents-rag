"""REST client shared by the models served on Cloudflare Workers AI."""

import os
import time

import httpx
from pydantic import BaseModel

from index.schemas import CloudflareCredentials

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


def build_cloudflare_model_url(account_id: str, model_name: str) -> str:
    return f"https://api.cloudflare.com/client/v4/accounts/{account_id}/ai/run/{model_name}"


def post_cloudflare_model_request_with_retry(
    http_client: httpx.Client, credentials: CloudflareCredentials, model_name: str, request_body: BaseModel,
) -> httpx.Response:
    url = build_cloudflare_model_url(credentials.account_id, model_name)
    headers = {"Authorization": f"Bearer {credentials.api_token.get_secret_value()}"}

    # Retry rate limits, server errors and network failures with exponential backoff.
    for attempt in range(1, MAX_REQUEST_ATTEMPTS + 1):
        try:
            response = http_client.post(url, headers=headers, json=request_body.model_dump())
        except httpx.TransportError:
            if attempt == MAX_REQUEST_ATTEMPTS:
                raise
        else:
            if response.status_code not in RETRYABLE_STATUS_CODES or attempt == MAX_REQUEST_ATTEMPTS:
                response.raise_for_status()
                return response

        # Wait before the next attempt.
        wait_seconds = min(2.0 ** attempt, MAX_RETRY_WAIT_SECONDS)
        print(f"[CLOUDFLARE RETRY] {model_name}: attempt {attempt} failed, retrying in {wait_seconds:.0f}s")
        time.sleep(wait_seconds)

    raise AssertionError("unreachable")
