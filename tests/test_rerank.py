from retrieval.rerank import sort_chunks_by_rerank_scores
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
