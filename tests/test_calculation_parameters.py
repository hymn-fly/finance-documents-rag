from datetime import date

from agent import calculation_node
from agent.calculation_node import (
    build_not_calculable_outcome,
    build_parameter_extraction_schema,
    calculate_from_extracted_parameters,
    calculate_planned_cases,
    coerce_numeric_strings_in_parameters,
    merge_extracted_parameters,
    select_chunks_of_case_generation,
)
from agent.schemas import CalculationCase, CalculationPlan, ExtractedCalculationParameters
from calculation.calculation_specs import load_calculation_specs
from index.schemas import ChunkPointPayload, RetrievedChunk


# 문자열 숫자·불리언은 변환하고, 숫자가 아닌 문자열은 그대로 두는지 확인
def test_coerce_numeric_strings():
    coerced = coerce_numeric_strings_in_parameters(
        {"amount": "100,000,000", "fee_rate_pct": "1.4", "leap_year": "true", "rounding": "truncate_won"}
    )

    assert coerced == {"amount": 100000000, "fee_rate_pct": 1.4, "leap_year": True, "rounding": "truncate_won"}


def calculate(tool_name: str, params: dict):
    calculator_spec = load_calculation_specs().calculators[tool_name]
    extracted_parameters = ExtractedCalculationParameters(params=merge_extracted_parameters(params, {}))

    return calculate_from_extracted_parameters(
        CalculationCase(label="", tool=tool_name), calculator_spec, extracted_parameters,
    )


# 모델이 채울 스키마가 설명이 있는 파라미터를 모두 필수 키로 요구하는지 확인(빠뜨리지 않고 null 로라도 적게 한다)
def test_extraction_schema_requires_all():
    calculator_spec = load_calculation_specs().calculators["delinquency_interest"]

    descriptions = calculator_spec.from_question | calculator_spec.from_document
    extraction_schema = build_parameter_extraction_schema(calculator_spec, descriptions, with_basis=True)

    assert set(extraction_schema["required"]) == descriptions.keys() | {"basis_article", "basis_quote"}


# null 로 온 선택 파라미터는 무시하고 문자열 숫자는 바꿔서 계산하며, 계산 카드 제목으로 Tool 라벨을 남기는지 확인
def test_calculate_ignores_nulls():
    outcome = calculate(
        "prepayment_fee",
        {
            "amount": "100,000,000", "fee_rate_pct": "1.4", "days_remaining": 365, "days_total": 1095,
            "exempt_amount": None, "leap_year": None,
        },
    )

    assert outcome.result.value == 466_666
    assert outcome.tool_label == load_calculation_specs().calculators["prepayment_fee"].label


# 금액이 없어도 면제 기준과 남은 개월수를 알면 면제(0원)로 판정하는지 확인(S30)
def test_calculate_waiver_without_amount():
    outcome = calculate(
        "prepayment_fee", {"waiver_months": 3, "months_to_maturity": 1, "amount": None, "fee_rate_pct": ""},
    )

    assert outcome.result.value == 0


# 함수가 거부하는 값이 오면 예외 대신 어떤 값이 문제인지 이유를 남기는지 확인
def test_calculate_rejected_value():
    outcome = calculate(
        "savings_early_termination_rate",
        {
            "base_rate_pct": 5.0, "band_kind": "ratio", "band_value_pct": 600,
            "months_elapsed": 7, "months_contract": 24,
        },
    )

    assert outcome.result.value is None
    assert "구간 값" in outcome.result.abstain_reason


# 해지환급금은 산출방법서 안내를 남기고, 목록에 없는 일반 질문에는 아무 안내도 만들지 않는지 확인(S39, S28)
def test_not_calculable_outcome():
    calculation_specs = load_calculation_specs()

    surrender_value_outcome = build_not_calculable_outcome("해지환급금", calculation_specs)

    assert "산출방법서" in surrender_value_outcome.result.abstain_reason
    assert build_not_calculable_outcome("", calculation_specs) is None


def plan_silson_cases(*case_labels: str) -> CalculationPlan:
    cases = [CalculationCase(label=label, tool="silson_noncovered_payout") for label in case_labels]

    return CalculationPlan(reason="", cases=cases, not_calculable_topic="")


# 약관에서 읽은 값. 특약1 은 3만원/30%/70%, 특약2 는 5만원/50%/50% 이다.
DOCUMENT_VALUES = {
    "특약1": {"fixed_deductible": 30_000, "coinsurance_pct": 30, "payout_pct": 70},
    "특약2": {"fixed_deductible": 50_000, "coinsurance_pct": 50, "payout_pct": 50},
}


