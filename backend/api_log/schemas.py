"""One line of the request log. Every line carries the request_id, so one request's lines can be grepped together."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

from agent.schemas import EvidenceVerdict
from retrieval.schemas import QueryFilters


def get_local_time() -> datetime:
    return datetime.now().astimezone()


class ApiLogEvent(BaseModel):
    ts: datetime = Field(default_factory=get_local_time)
    request_id: str


class RequestLogEvent(ApiLogEvent):
    """The question as the graph sees it: masked. The raw question is never written."""

    event: Literal["request"] = "request"
    endpoint: str
    question: str
    detected_personal_information: list[str]
    as_of: str | None


class LoggedChunk(BaseModel):
    chunk_id: str
    score: float


class LoggedCalculation(BaseModel):
    case_label: str
    tool: str
    tool_label: str
    params: dict[str, Any]
    missing: list[str]
    value: int | float | None
    unit: str
    abstain_reason: str | None


class StepLogEvent(ApiLogEvent):
    """One finished graph node; only the fields that node produced are filled."""

    event: Literal["step"] = "step"
    step: str
    duration_ms: float
    search_query: str | None = None
    query_filters: QueryFilters | None = None
    chunks: list[LoggedChunk] | None = None
    grade: EvidenceVerdict | None = None
    retry_count: int | None = None
    calculations: list[LoggedCalculation] | None = None
    notices: list[str] = []


class AnswerLogEvent(ApiLogEvent):
    event: Literal["answer"] = "answer"
    elapsed_ms: float
    abstained: bool
    grade: EvidenceVerdict
    cited_chunk_ids_by_position: dict[int, str]
    escalated: bool
    answer: str


class ErrorLogEvent(ApiLogEvent):
    event: Literal["error"] = "error"
    elapsed_ms: float
    error_type: str
    message: str
