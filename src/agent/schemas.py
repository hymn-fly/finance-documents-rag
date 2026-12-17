"""Contracts shared by the customer answer agent's nodes."""

from typing import Any

from pydantic import BaseModel, Field

from retrieval.schemas import QueryFilters


class ExtractedCalculationParameters(BaseModel):
    """검색된 조항에서 뽑아낸 계산 재료."""

    tool: str = Field(description="calc_specs.yaml 의 Tool 이름. 해당 없으면 빈 문자열")
    params: dict[str, Any] = Field(default_factory=dict, description="함수 인자. 문서에 없는 값은 넣지 않는다")
    basis_article: str = Field("", description="근거 조항 번호")
    basis_quote: str = Field("", description="근거가 된 원문 한 문장(요약 금지)")
    missing: list[str] = Field(default_factory=list, description="문서나 질문에서 찾지 못한 필수 항목")


class FilterValueVocabulary(BaseModel):
    """Values each filter field takes in the indexed payloads; the self-query model must pick from these."""

    doc_type: list[str] = Field(default_factory=list)
    issuer: list[str] = Field(default_factory=list)
    product: list[str] = Field(default_factory=list)
    generation: list[str] = Field(default_factory=list)


class SelfQueryOutput(BaseModel):
    """Structured output of the self-query model."""

    filters: QueryFilters = Field(default_factory=QueryFilters, description="질문에 명시된 검색 조건")
