from datetime import date

import pytest

from agent import agent_graph, nodes
from agent.agent_graph import answer_customer_question
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval import agent_retrieval
from retrieval.schemas import QueryFilters

FIRST_SEARCH = ["preprocess", "selfquery", "retrieve", "grade"]
RETRY = ["retry", "rewrite", "retrieve", "grade"]


def make_retrieved_chunk(text: str, review_expiry: date | None = None) -> RetrievedChunk:
    payload = ChunkPointPayload(
        chunk_id="kbstar#본문#1", doc_id="kbstar", text=text, article="본문", article_title="", seq=1,
        page_start=1, page_end=1, n_chars=len(text), doc_type="상품설명서", issuer="KB국민은행", product="정기예금",
        generation="", category="수신", format="pdf", parser_name="test", review_expiry=review_expiry,
    )

    return RetrievedChunk(score=1.0, payload=payload)


class FakeSearch:
    """Stands in for the index: returns fixed chunks and records the queries it received."""

    def __init__(self):
        self.retrieved_chunks: list[RetrievedChunk] = []
        self.received_queries: list[str] = []

    def __call__(self, queries, top_k, query_filters):
        self.received_queries += queries
        return self.retrieved_chunks


# 외부 서비스(LLM, 색인, 리랭커, LangSmith)만 가짜로 바꾸고 그래프는 실제 노드로 돌린다.
@pytest.fixture
def fake_search(monkeypatch) -> FakeSearch:
    search = FakeSearch()
    monkeypatch.setattr("agent.llm.has_credentials_for_model", lambda model_spec: False)
    monkeypatch.setattr(agent_graph, "configure_langsmith_tracing", lambda: None)
    monkeypatch.setattr(nodes, "extract_query_filters_from_question", lambda question: QueryFilters())
    monkeypatch.setattr(nodes, "rerank_chunks_by_provider", lambda query, chunks, top_k, provider: chunks[:top_k])
    monkeypatch.setattr(nodes, "add_split_table_neighbors", lambda chunks: chunks)
    monkeypatch.setattr(agent_retrieval, "search_chunks_by_multiple_queries", search)

    return search


# 근거가 충분하면 재검색 없이 calc 를 거쳐 답하고, 심의필이 지난 문서라는 안내를 붙이는지 확인
def test_graph_sufficient(fake_search):
    fake_search.retrieved_chunks = [make_retrieved_chunk("만기 후 이율 " * 50, review_expiry=date(2023, 2, 1))]

    customer_answer = answer_customer_question("만기 후 1개월 이내 금리는?")

    assert customer_answer.trace == [*FIRST_SEARCH, "calc", "answer"]
    assert any("2023-02-01" in notice for notice in customer_answer.notices)


# 근거가 계속 부족하면 상한(2회)까지만 재검색하고, 한계 안내를 한 번만 붙여 답하는지 확인
def test_graph_retry_limit(fake_search):
    fake_search.retrieved_chunks = [make_retrieved_chunk("짧은 근거")]

    customer_answer = answer_customer_question("만기 후 1개월 이내 금리는?")

    assert customer_answer.trace == [*FIRST_SEARCH, *RETRY, *RETRY, "calc", "answer"]
    assert sum("근거가 부족합니다" in notice for notice in customer_answer.notices) == 1


# 검색 결과가 없으면 답을 만들지 않고 거절하는지 확인
def test_graph_abstains_without_evidence(fake_search):
    customer_answer = answer_customer_question("오늘 날씨 어때?")

    assert customer_answer.abstained
    assert customer_answer.trace == [*FIRST_SEARCH, "abstain"]


# 질문의 전화번호가 검색어와 최종 결과 어디에도 남지 않는지 확인
def test_graph_hides_personal_information(fake_search):
    customer_answer = answer_customer_question("010-1234-5678 명의 예금 이율은?")

    assert "[전화번호]" in customer_answer.question
    assert "1234-5678" not in " ".join(fake_search.received_queries) + customer_answer.model_dump_json()
