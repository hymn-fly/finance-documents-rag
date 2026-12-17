"""Schemas for retrieval evaluation against golden questions."""

from pydantic import BaseModel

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


class SelfQueryEvaluationResult(BaseModel):
    """Filters extracted for one golden question, scored against its expected filters and gold chunks."""

    question_id: str
    extracted_filters: QueryFilters
    # Key → whether extracted equals expected, over keys set on either side; None without expected filters.
    filter_key_matches: dict[str, bool] | None
    kept_gold_chunk_ids: list[str]
    dropped_gold_chunk_ids: list[str]
