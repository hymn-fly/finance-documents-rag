import json
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

import run_answer_api
from agent import agent_graph, nodes
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval import agent_retrieval
from retrieval.schemas import QueryFilters


@pytest.fixture
def answer_api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    # Exercise the graph with a fixed document and no network calls.
    evidence_text = "만기 후 이율 " * 50
    evidence = ChunkPointPayload(
        chunk_id="deposit#1", doc_id="deposit", text=evidence_text,
        article="본문", article_title="", seq=1, page_start=1, page_end=1, n_chars=len(evidence_text),
        doc_type="상품설명서", issuer="은행", product="정기예금", generation="", category="수신",
        format="pdf", parser_name="test",
    )
    monkeypatch.setattr(agent_graph, "configure_langsmith_tracing", lambda: None)
    monkeypatch.setattr("agent.llm.has_credentials_for_model", lambda model_spec: False)
    monkeypatch.setattr(nodes, "extract_query_filters_from_question", lambda question: QueryFilters())
    monkeypatch.setattr(nodes, "rerank_chunks_by_bge_reranker", lambda query, chunks, top_k: chunks[:top_k])
    monkeypatch.setattr(
        agent_retrieval, "search_chunks_by_multiple_queries",
        lambda queries, top_k, query_filters: [RetrievedChunk(score=1.0, payload=evidence)],
    )

    # Exercise API startup and shutdown without locking the project's index.
    monkeypatch.setattr(run_answer_api, "get_local_qdrant_client", cache(lambda: QdrantClient(path=str(tmp_path))))
    with TestClient(run_answer_api.app) as client:
        yield client


# 질문과 기준일을 보내면 마스킹된 질문과 기준일이 포함된 최종 답변을 받는지 확인한다.
def test_api_returns_answer(answer_api_client: TestClient) -> None:
    response = answer_api_client.post(
        "/api", json={"question": "010-1234-5678 명의 예금 이율은?", "as_of": "2025-02-01"},
    )

    assert response.status_code == 200
    answer = response.json()
    assert answer["question"] == "[전화번호] 명의 예금 이율은?"
    assert answer["query_filters"]["effective_on"] == "2025-02-01"
    assert answer["answer"]
    assert answer["abstained"] is False


# 스트림이 진행 이벤트를 순서대로 보내고 마지막에 JSON 경로와 같은 답변을 보내는지 확인한다.
def test_stream_returns_progress(answer_api_client: TestClient) -> None:
    # 같은 질문의 JSON 응답을 스트림의 최종 응답과 비교한다.
    request = {"question": "만기 후 이율은?", "as_of": "2025-02-01"}
    expected_answer = answer_api_client.post("/api", json=request).json()

    # SSE 프레임에서 이벤트 이름과 JSON 본문을 읽는다.
    response = answer_api_client.post("/api/stream", json=request)
    frames = response.text.strip().split("\n\n")
    event_names = [frame.splitlines()[0] for frame in frames]
    event_data = [json.loads(frame.splitlines()[1].removeprefix("data: ")) for frame in frames]

    # 진행 순서를 확인하고 요청마다 달라지는 경과 시간은 값의 범위만 검사한다.
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert event_names == ["event: progress"] * 6 + ["event: answer"]
    assert [data["step"] for data in event_data[:-1]] == ["preprocess", "selfquery", "retrieve", "grade", "calc", "answer"]
    streamed_answer = event_data[-1]
    assert streamed_answer.pop("elapsed_ms") >= 0
    expected_answer.pop("elapsed_ms")
    assert streamed_answer == expected_answer


# 두 경로 모두 공백 질문 또는 잘못된 기준일을 받으면 422를 반환하는지 확인한다.
@pytest.mark.parametrize("endpoint", ["/api", "/api/stream"])
@pytest.mark.parametrize("body", [{"question": "   "}, {"question": "예금", "as_of": "2025-02-30"}])
def test_api_rejects_invalid_input(answer_api_client: TestClient, endpoint: str, body: object) -> None:
    response = answer_api_client.post(endpoint, json=body)

    assert response.status_code == 422


# 검색 중 예외가 나면 스트림이 최종 답변 대신 내부 정보가 없는 오류 이벤트로 끝나는지 확인한다.
def test_stream_ends_on_error(answer_api_client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def fail_search(queries: list[str], top_k: int, query_filters: QueryFilters) -> None:
        raise RuntimeError("private backend detail")

    monkeypatch.setattr(agent_retrieval, "search_chunks_by_multiple_queries", fail_search)

    response = answer_api_client.post("/api/stream", json={"question": "만기 후 이율은?"})

    assert response.status_code == 200
    event_name, event_data = response.text.strip().split("\n\n")[-1].splitlines()
    assert event_name == "event: error"
    assert json.loads(event_data.removeprefix("data: ")) == {"message": "답변 생성에 실패했습니다."}
    assert "event: answer" not in response.text
    assert "private backend detail" not in response.text
