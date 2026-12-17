from datetime import date

import pytest
from qdrant_client import QdrantClient, models

from index.cloudflare_embedding import BGE_M3_DENSE_DIMENSION
from index.qdrant_store import create_collection_if_missing, upsert_chunk_points
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.query_filters import (
    build_qdrant_filter_from_query_filters,
    chunk_payload_matches_query_filters,
    is_document_review_expired,
    keep_latest_document_versions,
    normalize_filter_date,
    relax_query_filters_one_step,
)
from retrieval.schemas import QueryFilters
from schemas import Chunk


def make_payload(
    effective_from: date | None, effective_to: date | None, doc_id: str = "hana",
) -> ChunkPointPayload:
    return ChunkPointPayload(
        chunk_id=f"{doc_id}#제7조#1", doc_id=doc_id, text="기한의 이익 상실", article="제7조", article_title="", seq=1,
        page_start=1, page_end=1, n_chars=9, doc_type="약관", issuer="하나은행", product="여신거래",
        generation="", category="여신", format="pdf", parser_name="test",
        effective_from=effective_from, effective_to=effective_to,
    )


def make_chunk(doc_id: str, effective_from: str, effective_to: str) -> Chunk:
    return Chunk(
        chunk_id=f"{doc_id}#제7조#1", doc_id=doc_id, text="기한의 이익 상실", article="제7조", article_title="",
        seq=1, page_start=1, page_end=1, n_chars=9,
        meta={
            "doc_type": "약관", "issuer": "하나은행", "product": "여신거래", "generation": "", "category": "여신",
            "format": "pdf", "parser_name": "test", "effective_from": effective_from, "effective_to": effective_to,
        },
    )


# 연-월·점 구분 날짜·한글 날짜·latest 를 ISO 날짜로 바꾸고, 일이 없으면 그 달 말일로 채우는지 확인
@pytest.mark.parametrize(
    ("raw_date", "expected"),
    [
        ("2021-03", "2021-03-31"),
        ("2020.10.22", "2020-10-22"),
        ("2024년 2월", "2024-02-29"),
        ("2020년 10월 22일", "2020-10-22"),
        ("latest", "latest"),
    ],
)
def test_normalize_filter_date(raw_date, expected):
    assert normalize_filter_date(raw_date) == expected


# 날짜로 해석할 수 없는 문자열은 None 을 돌려주는지 확인
@pytest.mark.parametrize("raw_date", ["다음 달", "2021-13"])
def test_normalize_filter_date_invalid(raw_date):
    assert normalize_filter_date(raw_date) is None


# 조건이 없거나 latest 만 있으면 Qdrant 필터를 만들지 않는지 확인
@pytest.mark.parametrize("query_filters", [QueryFilters(), QueryFilters(effective_on="latest")])
def test_build_filter_empty_is_none(query_filters):
    assert build_qdrant_filter_from_query_filters(query_filters) is None


# issuer + 기준일 필터를 실제 Qdrant 에 걸면 그 날짜에 유효한 판과 날짜 없는 문서만 남는지 확인
def test_build_filter_keeps_valid_versions():
    client = QdrantClient(":memory:")
    create_collection_if_missing(client, "test")
    upsert_chunk_points(
        client, "test",
        [make_chunk("hana_2013", "2013-07-01", "2024-10-16"), make_chunk("hana_2024", "2024-10-17", ""),
         make_chunk("hana_undated", "", "")],
        [[1.0] + [0.0] * (BGE_M3_DENSE_DIMENSION - 1)] * 3,
    )
    query_filter = build_qdrant_filter_from_query_filters(QueryFilters(issuer="하나은행", effective_on="2020-10-22"))

    points, _ = client.scroll("test", scroll_filter=query_filter, with_payload=["doc_id"])

    assert len(query_filter.must) == 3
    assert sorted(point.payload["doc_id"] for point in points) == ["hana_2013", "hana_undated"]


# 기준일이 시행 기간 안이면 통과, 밖이면 탈락, 종료일이 없으면 시작일 이후 모두 통과하는지 확인
@pytest.mark.parametrize(
    ("effective_from", "effective_to", "expected"),
    [
        (date(2013, 7, 1), date(2024, 10, 16), True),
        (date(2024, 10, 17), None, False),
        (date(2009, 12, 16), None, True),
    ],
)
def test_payload_matches_effective_date(effective_from, effective_to, expected):
    query_filters = QueryFilters(issuer="하나은행", effective_on="2020-10-22")

    assert chunk_payload_matches_query_filters(make_payload(effective_from, effective_to), query_filters) is expected


# 문자열 필드가 다르면 기간과 상관없이 탈락하는지 확인
def test_payload_matches_keyword_mismatch():
    query_filters = QueryFilters(issuer="카카오뱅크")

    assert chunk_payload_matches_query_filters(make_payload(None, None), query_filters) is False


# 날짜는 남기고 generation → product → issuer → doc_type 순서로 하나씩 빼다가, 더 뺄 게 없으면 None 인지 확인
def test_relax_drops_narrowest_first():
    query_filters = QueryFilters(doc_type="약관", issuer="하나은행", product="여신거래", effective_on="2020-10-22")

    relaxed_steps = []
    while query_filters is not None:
        query_filters = relax_query_filters_one_step(query_filters)
        relaxed_steps.append(query_filters)

    assert relaxed_steps == [
        QueryFilters(doc_type="약관", issuer="하나은행", effective_on="2020-10-22"),
        QueryFilters(doc_type="약관", effective_on="2020-10-22"),
        QueryFilters(effective_on="2020-10-22"),
        None,
    ]


# 같은 문서 묶음에서는 시행일이 가장 늦은 판만 남기고, 날짜 없는 문서는 그대로 두며 순서를 지키는지 확인
def test_keep_latest_document_versions():
    retrieved_chunks = [
        RetrievedChunk(score=0.9, payload=make_payload(date(2013, 7, 1), date(2024, 10, 16), doc_id="hana_2013")),
        RetrievedChunk(score=0.8, payload=make_payload(None, None, doc_id="hana_undated")),
        RetrievedChunk(score=0.7, payload=make_payload(date(2024, 10, 17), None, doc_id="hana_2024")),
    ]

    latest_chunks = keep_latest_document_versions(retrieved_chunks)

    assert [chunk.payload.doc_id for chunk in latest_chunks] == ["hana_undated", "hana_2024"]


# 심사 만료일이 오늘보다 앞서면 만료, 뒤이거나 만료일이 없으면 만료가 아닌지 확인
@pytest.mark.parametrize(
    ("review_expiry", "expected"), [(date(2023, 2, 1), True), (date(2028, 2, 29), False), (None, False)],
)
def test_review_expired(review_expiry, expected):
    payload = make_payload(None, None).model_copy(update={"review_expiry": review_expiry})

    assert is_document_review_expired(payload, today=date(2026, 12, 17)) is expected
