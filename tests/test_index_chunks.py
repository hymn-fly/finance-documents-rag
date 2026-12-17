import httpx
import pytest
from qdrant_client import QdrantClient, models

from index.cloudflare_embedding import (
    BGE_M3_DENSE_DIMENSION,
    parse_cloudflare_embedding_response,
    split_texts_into_batches,
)
from index.qdrant_store import (
    DENSE_VECTOR_NAME,
    build_chunk_point_payload,
    build_point_id_from_chunk_id,
    create_collection_if_missing,
    delete_points_by_doc_ids,
    upsert_chunk_points,
)
from schemas import Chunk

CHUNK_META = {
    "doc_type": "표준약관", "issuer": "법제처", "product": "실손의료보험", "generation": "5세대",
    "effective_from": "2026-05-06", "effective_to": "", "category": "법령", "format": "pdf",
    "parser_name": "pymupdf_layout_pdfplumber_text",
}


def make_chunk(chunk_id: str, doc_id: str = "doc_a", effective_from: str = "2026-05-06") -> Chunk:
    return Chunk(
        chunk_id=chunk_id, doc_id=doc_id, text=f"{chunk_id} 본문", article="제1조", article_title="목적",
        seq=1, page_start=1, page_end=1, n_chars=10, meta={**CHUNK_META, "effective_from": effective_from},
    )


def make_vector(value: float) -> list[float]:
    return [value] + [0.0] * (BGE_M3_DENSE_DIMENSION - 1)


# 같은 chunk_id는 항상 같은 UUID, 다른 chunk_id는 다른 UUID가 되는지 확인
def test_point_id_is_deterministic():
    first_id = build_point_id_from_chunk_id("doc_a#제1조#1")

    assert first_id == build_point_id_from_chunk_id("doc_a#제1조#1")
    assert first_id != build_point_id_from_chunk_id("doc_a#제1조#2")


# 시행일은 RFC3339로 직렬화되고, 빈 종료일은 payload에서 빠지는지 확인
def test_payload_serializes_dates():
    payload = build_chunk_point_payload(make_chunk("doc_a#제1조#1")).model_dump(mode="json", exclude_none=True)

    assert payload["effective_from"] == "2026-05-06T00:00:00Z"
    assert "effective_to" not in payload
    assert payload["product"] == "실손의료보험"


# 심사 만료일은 RFC3339 로 직렬화되고, 합성본 여부는 bool 그대로 payload 에 남는지 확인
def test_payload_keeps_review_fields():
    chunk = make_chunk("doc_a#제1조#1")
    chunk.meta.update(review_expiry="2023-02-01", synthetic_degraded=True)

    payload = build_chunk_point_payload(chunk).model_dump(mode="json", exclude_none=True)

    assert payload["review_expiry"] == "2023-02-01T00:00:00Z"
    assert payload["synthetic_degraded"] is True


# 텍스트 목록을 batch_size 단위로 나누고 마지막 배치는 남은 개수만 담는지 확인
def test_split_batches_keeps_remainder():
    batches = list(split_texts_into_batches(["a", "b", "c", "d", "e"], 2))

    assert batches == [["a", "b"], ["c", "d"], ["e"]]


# 성공 응답은 벡터를 반환하고, 실패 응답이나 개수/차원 불일치는 예외를 내는지 확인
@pytest.mark.parametrize(("body", "expected_count", "should_fail"), [
    ({"success": True, "result": {"shape": [1, 1024], "data": [[0.1] * 1024]}}, 1, False),
    ({"success": False, "errors": [{"code": 10000, "message": "auth"}]}, 1, True),
    ({"success": True, "result": {"shape": [1, 1024], "data": [[0.1] * 1024]}}, 2, True),
    ({"success": True, "result": {"shape": [1, 3], "data": [[0.1] * 3]}}, 1, True),
])
def test_parse_embedding_response(body, expected_count, should_fail):
    response = httpx.Response(200, json=body)

    if should_fail:
        with pytest.raises(RuntimeError):
            parse_cloudflare_embedding_response(response, expected_count)
    else:
        assert len(parse_cloudflare_embedding_response(response, expected_count)) == expected_count


# 문서를 다시 인덱싱하면 재파싱으로 사라진 청크는 지워지고 다른 문서는 유지되는지 확인
def test_reindex_doc_drops_stale_chunks():
    client = QdrantClient(":memory:")
    create_collection_if_missing(client, "test")
    upsert_chunk_points(
        client, "test",
        [make_chunk("doc_a#1"), make_chunk("doc_a#2"), make_chunk("doc_b#1", doc_id="doc_b")],
        [make_vector(1.0), make_vector(0.5), make_vector(0.2)],
    )

    delete_points_by_doc_ids(client, "test", ["doc_a"])
    upsert_chunk_points(client, "test", [make_chunk("doc_a#1")], [make_vector(1.0)])

    points, _ = client.scroll("test", limit=10)
    assert sorted(point.payload["chunk_id"] for point in points) == ["doc_a#1", "doc_b#1"]


# 시행일 범위 필터로 기준일 이전에 시행된 문서의 청크만 검색되는지 확인
def test_search_filters_effective_date():
    client = QdrantClient(":memory:")
    create_collection_if_missing(client, "test")
    upsert_chunk_points(
        client, "test",
        [make_chunk("old#1", doc_id="old", effective_from="2021-01-01"), make_chunk("new#1", doc_id="new")],
        [make_vector(1.0), make_vector(1.0)],
    )

    date_filter = models.Filter(must=[
        models.FieldCondition(key="effective_from", range=models.DatetimeRange(lte="2024-01-01T00:00:00Z")),
    ])
    hits = client.query_points(
        "test", query=make_vector(1.0), using=DENSE_VECTOR_NAME, query_filter=date_filter, limit=10,
    ).points

    assert [hit.payload["doc_id"] for hit in hits] == ["old"]
