"""Deterministic financial calculators.

The LLM never writes a formula. It only reads parameters (rates, bands, minimum rates,
truncation rules, caps) from the document; the pure functions here do the arithmetic. One
"중도해지이율" has three formulas depending on the product, so a model that makes up the
formula produces plausible wrong numbers.

Arguments come from a model, so validate_call rejects values outside the declared types
(month_rule="경과월수 ÷ 계약월수", health_copay_rate=60) instead of calculating with them.
"""

import math
from datetime import date
from typing import Annotated, Literal

from pydantic import Field, validate_call

from calculation.law_constants import (
    DELINQUENCY_ADD_ON_RATE_PCT,
    INTEREST_INCOME_TAX_RATE,
    INTEREST_INCOME_TAX_TOTAL_RATE,
    LEGAL_MAX_INTEREST_RATE_PCT,
    LOCAL_INCOME_TAX_SHARE_OF_INCOME_TAX,
)
from calculation.schemas import CalculationResult

type Rounding = Literal["truncate_won", "round_won", "none"]
# A share written as 0~1; 80 for "80%" is a unit mistake and must not be calculated with.
type Fraction = Annotated[float, Field(ge=0, le=1)]
type Percentage = Annotated[float, Field(ge=0, le=100)]

# Absorbs binary floating point error (466666.99999999 for an exact 466667) before flooring.
FLOOR_TOLERANCE = 1e-9


def truncate_to_won(amount: float) -> int:
    return math.floor(amount + FLOOR_TOLERANCE)


def apply_won_rounding(amount: float, rounding: Rounding) -> float:
    if rounding == "truncate_won":
        return truncate_to_won(amount)
    if rounding == "round_won":
        return round(amount)

    return amount


def convert_months_to_days(months: float) -> int:
    return round(months * 365 / 12)


def truncate_rate(rate: float, decimal_places: int) -> float:
    scale = 10 ** decimal_places

    return math.floor(rate * scale + FLOOR_TOLERANCE) / scale


# Deposits and savings


@validate_call
def savings_early_termination_rate(
    *,
    band_kind: Literal["ratio", "deduction", "fixed"],
    band_value_pct: Percentage,
    base_rate_pct: float | None = None,
    months_elapsed: float | None = None,
    months_contract: int | None = None,
    days_elapsed: int | None = None,
    days_contract: int | None = None,
    min_rate_pct: float = 0.0,
    rate_precision: int = 3,
    month_rule: Literal["floor", "ceil"] = "floor",
) -> CalculationResult:
    """중도해지이율. 산식 형태 세 가지를 한 함수로 받는다.

      A 차감률형     : 기본이율 × (1 − 차감률) × 경과월수/계약월수   (신한 오락실적금)
      B 구간 적용률형: 기준이율 × 적용률 × 경과월수/계약월수         (농협·KB Star)
      C 일할 적용률형: 기본금리 × 적용률 × 경과일수/계약일수         (카카오뱅크)

    구간표 첫 행은 산식이 아니라 고정값인 경우가 많다(농협 '3개월 미만 0.1%').
    그때는 band_kind="fixed" 로 받고 산식을 적용하지 않는다.
    """
    # A fixed band needs no formula.
    if band_kind == "fixed":
        return CalculationResult(
            value=band_value_pct, unit="%", steps=[f"구간 고정값 {band_value_pct:g}%"], rules={"band": "fixed"},
        )

    # 50% written as 0.5 passes the range check but gives a hundredth of the rate; no product has a band this low.
    if 0 < band_value_pct <= 1:
        return CalculationResult(
            unit="%",
            abstain_reason=f"적용률(또는 차감률)이 {band_value_pct:g}%로 읽혀 단위가 맞지 않아 계산하지 않았습니다.",
        )
    if base_rate_pct is None:
        return CalculationResult(unit="%", abstain_reason="기본이율을 찾지 못했습니다.")

    # Share of the base rate that survives early termination.
    if band_kind == "deduction":
        rate_factor, rate_factor_label = 1 - band_value_pct / 100, f"(1 − 차감률 {band_value_pct:g}%)"
    else:
        rate_factor, rate_factor_label = band_value_pct / 100, f"적용률 {band_value_pct:g}%"

    # Share of the contract period that has passed; it cannot exceed the contract.
    if days_elapsed is not None and days_contract:
        period_share, period_label = days_elapsed / days_contract, f"{days_elapsed}일/{days_contract}일"
    elif months_elapsed is not None and months_contract:
        whole_months = math.floor(months_elapsed) if month_rule == "floor" else math.ceil(months_elapsed)
        whole_months = min(whole_months, months_contract)
        period_share, period_label = whole_months / months_contract, f"{whole_months}개월/{months_contract}개월"
    else:
        return CalculationResult(unit="%", abstain_reason="경과기간·계약기간을 찾지 못했습니다.")

    # Multiply, then truncate the rate.
    raw_rate = base_rate_pct * rate_factor * period_share
    rate = truncate_rate(raw_rate, rate_precision)
    steps = [
        f"{base_rate_pct}% × {rate_factor_label} × {period_label} = {raw_rate:.6f}%",
        f"소수 {rate_precision}자리 절사 → {rate}%",
    ]

    # The guaranteed minimum wins over a lower formula result.
    warnings: list[str] = []
    if rate < min_rate_pct:
        steps.append(f"최저보장 {min_rate_pct}% 미만이라 최저보장 적용")
        warnings.append(f"산출값 {rate}% < 최저보장 {min_rate_pct}%")
        rate = min_rate_pct

    return CalculationResult(
        value=rate, unit="%", steps=steps, warnings=warnings,
        rules={"rate_precision": rate_precision, "month_rule": month_rule, "min_rate_pct": min_rate_pct},
    )


