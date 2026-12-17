import httpx
import pytest

from retrieval import rerank
from retrieval.cloudflare_rerank import parse_cloudflare_rerank_response
from retrieval.rerank import rerank_chunks_by_provider, sort_chunks_by_rerank_scores
from test_hybrid_search import make_hits


# rerank 점수가 높은 순으로 다시 정렬하고, 점수를 rerank 점수로 바꾸고, top_k로 자르는지 확인
def test_rerank_sorts_by_rerank_score():
    reranked_hits = sort_chunks_by_rerank_scores(make_hits("a", "b", "c"), [0.1, 0.9, 0.5], top_k=2)

    assert [hit.payload.chunk_id for hit in reranked_hits] == ["b", "c"]
    assert [hit.score for hit in reranked_hits] == [0.9, 0.5]


# rerank 점수가 같으면 기존 검색 순서를 유지하는지 확인
def test_rerank_keeps_retrieval_order_on_ties():
    reranked_hits = sort_chunks_by_rerank_scores(make_hits("a", "b"), [0.5, 0.5], top_k=10)

    assert [hit.payload.chunk_id for hit in reranked_hits] == ["a", "b"]


# Cloudflare 응답이 점수순으로 와도 id 로 요청 순서에 맞춰 점수를 돌려주는지 확인
def test_parse_rerank_restores_order():
    body = {"success": True, "result": {"response": [{"id": 1, "score": 0.9}, {"id": 0, "score": 0.1}]}}

    assert parse_cloudflare_rerank_response(httpx.Response(200, json=body), expected_count=2) == [0.1, 0.9]


# 실패 응답이거나 점수가 빠진 후보가 있으면 예외를 내는지 확인
@pytest.mark.parametrize("body", [
    {"success": False, "errors": [{"code": 10000, "message": "auth"}]},
    {"success": True, "result": {"response": [{"id": 1, "score": 0.9}]}},
])
def test_parse_rerank_rejects_bad_body(body):
    with pytest.raises(RuntimeError):
        parse_cloudflare_rerank_response(httpx.Response(200, json=body), expected_count=2)


# cloudflare 를 고르면 로컬 모델 없이 Cloudflare 점수로 정렬하는지 확인
def test_rerank_by_cloudflare(monkeypatch):
    monkeypatch.setattr(rerank, "get_cloudflare_credentials", lambda: None)
    monkeypatch.setattr(rerank, "get_bge_reranker", lambda: pytest.fail("local model must not load"))
    monkeypatch.setattr(rerank, "score_texts_with_cloudflare_bge_reranker", lambda query, texts, credentials: [0.1, 0.9])

    reranked_hits = rerank_chunks_by_provider("질문", make_hits("a", "b"), top_k=1, provider="cloudflare")

    assert [hit.payload.chunk_id for hit in reranked_hits] == ["b"]
