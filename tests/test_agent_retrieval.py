from datetime import date

from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval import agent_retrieval
from retrieval.agent_retrieval import (
    keep_versions_for_effective_on,
    search_chunks_by_multiple_queries,
    search_with_filter_relaxation,
)
from retrieval.schemas import QueryFilters

TODAY = date(2026, 12, 17)


def make_retrieved_chunk(
    doc_id: str, effective_from: date | None = None, effective_to: date | None = None,
) -> RetrievedChunk:
    payload = ChunkPointPayload(
        chunk_id=f"{doc_id}#제7조#1", doc_id=doc_id, text="기한의 이익 상실", article="제7조", article_title="", seq=1,
        page_start=1, page_end=1, n_chars=9, doc_type="약관", issuer="하나은행", product="여신거래",
        generation="", category="여신", format="pdf", parser_name="test",
        effective_from=effective_from, effective_to=effective_to,
    )

    return RetrievedChunk(score=1.0, payload=payload)


# 두 질의의 결과를 합쳐 양쪽에 다 나온 청크가 1위가 되고, 같은 질의는 한 번만 검색하는지 확인
def test_search_multiple_queries():
    chunks_by_query = {
        "재작성": [make_retrieved_chunk("a"), make_retrieved_chunk("b")],
        "원 질문": [make_retrieved_chunk("c"), make_retrieved_chunk("b")],
    }
    searched_queries = []

    def search(query, **_):
        searched_queries.append(query)
        return chunks_by_query[query]

    fused_chunks = search_chunks_by_multiple_queries(["재작성", "원 질문"], top_k=3, search_function=search)
    search_chunks_by_multiple_queries(["원 질문", "원 질문"], top_k=3, search_function=search)

    assert fused_chunks[0].payload.doc_id == "b"
    assert searched_queries == ["재작성", "원 질문", "원 질문"]


# 0건이면 좁은 조건부터 빼면서 다시 찾고, 기준일은 끝까지 유지하는지 확인
def test_filter_relaxation_keeps_date(monkeypatch):
    def search_matching_issuer_only(queries, top_k, query_filters):
        return [] if query_filters.product else [make_retrieved_chunk("hana")]

    monkeypatch.setattr(agent_retrieval, "search_chunks_by_multiple_queries", search_matching_issuer_only)

    result = search_with_filter_relaxation(
        ["질문"], 10, QueryFilters(issuer="하나은행", product="가계대출", effective_on="2020-10-22"),
    )

    assert [chunk.payload.doc_id for chunk in result.retrieved_chunks] == ["hana"]
    assert result.applied_filters == QueryFilters(issuer="하나은행", effective_on="2020-10-22")


# 기준일에는 그날 유효한 가장 새 판만, latest 는 오늘 기준 판만, 시점이 없으면 모두 남기는지 확인
def test_keep_versions_for_effective_on():
    chunks = [
        make_retrieved_chunk("v2009", date(2009, 12, 16)),
        make_retrieved_chunk("v2013", date(2013, 7, 1), date(2024, 10, 16)),
        make_retrieved_chunk("v2024", date(2024, 10, 17)),
    ]

    def list_kept_doc_ids(effective_on):
        kept_chunks = keep_versions_for_effective_on(chunks, QueryFilters(effective_on=effective_on), TODAY)
        return [chunk.payload.doc_id for chunk in kept_chunks]

    assert list_kept_doc_ids("2020-10-22") == ["v2013"]
    assert list_kept_doc_ids("latest") == ["v2024"]
    assert list_kept_doc_ids(None) == ["v2009", "v2013", "v2024"]
