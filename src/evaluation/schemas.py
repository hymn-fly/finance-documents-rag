"""Schemas for retrieval evaluation against golden questions."""

from typing import Any

from pydantic import BaseModel

from agent.schemas import EvidenceVerdict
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
    # None when extraction was off or no calculator was chosen.
    calculation_tool: str | None
    filled_parameters: dict[str, Any] | None
    missing_parameters: list[str]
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
