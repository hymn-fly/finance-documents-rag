"""Schemas for retrieval evaluation against golden questions."""

from typing import Any

from pydantic import BaseModel

from agent.schemas import CalculationOutcome, EvidenceVerdict
from index.schemas import RetrievedChunk
from retrieval.schemas import QueryFilters


class GoldenQuestion(BaseModel):
    """One line of data/golden/*.jsonl."""

    id: str
    type: str = ""
    question: str
    answer: str = ""
    gold_chunk_ids: list[str]
    expected_filters: QueryFilters | None = None


class QuestionRetrievalResult(BaseModel):
    question_id: str
    first_rank: int | None
    reciprocal_rank: float
    recall_at_5: float
    ranks_by_gold_chunk_id: dict[str, int | None]
    retrieved_chunks: list[RetrievedChunk]
    elapsed_ms: float


class EvaluatedCalculation(BaseModel):
    """One case the calculation step tried: its calculator and what the model filled in."""

    case_label: str
    tool: str
    filled_parameters: dict[str, Any]
    missing_parameters: list[str]


class RetrievalEvaluationRecord(BaseModel):
    """One evaluated question in one run, as saved to JSON."""

    run: str
    question_id: str
    question: str
    expected_answer: str
    # Both None when answer generation was off; only the answer is None when the answer model failed.
    generated_answer: str | None
    answer_notices: list[str]
    evidence_grade: EvidenceVerdict | None
    gold_chunk_ids: list[str]
    retrieved_chunk_ids: list[str]
    # None when self-query was off, {} when it was on but extracted nothing.
    extracted_filters: dict[str, str] | None
    # None when extraction was off, [] when it was on but chose no calculator.
    calculations: list[EvaluatedCalculation] | None
    calculation_notices: list[str]
    first_rank: int | None
    reciprocal_rank: float
    recall_at_5: float


class SelfQueryEvaluationResult(BaseModel):
    """Filters extracted for one golden question, scored against its expected filters and gold chunks."""

    question_id: str
    extracted_filters: QueryFilters
    # Key → whether extracted equals expected, over keys set on either side; None without expected filters.
    filter_key_matches: dict[str, bool] | None
    kept_gold_chunk_ids: list[str]
    dropped_gold_chunk_ids: list[str]


class CalculationExpectedValue(BaseModel):
    # A string for answers that are not one number (a range, a waiver); None when the question must be declined.
    value: int | float | str | None
    unit: str


class CalculationAlternative(BaseModel):
    label: str
    value: int | float | str | None


class CalculationGoldenQuestion(BaseModel):
    """One line of data/golden/calc_golden.jsonl; the fields that only document the golden answer are ignored."""

    id: str
    answerable: bool
    question: str
    expected: CalculationExpectedValue
    alternatives: list[CalculationAlternative] = []


class CalculationTarget(BaseModel):
    """One value a question asks for."""

    label: str
    value: int | float | str | None
    unit: str


class CalculationTargetScore(BaseModel):
    """Whether a calculator returned the target and whether the answer states it; None when a person must judge."""

    target: CalculationTarget
    in_calculations: bool | None
    in_answer: bool | None


class CalculationEvaluationRecord(BaseModel):
    """One golden question answered once by the agent, as saved to JSONL."""

    run: int
    question_id: str
    question: str
    answer: str
    abstained: bool
    grade: EvidenceVerdict
    trace: list[str]
    notices: list[str]
    query_filters: QueryFilters
    retrieved_chunk_ids: list[str]
    calculations: list[CalculationOutcome]
    target_scores: list[CalculationTargetScore]
    elapsed_ms: float
