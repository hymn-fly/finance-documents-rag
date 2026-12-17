import inspect

import pytest
from pydantic import ValidationError

from calculation import financial_calculators
from calculation.calculation_specs import load_calculation_specs
from calculation.financial_calculators import (
    card_overseas_charge,
    delinquency_interest,
    delinquency_rate,
    prepayment_fee,
    savings_early_termination_rate,
)


# 골든셋 계산 문항(S31~S34)의 정답 값이 나오는지 확인
@pytest.mark.parametrize(
    ("calculator", "arguments", "expected_value"),
    [
        (
            savings_early_termination_rate,
            {"base_rate_pct": 5.0, "ratio": 0.6, "months_elapsed": 7, "months_contract": 24},
            0.875,
        ),
        (
            prepayment_fee,
            {"amount": 100_000_000, "fee_rate_pct": 1.4, "days_remaining": 365, "days_total": 1095},
            466_666,
        ),
        (
            prepayment_fee,
            {"amount": 100_000_000, "fee_rate_pct": 1.4, "days_remaining": 365, "days_total": 1095, "leap_year": True},
            467_518,
        ),
        (
            delinquency_interest,
            {
                "principal": 120_000_000, "contract_rate_pct": 5, "penalty_add_pct": 3,
                "overdue_interest_amount": 500_000, "months_overdue": 2,
            },
            803_333,
        ),
        (
            card_overseas_charge,
            {"usd": 1000, "tt_rate": 1400, "brand_fee_pct": 1.0, "service_fee_pct": 0.25},
            1_417_500,
        ),
    ],
)
def test_calculator_golden_values(calculator, arguments, expected_value):
    assert calculator(**arguments).value == expected_value


# 만기까지 면제 기준보다 짧게 남았으면 금액·요율이 없어도 0원(S30)인지 확인
def test_prepayment_fee_waived():
    assert prepayment_fee(waiver_months=3, months_to_maturity=1).value == 0


# 18% + 3%p 는 법정최고 20% 로 제한하고 법령 상수를 썼다고 표시하는지 확인
def test_delinquency_rate_legal_cap():
    result = delinquency_rate(normal_rate_pct=18)

    assert result.value == 20
    assert result.uses_law_constants


# 단위가 틀린 적용률(80)과 허용값 밖의 월수 규칙은 계산하지 않고 거부하는지 확인
@pytest.mark.parametrize("bad_argument", [{"ratio": 80}, {"ratio": 0.8, "month_rule": "경과월수 ÷ 계약월수"}])
def test_calculator_rejects_bad_values(bad_argument):
    with pytest.raises(ValidationError):
        savings_early_termination_rate(base_rate_pct=5.0, months_elapsed=7, months_contract=24, **bad_argument)


# calc_specs.yaml 의 파라미터가 모두 함수 인자이고, 필수 파라미터마다 설명이 있는지 확인
def test_specs_match_functions():
    for calculator_spec in load_calculation_specs().calculators.values():
        calculator = getattr(financial_calculators, calculator_spec.function.split(".")[-1])
        described_parameters = calculator_spec.from_question.keys() | calculator_spec.from_document.keys()

        assert described_parameters <= inspect.signature(calculator).parameters.keys()
        assert set(calculator_spec.required) <= described_parameters