@validate_call
def savings_maturity_interest(
    *,
    amount: int,
    rate_pct: float,
    deposit_dates: list[date],
    maturity: date,
    day_count: int = 365,
    per_deposit_truncate: bool = False,
    tax: Literal["none", "lump", "per_component"] = "none",
) -> CalculationResult:
    """적금 만기이자. 입금 건별로 일할 계산해 더한다.

    농협 산식: 입금금액 × 약정이자율 × 일수(입금일~만기일 전일) / 365, 합계 원미만 절사.
    '합계 후 절사'와 '건별 절사 후 합계'는 값이 다르다(97,890 vs 97,884). 갈리면 둘 다 알린다.
    """
    # Interest per deposit, by both truncation orders.
    days_by_deposit = [(maturity - deposit_date).days for deposit_date in deposit_dates]
    interest_by_deposit = [amount * rate_pct / 100 * days / day_count for days in days_by_deposit]
    truncated_after_sum = truncate_to_won(sum(interest_by_deposit))
    truncated_per_deposit = sum(truncate_to_won(interest) for interest in interest_by_deposit)

    # Pick the order the document states.
    gross_interest = truncated_per_deposit if per_deposit_truncate else truncated_after_sum
    truncation_label = "건별 절사 후 합계" if per_deposit_truncate else "합계 후 원미만 절사"
    steps = [
        f"입금 {len(deposit_dates)}건, 일수 합계 {sum(days_by_deposit)}일",
        f"{truncation_label} → {gross_interest:,}원",
    ]
    warnings: list[str] = []
    if truncated_after_sum != truncated_per_deposit:
        warnings.append(
            f"절사 규칙에 따라 총액 절사 {truncated_after_sum:,}원 / 건별 절사 {truncated_per_deposit:,}원으로 갈립니다."
        )

    # Withhold tax as one rate, or as income tax and local tax truncated separately.
    net_interest = gross_interest
    if tax == "lump":
        net_interest = gross_interest - truncate_to_won(gross_interest * INTEREST_INCOME_TAX_TOTAL_RATE)
        steps.append(f"이자소득세 {INTEREST_INCOME_TAX_TOTAL_RATE:.1%} 일괄 절사 → {net_interest:,}원")
    elif tax == "per_component":
        income_tax = truncate_to_won(gross_interest * INTEREST_INCOME_TAX_RATE)
        local_tax = truncate_to_won(income_tax * LOCAL_INCOME_TAX_SHARE_OF_INCOME_TAX)
        net_interest = gross_interest - income_tax - local_tax
        steps.append(f"소득세 {income_tax:,}원 + 지방소득세 {local_tax:,}원 차감 → {net_interest:,}원")

    return CalculationResult(
        value=net_interest, unit="원", steps=steps, warnings=warnings, uses_law_constants=tax != "none",
        rules={"day_count": day_count, "per_deposit_truncate": per_deposit_truncate, "tax": tax},
    )


