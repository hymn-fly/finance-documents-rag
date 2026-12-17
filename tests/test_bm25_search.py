import pytest

from index.schemas import ChunkPointPayload
from retrieval.bm25_search import build_bm25_chunk_index, rank_chunks_in_bm25_index, tokenize_korean_text_for_bm25
from retrieval.schemas import QueryFilters


def make_payload(chunk_id: str, text: str, issuer: str = "테스트") -> ChunkPointPayload:
    return ChunkPointPayload(
        chunk_id=chunk_id, doc_id=chunk_id.split("#")[0], text=text, article="", article_title="", seq=1,
        page_start=1, page_end=1, n_chars=len(text), doc_type="약관", issuer=issuer, product="예금",
        generation="", category="예금", format="pdf", parser_name="test",
    )


# 띄어 쓴 조항 번호와 "조의" 번호를 하나의 표준 토큰으로 바꾸고, 앞자리 0을 없애는지 확인
@pytest.mark.parametrize(
    ("text", "expected_article_tokens"),
    [("제 15 조에 따라", ["제15조"]), ("제4조의2(청약철회)", ["제4조의2"]), ("제015조", ["제15조"])],
)
def test_tokenize_normalizes_article(text, expected_article_tokens):
    tokens = tokenize_korean_text_for_bm25(text)

    assert [token for token in tokens if token.startswith("제")] == expected_article_tokens


# 조항 번호의 숫자가 따로 다시 토큰화되지 않고, 조사·어미는 빠지며 숫자 끝의 마침표가 제거되는지 확인
def test_tokenize_keeps_content_terms_only():
    assert tokenize_korean_text_for_bm25("제4조의2에 따라 보험금을 지급합니다") == ["제4조의2", "따르", "보험금", "지급"]
    assert tokenize_korean_text_for_bm25("연 2024. 계약") == ["연", "2024", "계약"]


# 질의 키워드가 많이 겹치는 청크부터 반환하고, 겹치는 단어가 없는 청크는 빼는지 확인
def test_bm25_ranks_matching_chunks():
    bm25_chunk_index = build_bm25_chunk_index([
        make_payload("deposit#1", "정기예금 중도해지 이율은 연 1.4%를 적용합니다"),
        make_payload("deposit#2", "정기예금 만기 이율은 연 3.0%입니다"),
        make_payload("card#1", "신용카드 연회비 안내"),
        make_payload("loan#1", "주택담보대출 상환 방법"),
        make_payload("silson#1", "실손의료보험 보험금 청구"),
        make_payload("blank#1", ""),
    ])

    hits = rank_chunks_in_bm25_index(bm25_chunk_index, "정기예금 중도해지 이율", top_k=5)

    assert [hit.payload.chunk_id for hit in hits] == ["deposit#1", "deposit#2"]
    assert hits[0].score > hits[1].score > 0


# 필터를 주면 점수가 더 높아도 조건에 맞지 않는 청크는 건너뛰고, 맞는 청크로 top_k 개를 채우는지 확인
def test_bm25_applies_query_filters():
    bm25_chunk_index = build_bm25_chunk_index([
        make_payload("kb#1", "중도해지 이율과 중도해지 이율 표", issuer="KB국민은행"),
        make_payload("kakao#1", "중도해지 이율은 연 2.0%입니다", issuer="카카오뱅크"),
        make_payload("kakao#2", "만기 후 이율 안내", issuer="카카오뱅크"),
        make_payload("card#1", "신용카드 연회비 안내"),
        make_payload("loan#1", "주택담보대출 상환 방법"),
        make_payload("silson#1", "실손의료보험 보험금 청구"),
    ])

    hits = rank_chunks_in_bm25_index(
        bm25_chunk_index, "중도해지 이율", top_k=1, query_filters=QueryFilters(issuer="카카오뱅크"),
    )

    assert [hit.payload.chunk_id for hit in hits] == ["kakao#1"]
