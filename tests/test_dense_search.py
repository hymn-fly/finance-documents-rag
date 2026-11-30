from datetime import date

from qdrant_client import QdrantClient, models

from index.cloudflare_embedding import BGE_M3_DENSE_DIMENSION
from index.qdrant_store import create_collection_if_missing, upsert_chunk_points
from retrieval import dense_search
from schemas import Chunk

CHUNK_META = {
    "doc_type": "표준약관", "issuer": "법제처", "product": "실손의료보험", "generation": "5세대",
    "effective_from": "2026-05-06", "effective_to": "", "category": "법령", "format": "pdf",
    "parser_name": "pymupdf_layout_pdfplumber_text",
}


def make_chunk(chunk_id: str, category: str) -> Chunk:
    return Chunk(
        chunk_id=chunk_id, doc_id=chunk_id.split("#")[0], text=f"{chunk_id} 본문", article="제1조",
        article_title="목적", seq=1, page_start=1, page_end=1, n_chars=10, meta={**CHUNK_META, "category": category},
    )


def make_vector(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (BGE_M3_DENSE_DIMENSION - 2)


def build_search_fixture(monkeypatch) -> None:
    client = QdrantClient(":memory:")
    create_collection_if_missing(client, "test")
    upsert_chunk_points(
        client, "test",
        [make_chunk("near#1", "법령"), make_chunk("far#1", "법령"), make_chunk("card#1", "카드")],
        [make_vector(1.0, 0.0), make_vector(0.0, 1.0), make_vector(0.9, 0.1)],
    )

    monkeypatch.setattr(dense_search, "get_local_qdrant_client", lambda: client)
    monkeypatch.setattr(dense_search, "get_cloudflare_credentials", lambda: None)
    monkeypatch.setattr(dense_search, "embed_query_with_cloudflare_bge_m3", lambda query, credentials: make_vector(1.0, 0.0))


# 질의 벡터와 가까운 순서로 top_k개를 반환하고 payload를 스키마로 복원하는지 확인
def test_search_returns_ranked_chunks(monkeypatch):
    build_search_fixture(monkeypatch)

    hits = dense_search.search_chunks_by_query("실손 보험금", top_k=2, collection_name="test")

    assert [hit.payload.chunk_id for hit in hits] == ["near#1", "card#1"]
    assert hits[0].score > hits[1].score
    assert hits[0].payload.effective_from == date(2026, 5, 6)


# 메타데이터 필터를 주면 조건에 맞는 청크만 검색되는지 확인
def test_search_applies_filter(monkeypatch):
    build_search_fixture(monkeypatch)
    category_filter = models.Filter(must=[models.FieldCondition(key="category", match=models.MatchValue(value="카드"))])

    hits = dense_search.search_chunks_by_query("실손 보험금", query_filter=category_filter, collection_name="test")

    assert [hit.payload.chunk_id for hit in hits] == ["card#1"]
