"""Contracts shared by the customer answer agent's nodes."""

import operator
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field

from calculation.schemas import CalculationResult
from index.schemas import RetrievedChunk
from retrieval.schemas import QueryFilters

type EvidenceVerdict = Literal["sufficient", "insufficient", "none"]


class CalculationToolChoice(BaseModel):
    """Structured output of the first extraction step: which calculator the question needs, if any."""

    reason: str = Field(description="새 값을 계산하거나 부과·면제를 판정해야 하는지, 문서에 적힌 값을 찾으면 되는지 한 줄로")
    tool: str = Field("", description="Tool 이름. 계산이 필요 없으면 빈 문자열")
    not_calculable_topic: str = Field(
        "", description="질문이 '계산하면 안 되는 것' 목록에 있으면 그 항목 이름. 아니면 빈 문자열",
    )


class ExtractedCalculationParameters(BaseModel):
    """Arguments read for one calculator, with the clause they came from."""

    params: dict[str, Any] = {}
    basis_article: str = ""
    basis_quote: str = ""


class CalculationOutcome(BaseModel):
    """What the calc node did: the tool it called with which parameters, and the result or the reason for none."""

    tool: str = ""
    # Customer-facing calculator name from calc_specs.yaml, used as the calculation card's title.
    tool_label: str = ""
    params: dict[str, Any] = {}
    basis_article: str = ""
    basis_quote: str = ""
    missing: list[str] = []
    result: CalculationResult


class FilterValueVocabulary(BaseModel):
    """Values each filter field takes in the indexed payloads; the self-query model must pick from these."""

    doc_type: list[str] = Field(default_factory=list)
    issuer: list[str] = Field(default_factory=list)
    product: list[str] = Field(default_factory=list)
    generation: list[str] = Field(default_factory=list)


class SelfQueryOutput(BaseModel):
    """Structured output of the self-query model."""

    filters: QueryFilters = Field(default_factory=QueryFilters, description="질문에 명시된 검색 조건")


class MaskedQuestion(BaseModel):
    text: str
    detected_kinds: list[str]


class GradeVerdict(BaseModel):
    """Structured output of the evidence grader."""

    verdict: EvidenceVerdict = Field(description="검색된 근거가 질문에 답하기에 충분한가")
    reason: str = Field("", description="한 줄 이유")


def merge_notices(existing_notices: list[str], new_notices: list[str]) -> list[str]:
    """Append only unseen notices, so a retried node does not repeat itself."""
    return list(dict.fromkeys([*existing_notices, *new_notices]))


class AgentState(TypedDict, total=False):
    """State of the customer answer graph; nodes return a partial AgentState as their update."""

    # Input. The question is already masked; the raw text never enters the graph.
    question: str
    detected_personal_information: list[str]
    as_of: str | None

    # Retrieval and grading.
    search_query: str
    query_filters: QueryFilters
    retrieved_chunks: list[RetrievedChunk]
    grade: EvidenceVerdict
    retry_count: int

    # Output.
    calculation: CalculationOutcome
    answer: str
    abstained: bool
    escalation_message: str
    notices: Annotated[list[str], merge_notices]
    trace: Annotated[list[str], operator.add]


class AnswerProgress(BaseModel):
    """One finished graph step. state_update stays on the server: the request log reads it, the client never sees it."""

    step: str
    duration_ms: float
    state_update: AgentState = Field(default_factory=dict, exclude=True)


class AnswerToken(BaseModel):
    """A piece of the answer text as the answer model writes it; the final CustomerAnswer is the canonical text."""

    text: str


class CustomerAnswer(BaseModel):
    """Final graph state plus the elapsed time, as returned to callers of the agent."""

    question: str
    answer: str
    abstained: bool
    grade: EvidenceVerdict
    query_filters: QueryFilters
    cited_chunks_by_position: dict[int, RetrievedChunk]
    calculation: CalculationOutcome | None
    escalation_message: str
    notices: list[str]
    trace: list[str]
    elapsed_ms: float


type AnswerStreamEvent = AnswerProgress | AnswerToken | CustomerAnswer
