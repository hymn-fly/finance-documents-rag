from agent.schemas import CalculationOutcome
from calculation.schemas import CalculationResult
from evaluation.calculation_evaluation import extract_numbers_with_unit, score_calculation_targets
from evaluation.schemas import CalculationTarget


# 같은 정답(15,000원)이 둘이면 계산도 두 건이어야 하고, 답변 본문은 따로 채점하며, 숫자가 아닌 정답은 비워 두는지 확인
def test_score_targets():
    targets = [
        CalculationTarget(label="5세대 의원", value=15000, unit="원"),
        CalculationTarget(label="4세대 의원", value=15000, unit="원"),
        CalculationTarget(label="납입면제", value="면제되지 않음", unit="원"),
    ]
    calculations = [CalculationOutcome(result=CalculationResult(value=15000, unit="원"))]

    scores = score_calculation_targets(targets, calculations, "보험금은 1만 5천원입니다.")

    assert [score.in_calculations for score in scores] == [True, False, None]
    assert [score.in_answer for score in scores] == [True, True, None]


# 쉼표 표기와 억·만·천 표기를 같은 금액으로 읽고, % 는 원과 섞지 않는지 확인
def test_extract_numbers():
    answer = "1억 2천만원의 0.10%인 **120,000원**, 140만 원"

    assert extract_numbers_with_unit(answer, "원") == [120_000_000, 120_000, 1_400_000]
    assert extract_numbers_with_unit(answer, "%") == [0.1]
