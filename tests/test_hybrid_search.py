import pytest

from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.hybrid_search import fuse_retrieved_chunks_by_reciprocal_rank


def make_hits(*chunk_ids: str) -> list[RetrievedChunk]:
    return [
        RetrievedChunk(
            score=1.0,
            payload=ChunkPointPayload(
                chunk_id=chunk_id, doc_id="doc", text=chunk_id, article="", article_title="", seq=1, page_start=1,
                page_end=1, n_chars=1, doc_type="약관", issuer="테스트", product="예금", generation="",
                category="예금", format="pdf", parser_name="test",
            ),
        )
        for chunk_id in chunk_ids
    ]


# 두 목록에 모두 나온 청크가 한쪽 1위 청크보다 앞서고, 점수가 RRF 합인지 확인
def test_rrf_prefers_chunks_in_both_lists():
    ranked_lists = [make_hits("dense_only", "both"), make_hits("both", "bm25_only")]

    fused_hits = fuse_retrieved_chunks_by_reciprocal_rank(ranked_lists, top_k=10)

    assert [hit.payload.chunk_id for hit in fused_hits] == ["both", "dense_only", "bm25_only"]
    assert fused_hits[0].score == pytest.approx(1 / 62 + 1 / 61)


# top_k로 자르고, 점수가 같으면 먼저 나온 청크가 앞서는지 확인
def test_rrf_cuts_top_k_with_stable_ties():
    fused_hits = fuse_retrieved_chunks_by_reciprocal_rank([make_hits("a", "b"), make_hits("c", "d")], top_k=3)

    assert [hit.payload.chunk_id for hit in fused_hits] == ["a", "c", "b"]
