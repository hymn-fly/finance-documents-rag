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

RAW_PHONE_NUMBER = "010-1234-5678"


@pytest.fixture
def logged_api_client(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[TestClient]:
    # Run the graph on one fixed chunk, with no network calls, and log into tmp_path.
    evidence_text = "만기 후 이율은 연 0.1% 입니다. " * 20
    evidence = ChunkPointPayload(
        chunk_id="deposit#7", doc_id="deposit", text=evidence_text,
        article="제7조", article_title="만기 후 이율", seq=7, page_start=3, page_end=3, n_chars=len(evidence_text),
        doc_type="상품설명서", issuer="은행", product="정기예금", generation="", category="수신",
        format="pdf", parser_name="test",
    )
    monkeypatch.setattr(agent_graph, "configure_langsmith_tracing", lambda: None)
    monkeypatch.setattr("agent.llm.has_credentials_for_model", lambda model_spec: False)
    monkeypatch.setattr(nodes, "extract_query_filters_from_question", lambda question: QueryFilters(issuer="은행"))
    monkeypatch.setattr(nodes, "rerank_chunks_by_provider", lambda query, chunks, top_k, provider: chunks[:top_k])
    monkeypatch.setattr(nodes, "add_split_table_neighbors", lambda chunks: chunks)
    monkeypatch.setattr(
        agent_retrieval, "search_chunks_by_multiple_queries",
        lambda queries, top_k, query_filters: [RetrievedChunk(score=0.87654, payload=evidence)],
    )
    monkeypatch.setattr(log_writer, "API_LOG_DIRECTORY", tmp_path / "logs")

    monkeypatch.setattr(run_answer_api, "get_local_qdrant_client", cache(lambda: QdrantClient(path=str(tmp_path))))
    with TestClient(run_answer_api.app) as client:
        yield client


def read_log_lines(log_directory: Path, request_id: str) -> list[dict]:
    log_lines = [json.loads(line) for path in log_directory.glob("*.jsonl") for line in path.read_text().splitlines()]

    return [line for line in log_lines if line["request_id"] == request_id]


# 스트림 한 번이 헤더의 request_id 로 request → 단계별 step → answer 줄을 남기고, 필터·청크 점수·판정이 기록되는지 확인한다.
def test_log_records_request_flow(logged_api_client: TestClient, tmp_path: Path) -> None:
    response = logged_api_client.post("/api/stream", json={"question": "예금 만기 후 이율은?"})

    request_id = response.headers["x-request-id"]
    log_lines = read_log_lines(tmp_path / "logs", request_id)
    step_by_name = {line["step"]: line for line in log_lines if line["event"] == "step"}

    assert [line["event"] for line in log_lines] == ["request"] + ["step"] * 6 + ["answer"]
    assert log_lines[0]["endpoint"] == "/api/stream"
    assert step_by_name["selfquery"]["query_filters"]["issuer"] == "은행"
    assert step_by_name["retrieve"]["chunks"] == [{"chunk_id": "deposit#7", "score": 0.8765}]
    assert step_by_name["grade"]["grade"] == "sufficient"
    assert all(line["duration_ms"] >= 0 for line in step_by_name.values())
    assert log_lines[-1]["abstained"] is False


# 개인정보가 든 질문은 마스킹된 질문만 로그에 남고 원문 번호는 파일 어디에도 없는지 확인한다.
def test_log_keeps_masked_question(logged_api_client: TestClient, tmp_path: Path) -> None:
    response = logged_api_client.post("/api", json={"question": f"{RAW_PHONE_NUMBER} 명의 예금 이율은?"})

    request_line = read_log_lines(tmp_path / "logs", response.headers["x-request-id"])[0]
    assert request_line["question"] == "[전화번호] 명의 예금 이율은?"
    assert request_line["detected_personal_information"] == ["전화번호"]
    assert all(RAW_PHONE_NUMBER not in path.read_text() for path in (tmp_path / "logs").glob("*.jsonl"))


# 검색이 실패하면 error 줄이 같은 request_id 로 남는지 확인한다.
def test_log_records_error(logged_api_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def fail_search(queries: list[str], top_k: int, query_filters: QueryFilters) -> None:
        raise RuntimeError("qdrant down")

    monkeypatch.setattr(agent_retrieval, "search_chunks_by_multiple_queries", fail_search)

    response = logged_api_client.post("/api/stream", json={"question": "만기 후 이율은?"})

    error_line = read_log_lines(tmp_path / "logs", response.headers["x-request-id"])[-1]
    assert error_line["event"] == "error"
    assert error_line["error_type"] == "RuntimeError"


# 로그 디렉터리를 만들 수 없어도(같은 이름의 파일) 답변은 정상으로 나가는지 확인한다.
def test_log_failure_keeps_answer(logged_api_client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    blocking_file = tmp_path / "not_a_directory"
    blocking_file.write_text("")
    monkeypatch.setattr(log_writer, "API_LOG_DIRECTORY", blocking_file / "logs")

    response = logged_api_client.post("/api", json={"question": "만기 후 이율은?"})

    assert response.status_code == 200
    assert response.json()["answer"]
