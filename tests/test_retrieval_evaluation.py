from evaluation.retrieval_evaluation import get_first_rank, rank_gold_chunks_in_retrieved_ids


# 정답 청크별 검색 순위(1부터)를 매기고, 검색 결과에 없으면 None을 주는지 확인
def test_rank_gold_chunks_marks_missing():
    ranks = rank_gold_chunks_in_retrieved_ids(["b", "z"], ["a", "b", "c"])

    assert ranks == {"b": 2, "z": None}


# 여러 정답 중 가장 앞선 순위를 고르고, 하나도 없으면 None인지 확인
def test_first_rank_picks_best_or_none():
    assert get_first_rank({"a": 6, "b": 2}) == 2
    assert get_first_rank({"a": None}) is None
