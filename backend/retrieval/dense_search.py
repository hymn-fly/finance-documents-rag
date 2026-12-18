"""Dense retrieval: embed a query with bge-m3 and search the Qdrant chunk collection."""

from functools import cache
from pathlib import Path

from dotenv import load_dotenv
from qdrant_client import QdrantClient

from index.cloudflare_client import load_cloudflare_credentials_from_env
from index.cloudflare_embedding import embed_query_with_cloudflare_bge_m3
from index.qdrant_store import DEFAULT_COLLECTION_NAME, QDRANT_LOCAL_PATH, search_chunks_by_dense_vector
from index.schemas import CloudflareCredentials, RetrievedChunk
from retrieval.query_filters import build_qdrant_filter_from_query_filters
from retrieval.schemas import QueryFilters

DEFAULT_TOP_K = 10


@cache
def get_local_qdrant_client(qdrant_path: Path = QDRANT_LOCAL_PATH) -> QdrantClient:
    return QdrantClient(path=str(qdrant_path))


@cache
def get_cloudflare_credentials() -> CloudflareCredentials:
    load_dotenv()

    return load_cloudflare_credentials_from_env()


def search_chunks_by_query(
    query: str,
    top_k: int = DEFAULT_TOP_K,
    collection_name: str = DEFAULT_COLLECTION_NAME,
    query_filters: QueryFilters | None = None,
) -> list[RetrievedChunk]:
    query_vector = embed_query_with_cloudflare_bge_m3(query, get_cloudflare_credentials())
    query_filter = build_qdrant_filter_from_query_filters(query_filters) if query_filters is not None else None

    return search_chunks_by_dense_vector(
        get_local_qdrant_client(), collection_name, query_vector, limit=top_k, query_filter=query_filter,
    )
