import pytest

from agent.calculation_node import (
    build_not_calculable_outcome,
    build_parameter_extraction_schema,
    calculate_from_extracted_parameters,
    coerce_numeric_strings_in_parameters,
    question_gives_calculation_values,
)
from agent.schemas import ExtractedCalculationParameters
from calculation.calculation_specs import load_calculation_specs


# 금액·기간이 있으면 True, 연도·날짜·조항 번호만 있으면 값이 아니므로 False 인지 확인
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("3년 만기 주담대를 2년 후 1억원 상환하면 중도상환해약금은?(요율 1.4%)", True),
        ("2014년 설명서 기준 중도상환수수료는?", False),
        ("2024-10-17 시행 약관 제7조 제2항의 연체이자는?", False),
    ],
)
def test_question_gives_values(question, expected):
    assert question_gives_calculation_values(question) is expected


# 문자열 숫자·불리언은 변환하고, 숫자가 아닌 문자열은 그대로 두는지 확인
def test_coerce_numeric_strings():
    coerced = coerce_numeric_strings_in_parameters(
        {"amount": "100,000,000", "fee_rate_pct": "1.4", "leap_year": "true", "rounding": "truncate_won"}
    )

    assert coerced == {"amount": 100000000, "fee_rate_pct": 1.4, "leap_year": True, "rounding": "truncate_won"}


def calculate(tool_name: str, params: dict, question: str):
    calculator_spec = load_calculation_specs().calculators[tool_name]
    extracted_parameters = ExtractedCalculationParameters(params=params)

    return calculate_from_extracted_parameters(tool_name, calculator_spec, extracted_parameters, question)


# 모델이 채울 스키마가 설명이 있는 파라미터를 모두 필수 키로 요구하는지 확인(빠뜨리지 않고 null 로라도 적게 한다)
def test_extraction_schema_requires_all():
    calculator_spec = load_calculation_specs().calculators["delinquency_interest"]

    required_keys = set(build_parameter_extraction_schema(calculator_spec)["required"])

    assert required_keys >= calculator_spec.from_question.keys() | calculator_spec.from_document.keys()


# null 로 온 선택 파라미터는 무시하고 문자열 숫자는 바꿔서 계산하며, 계산 카드 제목으로 Tool 라벨을 남기는지 확인
def test_calculate_ignores_nulls():
    outcome = calculate(
        "prepayment_fee",
        {
            "amount": "100,000,000", "fee_rate_pct": "1.4", "days_remaining": 365, "days_total": 1095,
            "exempt_amount": None, "leap_year": None,
        },
        "3년 만기 주담대를 2년 후 1억원 상환하면?(요율 1.4%)",
    )

    assert outcome.result.value == 466_666
    assert outcome.tool_label == load_calculation_specs().calculators["prepayment_fee"].label


# 금액이 없어도 면제 기준과 남은 개월수를 알면 면제(0원)로 판정하는지 확인(S30)
def test_calculate_waiver_without_amount():
    outcome = calculate(
        "prepayment_fee", {"waiver_months": 3, "months_to_maturity": 1, "amount": None, "fee_rate_pct": ""},
        "3년 만기를 2년 11개월 시점에 상환하면 해약금이 붙나요?",
    )

    assert outcome.result.value == 0


# 질문에 값이 없으면 근거의 예시 금액으로 계산하지 않고 금액을 물어보는지 확인
def test_calculate_rejects_example_amount():
    outcome = calculate(
        "prepayment_fee", {"amount": 100_000_000, "fee_rate_pct": 1.4, "days_remaining": 365, "days_total": 1095},
        "2014년 설명서 기준 중도상환수수료는?",
    )

    assert outcome.result.value is None
    assert outcome.missing == ["amount"]


# 함수가 거부하는 값이 오면 예외 대신 어떤 값이 문제인지 이유를 남기는지 확인
def test_calculate_rejected_value():
    outcome = calculate(
        "savings_early_termination_rate",
        {"base_rate_pct": 5.0, "ratio": 60, "months_elapsed": 7, "months_contract": 24},
        "24개월 적금을 7개월 만에 해지하면?",
    )

    assert outcome.result.value is None
    assert "적용률" in outcome.result.abstain_reason


# 해지환급금은 산출방법서 안내를 남기고, 목록에 없는 일반 질문에는 아무 안내도 만들지 않는지 확인(S39, S28)
def test_not_calculable_outcome():
    calculation_specs = load_calculation_specs()

    surrender_value_outcome = build_not_calculable_outcome("해지환급금", calculation_specs)

    assert "산출방법서" in surrender_value_outcome.result.abstain_reason
    assert build_not_calculable_outcome("", calculation_specs) is None
