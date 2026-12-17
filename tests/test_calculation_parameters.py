import pytest

from agent.calculation_node import (
    coerce_numeric_strings_in_parameters,
    normalize_extracted_calculation_parameters,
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


# 질문이 값을 주면 missing 을 필수 파라미터 이름으로 좁히고 선택 파라미터는 버리는지 확인
def test_normalize_narrows_missing():
    extracted = ExtractedCalculationParameters(
        tool="prepayment_fee",
        params={"amount": "100000000"},
        missing=["요율 fee_rate_pct 가 ( )% 로 비어 있음", "윤년이 끼는 경우 days_remaining"],
    )

    normalized = normalize_extracted_calculation_parameters(
        extracted, "2년 후 1억원 상환하면 수수료는?", load_calculation_specs()
    )

    assert normalized.missing == ["fee_rate_pct"]
    assert normalized.params == {"amount": 100000000}


# 질문에 값이 없으면 근거의 예시 금액을 쓰지 않도록 질문이 줘야 할 필수 항목을 missing 에 넣는지 확인
def test_normalize_flags_question_values():
    extracted = ExtractedCalculationParameters(
        tool="prepayment_fee", params={"amount": 100000000, "fee_rate_pct": 1.4}
    )

    normalized = normalize_extracted_calculation_parameters(
        extracted, "2014년 설명서 기준 중도상환수수료는?", load_calculation_specs()
    )

    assert normalized.missing == ["amount"]