@validate_call
def deposit_interest(
    *,
    principal: int,
    rate_pct: float,
    months: int,
    mode: Literal["simple", "monthly_compound"] = "simple",
    tax: Literal["none", "lump"] = "none",
) -> CalculationResult:
    """예금 이자(우리금융저축은행 산식).

    단리   원금 × 약정이율 × 개월수/12
    월복리 원금 × {(1 + 약정이율/12)^개월수 − 1}
    """
    # Gross interest by the document's formula.
    annual_rate = rate_pct / 100
    if mode == "simple":
        raw_interest = principal * annual_rate * months / 12
        steps = [f"{principal:,} × {rate_pct}% × {months}/12 = {raw_interest:,.2f}"]
    else:
        raw_interest = principal * ((1 + annual_rate / 12) ** months - 1)
        steps = [f"{principal:,} × {{(1 + {rate_pct}%/12)^{months} − 1}} = {raw_interest:,.4f}"]
    gross_interest = truncate_to_won(raw_interest)
    steps.append(f"원미만 절사 → {gross_interest:,}원")

    # Withhold tax when asked for the after-tax amount.
    net_interest = gross_interest
    if tax == "lump":
        net_interest = gross_interest - truncate_to_won(gross_interest * INTEREST_INCOME_TAX_TOTAL_RATE)
        steps.append(f"이자소득세 {INTEREST_INCOME_TAX_TOTAL_RATE:.1%} → {net_interest:,}원")

    return CalculationResult(
        value=net_interest, unit="원", steps=steps, rules={"mode": mode, "tax": tax}, uses_law_constants=tax != "none",
    )


# Loans


@validate_call
def prepayment_fee(
    *,
    amount: int | None = None,
    fee_rate_pct: float | None = None,
    days_remaining: int | None = None,
    days_total: int | None = None,
    months_total: float | None = None,
    months_elapsed: float | None = None,
    remaining_ratio: Fraction | None = None,
    leap_year: bool = False,
    waiver_months: float | None = None,
    months_to_maturity: float | None = None,
    exempt_amount: int = 0,
    rounding: Rounding = "truncate_won",
) -> CalculationResult:
    """중도상환수수료(중도상환해약금) = 중도상환금액 × 요율 × (대출잔여일수 ÷ 대출기간).

    면제 판정을 가장 먼저 한다. '만기까지 3개월 미만이면 면제'인데 산식부터 돌리면 0원이어야 할
    답에 숫자가 나온다. 면제면 금액과 요율을 몰라도 답이 나온다. 면제 기준은 은행마다 다르다
    (하나 3개월, iM 1개월, 삼성화재 3개월).

    기간은 '3년 만기, 2년 후'처럼 개월로 받으면 여기서 일수로 바꾼다(3년 → 1,095일).
    """
    # Work out the remaining period, so the model only reads what the question states.
    if months_to_maturity is None and months_total is not None and months_elapsed is not None:
        months_to_maturity = months_total - months_elapsed
    if days_total is None and months_total is not None:
        days_total = convert_months_to_days(months_total)
    if days_remaining is None and months_to_maturity is not None:
        days_remaining = convert_months_to_days(months_to_maturity)

    # "부과기간 3년" misread as a waiver would waive every repayment of a 3-year loan.
    if waiver_months is not None and days_total and convert_months_to_days(waiver_months) >= days_total:
        waiver_months = None

    # Waiver first: it needs neither the amount nor the rate.
    if waiver_months is not None and months_to_maturity is not None and months_to_maturity < waiver_months:
        return CalculationResult(
            value=0, unit="원", rules={"waived": True},
            steps=[f"만기까지 {months_to_maturity:g}개월 < 면제 기준 {waiver_months:g}개월 → 면제"],
        )

    # Not waived, so the formula needs both.
    if fee_rate_pct is None:
        return CalculationResult(
            unit="원",
            abstain_reason="중도상환수수료율이 문서에 비어 있습니다('( )%'). 개별 계약서 또는 은행 확인이 필요합니다.",
        )
    if amount is None:
        return CalculationResult(unit="원", abstain_reason="중도상환금액을 찾지 못했습니다.")

    # Remaining share of the loan period; a leap year adds one day to both sides.
    if remaining_ratio is not None:
        remaining_ratio_label = f"{remaining_ratio:.4f}"
    elif days_remaining is not None and days_total:
        if leap_year:
            days_remaining, days_total = days_remaining + 1, days_total + 1
        remaining_ratio = days_remaining / days_total
        remaining_ratio_label = f"{days_remaining}/{days_total}"
    else:
        return CalculationResult(unit="원", abstain_reason="잔여일수 또는 대출기간을 찾지 못했습니다.")

    # Apply the rate to the amount above the exemption.
    chargeable_amount = max(amount - exempt_amount, 0)
    raw_fee = chargeable_amount * fee_rate_pct / 100 * remaining_ratio
    fee = int(apply_won_rounding(raw_fee, rounding))

    steps = [f"면제금액 {exempt_amount:,}원 제외 → 부과대상 {chargeable_amount:,}원"] if exempt_amount else []
    steps.append(f"{chargeable_amount:,} × {fee_rate_pct}% × {remaining_ratio_label} = {raw_fee:,.2f}")
    steps.append(f"{rounding} → {fee:,}원")

    return CalculationResult(
        value=fee, unit="원", steps=steps,
        rules={"leap_year": leap_year, "rounding": rounding, "exempt_amount": exempt_amount},
    )


