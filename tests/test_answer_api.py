import json
from collections.abc import Iterator
from functools import cache
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient

import run_answer_api
from agent import agent_graph, nodes
from api_log import log_writer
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
    monkeypatch.setattr(nodes, "rerank_chunks_by_provider", lambda query, chunks, top_k, provider: chunks[:top_k])
    monkeypatch.setattr(nodes, "add_split_table_neighbors", lambda chunks: chunks)
    monkeypatch.setattr(
        agent_retrieval, "search_chunks_by_multiple_queries",
        lambda queries, top_k, query_filters: [RetrievedChunk(score=1.0, payload=evidence)],
    )

    # Keep request logs out of backend/logs.
    monkeypatch.setattr(log_writer, "API_LOG_DIRECTORY", tmp_path / "logs")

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


def read_sse_frames(response_text: str) -> list[tuple[str, dict]]:
    frames = response_text.strip().split("\n\n")

    return [
        (frame.splitlines()[0].removeprefix("event: "), json.loads(frame.splitlines()[1].removeprefix("data: ")))
        for frame in frames
    ]


# 스트림이 단계 진행 → 답변 글자 → answer 노드 완료 → 최종 답변 순서로 오고, 글자를 이으면 JSON 경로의 답변과 같은지 확인한다.
def test_stream_event_order(answer_api_client: TestClient) -> None:
    # 같은 질문의 JSON 응답을 스트림의 최종 응답과 비교한다.
    request = {"question": "만기 후 이율은?", "as_of": "2025-02-01"}
    expected_answer = answer_api_client.post("/api", json=request).json()

    response = answer_api_client.post("/api/stream", json=request)
    frames = read_sse_frames(response.text)
    event_names = [event_name for event_name, _ in frames]
    token_count = event_names.count("token")

    # 진행 순서를 확인한다. 서버 내부 상태(state_update)는 클라이언트에 나가지 않는다.
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    assert event_names == ["progress"] * 5 + ["token"] * token_count + ["progress", "answer"]
    progress_data = [data for event_name, data in frames if event_name == "progress"]
    assert [data["step"] for data in progress_data] == ["preprocess", "selfquery", "retrieve", "grade", "calc", "answer"]
    assert all(set(data) == {"step", "duration_ms"} for data in progress_data)

    # 글자 조각을 이으면 최종 답변이고, 요청마다 달라지는 경과 시간은 값의 범위만 검사한다.
    streamed_answer = frames[-1][1]
    assert token_count > 1
    assert "".join(data["text"] for event_name, data in frames if event_name == "token") == streamed_answer["answer"]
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
    event_name, event_data = read_sse_frames(response.text)[-1]
    assert event_name == "error"
    assert event_data == {"message": "답변 생성에 실패했습니다.", "request_id": response.headers["x-request-id"]}
    assert "event: answer" not in response.text
    assert "private backend detail" not in response.text
