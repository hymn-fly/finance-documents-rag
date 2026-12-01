"""Schemas for retrieval evaluation against golden questions."""

from pydantic import BaseModel

from index.schemas import RetrievedChunk


class GoldenQuestion(BaseModel):
    """One line of data/golden/student_q.jsonl."""

    id: str
    type: str = ""
    question: str
    answer: str = ""
    gold_chunk_ids: list[str]


class QuestionRetrievalResult(BaseModel):
    question_id: str
    first_rank: int | None
    reciprocal_rank: float
    recall_at_5: float
    ranks_by_gold_chunk_id: dict[str, int | None]
    retrieved_chunks: list[RetrievedChunk]
    elapsed_ms: float
