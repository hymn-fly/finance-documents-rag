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
    silson_outpatient_payout,
)


# 골든셋 계산 문항(S31~S34, C02)의 정답 값이 나오는지 확인
@pytest.mark.parametrize(
    ("calculator", "arguments", "expected_value"),
    [
        (
            savings_early_termination_rate,
            {
                "base_rate_pct": 5.0, "band_kind": "ratio", "band_value_pct": 60,
                "months_elapsed": 7, "months_contract": 24,
            },
            0.875,
        ),
        (
            savings_early_termination_rate,
            {
                "base_rate_pct": 5.0, "band_kind": "fixed", "band_value_pct": 0.1,
                "months_elapsed": 2, "months_contract": 24,
            },
            0.1,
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


# '3년 만기, 2년 후'를 개월로 받아 잔여일수를 구하고, 부과기간 3년을 면제 기준으로 잘못 읽어도 0원이 되지 않는지 확인(C09)
def test_prepayment_fee_from_months():
    result = prepayment_fee(
        amount=100_000_000, fee_rate_pct=0.6, months_total=36, months_elapsed=24, waiver_months=36,
    )

    assert result.value == 200_000


# 18% + 3%p 는 법정최고 20% 로 제한하고 법령 상수를 썼다고 표시하는지 확인
def test_delinquency_rate_legal_cap():
    result = delinquency_rate(normal_rate_pct=18)

    assert result.value == 20
    assert result.uses_law_constants


# 범위를 벗어난 구간 값(600%)과 허용값 밖의 월수 규칙은 계산하지 않고 거부하는지 확인
@pytest.mark.parametrize("bad_argument", [{"band_value_pct": 600}, {"month_rule": "경과월수 ÷ 계약월수"}])
def test_calculator_rejects_bad_values(bad_argument):
    arguments = {"base_rate_pct": 5.0, "band_kind": "ratio", "band_value_pct": 60} | bad_argument

    with pytest.raises(ValidationError):
        savings_early_termination_rate(months_elapsed=7, months_contract=24, **arguments)


# 적용률 60%를 0.6으로 읽어 오면 계산하지 않고 단위가 맞지 않는다고 알리는지 확인
def test_early_termination_ratio_unit():
    result = savings_early_termination_rate(
        base_rate_pct=5.0, band_kind="ratio", band_value_pct=0.6, months_elapsed=7, months_contract=24,
    )

    assert result.value is None
    assert "단위" in result.abstain_reason


# 상급종합병원 통원 80,000원(본인부담률 60%)이 5세대는 32,000원, 4세대는 60,000원인지 확인(C12)
@pytest.mark.parametrize(("generation", "expected_value"), [("5세대", 32_000), ("4세대", 60_000)])
def test_outpatient_generation(generation, expected_value):
    result = silson_outpatient_payout(
        copay=80_000, generation=generation, fixed_deductible=20_000, health_copay_rate=0.6,
    )

    assert result.value == expected_value


# 5세대인데 본인부담률이 없으면 4세대 산식으로 대신하지 않고 계산을 멈추는지 확인
def test_outpatient_needs_copay_rate():
    assert silson_outpatient_payout(copay=80_000, generation="5세대", fixed_deductible=20_000).value is None


# calc_specs.yaml 의 파라미터가 모두 함수 인자이고, 필수 파라미터마다 설명이 있는지 확인
def test_specs_match_functions():
    for calculator_spec in load_calculation_specs().calculators.values():
        calculator = getattr(financial_calculators, calculator_spec.function.split(".")[-1])
        described_parameters = calculator_spec.from_question.keys() | calculator_spec.from_document.keys()

        assert described_parameters <= inspect.signature(calculator).parameters.keys()
        assert set(calculator_spec.required) <= described_parameters
        assert set(calculator_spec.document_fallback) <= calculator_spec.from_question.keys()