@validate_call
def delinquency_interest(
    *,
    principal: int,
    contract_rate_pct: float,
    penalty_add_pct: float,
    overdue_interest_amount: int = 0,
    months_overdue: int = 1,
    cap_rate_pct: float | None = None,
    rounding: Rounding = "truncate_won",
) -> CalculationResult:
    """연체이자. 연체이자율 = 약정이자율 + 연체가산이자율.

    iM뱅크 설명서 예시 방식(월 단위 단순 계산)을 따른다.
      1개월차      : 지체된 약정이자 × 연체이자율 × 1/12
      2개월차부터  : 원금 × 연체이자율 × 1/12
    """
    # With neither value the total is 0원, which would read as "no interest owed".
    if not overdue_interest_amount and months_overdue <= 1:
        return CalculationResult(unit="원", abstain_reason="지체된 약정이자 금액과 연체 개월수를 찾지 못했습니다.")

    # Delinquency rate, limited by the document's cap.
    rate_pct = contract_rate_pct + penalty_add_pct
    steps = [f"연체이자율 = 약정 {contract_rate_pct}% + 가산 {penalty_add_pct}% = {rate_pct}%"]
    warnings: list[str] = []
    if cap_rate_pct is not None and rate_pct > cap_rate_pct:
        warnings.append(f"연체이자율 {rate_pct}% 가 상한 {cap_rate_pct}% 를 넘어 상한을 적용했습니다.")
        rate_pct = cap_rate_pct

    # First month: on the overdue interest only.
    total_interest = 0
    if overdue_interest_amount:
        first_month_interest = int(apply_won_rounding(overdue_interest_amount * rate_pct / 100 / 12, rounding))
        total_interest += first_month_interest
        steps.append(f"지체 약정이자 {overdue_interest_amount:,} × {rate_pct}% × 1/12 = {first_month_interest:,}원")

    # Later months: on the whole principal.
    principal_month_interest = int(apply_won_rounding(principal * rate_pct / 100 / 12, rounding))
    for _ in range(months_overdue - 1):
        total_interest += principal_month_interest
        steps.append(f"원금 {principal:,} × {rate_pct}% × 1/12 = {principal_month_interest:,}원")
    steps.append(f"합계 {total_interest:,}원")

    return CalculationResult(
        value=total_interest, unit="원", steps=steps, warnings=warnings,
        rules={"rate_pct": rate_pct, "rounding": rounding},
    )


