"""Score calculation answers against data/golden/calc_golden.jsonl.

Each expected value (the main one and every alternative) is scored on its own, twice: whether a calculator
returned it, and whether the answer text states it. An answer can quote the right number from a worked example
in the document although no calculator ran, so the two are not interchangeable.

Case names are free text, so only values are compared: two cases with each other's values still score as hits.
Check the case names in the printed progress.
"""

import math
import re
from collections.abc import Sequence
from pathlib import Path

from agent.schemas import CalculationOutcome
from evaluation.retrieval_evaluation import PROJECT_ROOT
from evaluation.schemas import CalculationGoldenQuestion, CalculationTarget, CalculationTargetScore

CALCULATION_GOLDEN_PATH = PROJECT_ROOT / "data" / "golden" / "calc_golden.jsonl"

NUMBER = r"\d[\d,]*(?:\.\d+)?"
PERCENT_PATTERN = re.compile(rf"({NUMBER})\s*%")
# 1,400,000원 / 140만원 / 1억 2천만원 / 10만 5천원
WON_PATTERN = re.compile(
    rf"(?:(?P<eok>{NUMBER})\s*억\s*)?(?:(?P<cheonman>{NUMBER})\s*천만\s*)?(?:(?P<man>{NUMBER})\s*만\s*)?"
    rf"(?:(?P<cheon>{NUMBER})\s*천\s*)?(?P<won>{NUMBER})?\s*원"
)
WON_BY_UNIT = {"eok": 100_000_000, "cheonman": 10_000_000, "man": 10_000, "cheon": 1_000, "won": 1}


def load_calculation_golden_questions(input_path: Path = CALCULATION_GOLDEN_PATH) -> list[CalculationGoldenQuestion]:
    with input_path.open(encoding="utf-8") as jsonl_file:
        return [CalculationGoldenQuestion.model_validate_json(line) for line in jsonl_file if line.strip()]


def list_calculation_targets(question: CalculationGoldenQuestion) -> list[CalculationTarget]:
    """The main expected value first, then the alternatives, which share its unit."""
    unit = question.expected.unit

    return [
        CalculationTarget(label="대표값", value=question.expected.value, unit=unit),
        *(CalculationTarget(label=item.label, value=item.value, unit=unit) for item in question.alternatives),
    ]


def is_same_number(left: float, right: float) -> bool:
    return math.isclose(left, right, abs_tol=1e-6)


def parse_number(text: str) -> float:
    return float(text.replace(",", ""))


def extract_numbers_with_unit(answer: str, unit: str) -> list[float]:
    """Amounts in 원 (Korean number words included) or percentages stated in the answer."""
    if unit == "%":
        return [parse_number(match) for match in PERCENT_PATTERN.findall(answer)]

    return [
        sum(parse_number(text) * WON_BY_UNIT[name] for name, text in match.groupdict().items() if text)
        for match in WON_PATTERN.finditer(answer)
        if any(match.groupdict().values())
    ]


def score_calculation_targets(
    targets: Sequence[CalculationTarget], calculations: Sequence[CalculationOutcome], answer: str,
) -> list[CalculationTargetScore]:
    """Score every target; one that is not a number gets None and is left to a person."""
    unmatched_results = [
        calculation.result for calculation in calculations if calculation.result.value is not None
    ]

    target_scores: list[CalculationTargetScore] = []
    for target in targets:
        if not isinstance(target.value, int | float):
            target_scores.append(CalculationTargetScore(target=target, in_calculations=None, in_answer=None))
            continue

        # Two targets with the same value (C12 has 15,000원 twice) need two calculations.
        matched_result = next(
            (
                result for result in unmatched_results
                if result.unit == target.unit and is_same_number(result.value, target.value)
            ),
            None,
        )
        if matched_result is not None:
            unmatched_results.remove(matched_result)

        target_scores.append(CalculationTargetScore(
            target=target,
            in_calculations=matched_result is not None,
            in_answer=any(
                is_same_number(number, target.value) for number in extract_numbers_with_unit(answer, target.unit)
            ),
        ))

    return target_scores
