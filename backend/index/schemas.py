"""Schemas shared by the chunk embedding and Qdrant indexing steps."""

from datetime import date, datetime, time, timezone

from pydantic import BaseModel, SecretStr, field_serializer, field_validator


class ChunkPointPayload(BaseModel):
    """Payload stored on one Qdrant point: the chunk fields plus its flattened document metadata."""

    chunk_id: str
    doc_id: str
    text: str
    article: str
    article_title: str
    seq: int
    page_start: int
    page_end: int
    n_chars: int
    doc_type: str
    issuer: str
    product: str
    generation: str
    category: str
    format: str
    parser_name: str
    effective_from: date | None = None
    effective_to: date | None = None
    review_expiry: date | None = None
    synthetic_degraded: bool = False
    section_title: str = ""

    @field_validator("effective_from", "effective_to", "review_expiry", mode="before")
    @classmethod
    def convert_empty_date_to_none(cls, value: object) -> object:
        return None if value == "" else value

    @field_serializer("effective_from", "effective_to", "review_expiry")
    def serialize_date_as_rfc3339(self, value: date | None) -> str | None:
        if value is None:
            return None

        return datetime.combine(value, time.min, tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


class RetrievedChunk(BaseModel):
    """One search hit: the stored chunk payload and its similarity score."""

    score: float
    payload: ChunkPointPayload


class CloudflareCredentials(BaseModel):
    account_id: str
    api_token: SecretStr


class CloudflareApiMessage(BaseModel):
    code: int
    message: str


class CloudflareEmbeddingResult(BaseModel):
    shape: list[int]
    data: list[list[float]]


class CloudflareEmbeddingResponse(BaseModel):
    """Envelope returned by the Workers AI REST endpoint for an embedding model."""

    success: bool
    result: CloudflareEmbeddingResult | None = None
    errors: list[CloudflareApiMessage] = []


class CloudflareEmbeddingRequest(BaseModel):
    text: list[str]


class CloudflareRerankContext(BaseModel):
    text: str


class CloudflareRerankRequest(BaseModel):
    query: str
    contexts: list[CloudflareRerankContext]
    top_k: int


class CloudflareRerankScore(BaseModel):
    """Score of one context; id is its index in the request."""

    id: int
    score: float


class CloudflareRerankResult(BaseModel):
    response: list[CloudflareRerankScore]


class CloudflareRerankResponse(BaseModel):
    """Envelope returned by the Workers AI REST endpoint for a reranker model."""

    success: bool
    result: CloudflareRerankResult | None = None
    errors: list[CloudflareApiMessage] = []
