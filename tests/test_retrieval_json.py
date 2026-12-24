import json
from pathlib import Path

from agent.schemas import CalculationOutcome
from calculation.schemas import CalculationResult
from evaluation.retrieval_json import build_retrieval_evaluation_record, save_retrieval_json
from evaluation.schemas import GoldenQuestion, QuestionRetrievalResult
from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.schemas import QueryFilters

QUESTION = GoldenQuestion(
    id="Q1", question="1억원을 상환하면 해약금은?", answer="466,666원", gold_chunk_ids=["hana#1", "hana#2"],
)


def make_result(*chunk_ids: str, first_rank: int | None) -> QuestionRetrievalResult:
    retrieved_chunks = [
        RetrievedChunk(
            score=1.0,
            payload=ChunkPointPayload(
                chunk_id=chunk_id, doc_id="hana", text="본문", article="", article_title="", seq=1, page_start=1,
                page_end=1, n_chars=2, doc_type="약관", issuer="하나은행", product="주택담보대출", generation="",
                category="여신", format="pdf", parser_name="test",
            ),
        )
        for chunk_id in chunk_ids
    ]

    return QuestionRetrievalResult(
        question_id="Q1", first_rank=first_rank, reciprocal_rank=0.5, recall_at_5=0.5, ranks_by_gold_chunk_id={},
        retrieved_chunks=retrieved_chunks, elapsed_ms=1.0,
    )


# 저장한 JSON 을 다시 읽으면 질문, 정답, 생성 답변과 중복 없는 안내, 검색 순서, 필터, 계산 파라미터가 그대로인지 확인
def test_json_round_trip(tmp_path):
    calculation = CalculationOutcome(
        case_label="1억원 상환", tool="prepayment_fee", params={"amount": 100000000, "rounding": "원 미만 절사"},
        missing=["fee_rate_pct"], result=CalculationResult(),
    )
    record = build_retrieval_evaluation_record(
        QUESTION, make_result("kb#9", "hana#2", first_rank=2), "hybrid+selfquery", QueryFilters(issuer="하나은행"),
        {"calculations": [calculation], "notices": ["요율이 없습니다"]},
        {"grade": "sufficient", "answer": "해약금은 466,666원입니다. [2]", "notices": ["심의필 만료", "심의필 만료"]},
    )

    output_path = tmp_path / "eval" / "retrieval.json"
    save_retrieval_json([record], output_path)

    assert json.loads(output_path.read_text(encoding="utf-8")) == [{
        "run": "hybrid+selfquery",
        "question_id": "Q1",
        "question": "1억원을 상환하면 해약금은?",
        "expected_answer": "466,666원",
        "generated_answer": "해약금은 466,666원입니다. [2]",
        "answer_notices": ["심의필 만료"],
        "evidence_grade": "sufficient",
        "gold_chunk_ids": ["hana#1", "hana#2"],
        "retrieved_chunk_ids": ["kb#9", "hana#2"],
        "extracted_filters": {"issuer": "하나은행"},
        "calculations": [{
            "case_label": "1억원 상환",
            "tool": "prepayment_fee",
            "filled_parameters": {"amount": 100000000, "rounding": "원 미만 절사"},
            "missing_parameters": ["fee_rate_pct"],
        }],
        "calculation_notices": ["요율이 없습니다"],
        "first_rank": 2,
        "reciprocal_rank": 0.5,
        "recall_at_5": 0.5,
    }]


# self-query, 파라미터 추출, 답변 생성을 모두 끄면 해당 값이 null 인지 확인
def test_record_null_when_off():
    record = build_retrieval_evaluation_record(
        QUESTION, make_result("kb#9", first_rank=None), "hybrid", None, None, None,
    )

    assert record.extracted_filters is None
    assert record.calculations is None
    assert record.generated_answer is None
    assert record.expected_answer == "466,666원"
