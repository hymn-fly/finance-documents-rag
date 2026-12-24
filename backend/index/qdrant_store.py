"""Qdrant collection setup and chunk point writes."""

import uuid
from collections.abc import Sequence
from pathlib import Path

from qdrant_client import QdrantClient, models

from index.cloudflare_embedding import BGE_M3_DENSE_DIMENSION
from index.schemas import ChunkPointPayload, RetrievedChunk
from schemas import Chunk

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
QDRANT_LOCAL_PATH = PROJECT_ROOT / "data" / "index" / "qdrant"
DEFAULT_COLLECTION_NAME = "finance_chunks_bge_m3"
DENSE_VECTOR_NAME = "dense"
UPSERT_BATCH_SIZE = 256
SCROLL_PAGE_SIZE = 1000
POINT_ID_NAMESPACE = uuid.uuid5(uuid.NAMESPACE_URL, "finance-documents-rag/chunk")
KEYWORD_PAYLOAD_FIELDS = ("doc_id", "category", "doc_type", "issuer", "product", "generation", "article")
DATETIME_PAYLOAD_FIELDS = ("effective_from", "effective_to", "review_expiry")
BOOL_PAYLOAD_FIELDS = ("synthetic_degraded",)


def build_point_id_from_chunk_id(chunk_id: str) -> str:
    return str(uuid.uuid5(POINT_ID_NAMESPACE, chunk_id))


def build_chunk_point_payload(chunk: Chunk) -> ChunkPointPayload:
    return ChunkPointPayload(
        chunk_id=chunk.chunk_id,
        doc_id=chunk.doc_id,
        text=chunk.text,
        article=chunk.article,
        article_title=chunk.article_title,
        section_title=chunk.section_title,
        seq=chunk.seq,
        page_start=chunk.page_start,
        page_end=chunk.page_end,
        n_chars=chunk.n_chars,
        **chunk.meta,
    )


def build_chunk_points(chunks: Sequence[Chunk], dense_vectors: Sequence[list[float]]) -> list[models.PointStruct]:
    return [
        models.PointStruct(
            id=build_point_id_from_chunk_id(chunk.chunk_id),
            vector={DENSE_VECTOR_NAME: dense_vector},
            payload=build_chunk_point_payload(chunk).model_dump(mode="json", exclude_none=True),
        )
        for chunk, dense_vector in zip(chunks, dense_vectors, strict=True)
    ]


def create_collection_if_missing(client: QdrantClient, collection_name: str) -> None:
    if client.collection_exists(collection_name):
        return

    client.create_collection(
        collection_name,
        vectors_config={
            DENSE_VECTOR_NAME: models.VectorParams(size=BGE_M3_DENSE_DIMENSION, distance=models.Distance.COSINE),
        },
    )
    print(f"[QDRANT] created collection {collection_name}")


def create_payload_indexes(client: QdrantClient, collection_name: str) -> None:
    for field_name in KEYWORD_PAYLOAD_FIELDS:
        client.create_payload_index(collection_name, field_name, field_schema=models.PayloadSchemaType.KEYWORD)

    for field_name in DATETIME_PAYLOAD_FIELDS:
        client.create_payload_index(collection_name, field_name, field_schema=models.PayloadSchemaType.DATETIME)

    for field_name in BOOL_PAYLOAD_FIELDS:
        client.create_payload_index(collection_name, field_name, field_schema=models.PayloadSchemaType.BOOL)


def delete_points_by_doc_ids(client: QdrantClient, collection_name: str, doc_ids: Sequence[str]) -> None:
    doc_id_filter = models.Filter(
        must=[models.FieldCondition(key="doc_id", match=models.MatchAny(any=list(doc_ids)))]
    )

    client.delete(collection_name, points_selector=models.FilterSelector(filter=doc_id_filter))


def upsert_chunk_points(
    client: QdrantClient,
    collection_name: str,
    chunks: Sequence[Chunk],
    dense_vectors: Sequence[list[float]],
    batch_size: int = UPSERT_BATCH_SIZE,
) -> None:
    points = build_chunk_points(chunks, dense_vectors)

    for start in range(0, len(points), batch_size):
        client.upsert(collection_name, points=points[start:start + batch_size])


def find_unindexed_chunk_ids(client: QdrantClient, collection_name: str, chunk_ids: Sequence[str]) -> list[str]:
    stored_points = client.retrieve(
        collection_name, ids=[build_point_id_from_chunk_id(chunk_id) for chunk_id in chunk_ids], with_payload=["chunk_id"],
    )
    indexed_chunk_ids = {point.payload["chunk_id"] for point in stored_points}

    return [chunk_id for chunk_id in chunk_ids if chunk_id not in indexed_chunk_ids]


def load_chunk_payloads_by_chunk_ids(
    client: QdrantClient, collection_name: str, chunk_ids: Sequence[str],
) -> dict[str, ChunkPointPayload]:
    """Payloads keyed by chunk_id; ids that are not indexed are left out."""
    stored_points = client.retrieve(
        collection_name, ids=[build_point_id_from_chunk_id(chunk_id) for chunk_id in chunk_ids], with_payload=True,
    )
    chunk_payloads = [ChunkPointPayload.model_validate(point.payload) for point in stored_points]

    return {chunk_payload.chunk_id: chunk_payload for chunk_payload in chunk_payloads}


def load_all_chunk_payloads(
    client: QdrantClient, collection_name: str, page_size: int = SCROLL_PAGE_SIZE,
) -> list[ChunkPointPayload]:
    chunk_payloads: list[ChunkPointPayload] = []
    next_page_offset = None

    while True:
        points, next_page_offset = client.scroll(
            collection_name, limit=page_size, offset=next_page_offset, with_payload=True, with_vectors=False,
        )
        chunk_payloads.extend(ChunkPointPayload.model_validate(point.payload) for point in points)
        if next_page_offset is None:
            return chunk_payloads


def search_chunks_by_dense_vector(
    client: QdrantClient,
    collection_name: str,
    query_vector: list[float],
    limit: int,
    query_filter: models.Filter | None = None,
) -> list[RetrievedChunk]:
    scored_points = client.query_points(
        collection_name,
        query=query_vector,
        using=DENSE_VECTOR_NAME,
        query_filter=query_filter,
        limit=limit,
        with_payload=True,
    ).points

    return [
        RetrievedChunk(score=point.score, payload=ChunkPointPayload.model_validate(point.payload))
        for point in scored_points
    ]