@validate_call
def delinquency_rate(
    *, normal_rate_pct: float, add_pct: float | None = None, legal_cap_pct: float | None = None,
) -> CalculationResult:
    """연체이자율만 구한다. 법정최고금리 상한이 걸리면 그 사실을 남긴다."""
    # Fall back to the legal constants when the document gives neither value.
    add_on_pct = DELINQUENCY_ADD_ON_RATE_PCT if add_pct is None else add_pct
    cap_pct = LEGAL_MAX_INTEREST_RATE_PCT if legal_cap_pct is None else legal_cap_pct

    # Add, then cap.
    raw_rate_pct = normal_rate_pct + add_on_pct
    steps = [f"{normal_rate_pct}% + {add_on_pct}%p = {raw_rate_pct}%"]
    warnings: list[str] = []
    cap_applies = raw_rate_pct > cap_pct
    if cap_applies:
        steps.append(f"법정최고금리 {cap_pct}% 상한 적용")
        warnings.append(f"산출값 {raw_rate_pct}% 가 법정최고 {cap_pct}% 를 넘어 {cap_pct}% 로 제한했습니다.")

    return CalculationResult(
        value=min(raw_rate_pct, cap_pct), unit="%", steps=steps, warnings=warnings, rules={"legal_cap_pct": cap_pct},
        uses_law_constants=cap_applies or add_pct is None,
    )


# Cards and insurance


@validate_call
def card_overseas_charge(
    *, usd: float, tt_rate: float, brand_fee_pct: float, service_fee_pct: float, rounding: Rounding = "truncate_won",
) -> CalculationResult:
    """해외이용 원화청구금액 = ①미화×전신환매도율 + ②브랜드수수료분 + ③해외서비스수수료분."""
    purchase_won = usd * tt_rate
    brand_fee_won = usd * brand_fee_pct / 100 * tt_rate
    service_fee_won = usd * service_fee_pct / 100 * tt_rate
    total_won = int(apply_won_rounding(purchase_won + brand_fee_won + service_fee_won, rounding))

    return CalculationResult(
        value=total_won, unit="원", rules={"rounding": rounding},
        steps=[
            f"① {usd:,.2f} × {tt_rate:,.2f} = {purchase_won:,.0f}",
            f"② 브랜드 {brand_fee_pct}% → {brand_fee_won:,.0f}",
            f"③ 해외서비스 {service_fee_pct}% → {service_fee_won:,.0f}",
            f"합계 {total_won:,}원",
        ],
    )


@validate_call
def silson_outpatient_payout(
    *,
    copay: int,
    generation: Literal["4세대", "5세대"],
    fixed_deductible: int,
    coinsurance_pct: float = 20.0,
    health_copay_rate: Fraction | None = None,
) -> CalculationResult:
    """실손 급여 통원 보험금 = 본인부담금 − 공제금액. 공제금액은 후보 중 가장 큰 금액이다.

      4세대: max(정액, 보장대상의료비 × 20%)
      5세대: max(정액, 보장대상의료비 × 20%, 보장대상의료비 × 건강보험 본인부담률)

    세대가 답을 바꾸므로 본인부담률 유무로 추정하지 않고 generation 으로 받으며, 경고를 남긴다.
    """
    # A missing rate must not turn a 5세대 policy into a 4세대 calculation.
    if generation == "5세대" and health_copay_rate is None:
        return CalculationResult(unit="원", abstain_reason="5세대 공제에 필요한 건강보험 본인부담률을 찾지 못했습니다.")

    # Deductible candidates depend on the policy generation.
    deductible_by_label = {
        f"정액 {fixed_deductible:,}": float(fixed_deductible),
        f"의료비의 {coinsurance_pct}%": copay * coinsurance_pct / 100,
    }
    if generation == "5세대":
        deductible_by_label[f"본인부담률 {health_copay_rate:.0%}"] = copay * health_copay_rate

    # Subtract the largest candidate.
    largest_label = max(deductible_by_label, key=deductible_by_label.__getitem__)
    deductible = deductible_by_label[largest_label]
    payout = max(truncate_to_won(copay - deductible), 0)

    return CalculationResult(
        value=payout, unit="원", rules={"generation": generation},
        steps=[
            "공제 후보: " + ", ".join(f"{label}={candidate:,.0f}" for label, candidate in deductible_by_label.items()),
            f"중 큰 금액 = {largest_label} → {deductible:,.0f}원 공제",
            f"{copay:,} − {deductible:,.0f} = {payout:,}원",
        ],
        warnings=[f"{generation} 기준입니다. 세대가 다르면 공제 항목이 달라 답이 바뀝니다."],
    )


