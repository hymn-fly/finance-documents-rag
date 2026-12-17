"""Contracts shared by the customer answer agent's nodes."""

from pydantic import BaseModel, Field

from retrieval.schemas import QueryFilters


class FilterValueVocabulary(BaseModel):
    """Values each filter field takes in the indexed payloads; the self-query model must pick from these."""

    doc_type: list[str] = Field(default_factory=list)
    issuer: list[str] = Field(default_factory=list)
    product: list[str] = Field(default_factory=list)
    generation: list[str] = Field(default_factory=list)


class SelfQueryOutput(BaseModel):
    """Structured output of the self-query model."""

    filters: QueryFilters = Field(default_factory=QueryFilters, description="질문에 명시된 검색 조건")
