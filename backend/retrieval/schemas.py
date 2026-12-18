"""Schemas shared by the retrieval functions and their callers."""

from typing import Literal

from pydantic import BaseModel, Field

from index.schemas import RetrievedChunk

# "local" runs bge-reranker-v2-m3 in this process; "cloudflare" calls bge-reranker-base on Workers AI.
RerankProvider = Literal["local", "cloudflare"]


class QueryFilters(BaseModel):
    """Search conditions read from a question. None means the question does not constrain that field."""

    doc_type: str | None = Field(None, description="문서 종류. 허용값 중 하나")
    issuer: str | None = Field(None, description="발행사. 허용값 중 하나")
    product: str | None = Field(None, description="상품. 허용값 중 하나")
    generation: str | None = Field(None, description="실손보험 세대. 허용값 중 하나")
    effective_on: str | None = Field(None, description='"latest" 또는 기준일 YYYY-MM-DD')


class RelaxedSearchResult(BaseModel):
    """Chunks found after dropping filters one by one, and the filters that finally matched."""

    retrieved_chunks: list[RetrievedChunk]
    applied_filters: QueryFilters