def fake_question_extraction(question, case_label, calculator_spec, chat_model):
    if "통원" in case_label:
        return {"amount": "150,000", "kind": "outpatient"}

    return {"amount": 2_000_000, "kind": "inpatient"}


# 특약 2개 × 통원·입원의 4건을 따로 계산해 질문한 순서대로 돌려주는지 확인(C13)
def test_cases_each_calculated(monkeypatch):
    def fake_document_extraction(question, case_label, chunks, calculator_spec, parameter_descriptions, chat_model):
        return ExtractedCalculationParameters(params=DOCUMENT_VALUES[case_label.split()[0]])

    monkeypatch.setattr(calculation_node, "extract_parameters_from_question", fake_question_extraction)
    monkeypatch.setattr(calculation_node, "extract_parameters_from_document", fake_document_extraction)

    calculations = calculate_planned_cases(
        "질문", plan_silson_cases("특약1 통원", "특약1 입원", "특약2 통원", "특약2 입원"), [], chat_model=None,
    )

    assert [outcome.result.value for outcome in calculations] == [105_000, 1_400_000, 75_000, 1_000_000]


# 한 건의 추출이 예외로 끝나도 다른 건은 계산하고, 실패한 건에는 이유를 남기는지 확인
def test_cases_one_fails(monkeypatch):
    def fail_for_second_rider(question, case_label, chunks, calculator_spec, parameter_descriptions, chat_model):
        if case_label.startswith("특약2"):
            raise RuntimeError("timeout")
        return ExtractedCalculationParameters(params=DOCUMENT_VALUES["특약1"])

    monkeypatch.setattr(calculation_node, "extract_parameters_from_question", fake_question_extraction)
    monkeypatch.setattr(calculation_node, "extract_parameters_from_document", fail_for_second_rider)

    calculations = calculate_planned_cases(
        "질문", plan_silson_cases("특약1 통원", "특약2 통원"), [], chat_model=None,
    )

    assert [outcome.result.value for outcome in calculations] == [105_000, None]
    assert calculations[1].result.abstain_reason


# 첫 추출에서 빠진 문서 값만 한 번 더 뽑고, 질문이 준 요율은 문서 값보다 우선하는지 확인
def test_case_retries_missing_value(monkeypatch):
    requested_names = []

    def find_payout_on_retry(question, case_label, chunks, calculator_spec, parameter_descriptions, chat_model):
        requested_names.append(set(parameter_descriptions))
        found_values = {"payout_pct": 70} if len(requested_names) == 2 else {"payout_pct": None}
        return ExtractedCalculationParameters(params=found_values)

    monkeypatch.setattr(calculation_node, "extract_parameters_from_question", fake_question_extraction)
    monkeypatch.setattr(calculation_node, "extract_parameters_from_document", find_payout_on_retry)

    calculations = calculate_planned_cases("질문", plan_silson_cases("특약1 입원"), [], chat_model=None)

    assert calculations[0].result.value == 1_400_000
    assert requested_names[1] == {"payout_pct"}
    assert merge_extracted_parameters({"fee_rate_pct": 1.4}, {"fee_rate_pct": 0.6}) == {"fee_rate_pct": 1.4}


def make_generation_chunk(generation: str, effective_from: date | None) -> RetrievedChunk:
    payload = ChunkPointPayload(
        chunk_id=f"silson{generation}#본문#1", doc_id="silson", text="공제금액", article="", article_title="", seq=1,
        page_start=1, page_end=1, n_chars=4, doc_type="표준약관", issuer="", product="실손의료보험",
        generation=generation, category="보험", format="pdf", parser_name="test", effective_from=effective_from,
    )

    return RetrievedChunk(score=1.0, payload=payload)


# 건 이름이 세대를 말하면 그 세대, '현행'이면 시행일이 가장 늦은 세대의 근거만 원래 번호로 남기는지 확인(C12)
def test_select_case_generation():
    chunks = [
        make_generation_chunk("4세대", date(2024, 12, 20)),
        make_generation_chunk("", None),
        make_generation_chunk("5세대", date(2026, 5, 6)),
    ]

    assert list(select_chunks_of_case_generation("4세대 의원 외래", chunks)) == [1, 2]
    assert list(select_chunks_of_case_generation("현행 의원 외래", chunks)) == [2, 3]