@validate_call
def silson_noncovered_payout(
    *,
    amount: int,
    kind: Literal["outpatient", "inpatient"],
    fixed_deductible: int | None = None,
    coinsurance_pct: float | None = None,
    payout_pct: float | None = None,
) -> CalculationResult:
    """실손 비급여. 통원은 공제 후 지급, 입원은 비율 지급."""
    if kind == "outpatient":
        # Without any deductible the result would be the full amount, so do not calculate.
        if fixed_deductible is None and coinsurance_pct is None:
            return CalculationResult(unit="원", abstain_reason="비급여 통원 공제금액을 문서에서 찾지 못했습니다.")
        fixed_part, proportional_part = fixed_deductible or 0, amount * (coinsurance_pct or 0) / 100
        deductible = max(fixed_part, proportional_part)
        payout = max(truncate_to_won(amount - deductible), 0)
        steps = [
            f"공제 = max({fixed_part:,}, {amount:,}×{coinsurance_pct or 0}%) = {deductible:,.0f}",
            f"{amount:,} − {deductible:,.0f} = {payout:,}원",
        ]
    else:
        # Without the payout share the result would be 0원, so do not calculate.
        if payout_pct is None:
            return CalculationResult(unit="원", abstain_reason="비급여 입원 보상비율을 문서에서 찾지 못했습니다.")
        payout = truncate_to_won(amount * payout_pct / 100)
        steps = [f"{amount:,} × {payout_pct}% = {payout:,}원"]

    return CalculationResult(
        value=payout, unit="원", steps=steps, rules={"kind": kind},
        warnings=["회당·연간 한도(통원 100회 등)는 별도로 확인해야 합니다."],
    )


@validate_call
def cancer_benefit(
    *,
    sum_insured: int,
    months_since_start: float,
    days_since_start: int | None = None,
    waiting_days: int = 90,
    reduction_pct: float = 50.0,
    reduction_within_months: int = 12,
) -> CalculationResult:
    """암 진단급여금. 보장개시 판정 → 감액 판정 순서로 본다."""
    # Before coverage starts nothing is paid, whatever the reduction rule says.
    if days_since_start is not None and days_since_start <= waiting_days:
        return CalculationResult(
            value=0, unit="원", rules={"before_waiting": True},
            steps=[f"진단 시점 {days_since_start}일 ≤ 보장개시 {waiting_days}일 → 보장개시 전"],
            warnings=[
                "보장개시일 전 진단은 암진단급여금 지급 대상이 아닙니다. "
                "계약 소멸·보험료 반환 여부는 별도 조항 확인이 필요합니다."
            ],
        )

    # Early diagnosis pays a reduced benefit.
    if months_since_start < reduction_within_months:
        reduced_benefit = truncate_to_won(sum_insured * reduction_pct / 100)
        return CalculationResult(
            value=reduced_benefit, unit="원", rules={"reduced": True},
            steps=[
                f"가입 후 {months_since_start:g}개월 < {reduction_within_months}개월 → {reduction_pct}% 감액",
                f"{sum_insured:,} × {reduction_pct}% = {reduced_benefit:,}원",
            ],
        )

    return CalculationResult(
        value=sum_insured, unit="원", steps=[f"감액 기간 경과 → 전액 {sum_insured:,}원"], rules={"reduced": False},
    )
