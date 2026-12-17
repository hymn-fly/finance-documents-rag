"""Turn QueryFilters into a Qdrant filter, and check chunk payloads against the same conditions in Python."""

import calendar
import re
from datetime import date, datetime, time, timezone

from qdrant_client import models

from index.schemas import ChunkPointPayload, RetrievedChunk
from retrieval.schemas import QueryFilters

LATEST_EFFECTIVE_ON = "latest"
# Exact-match payload fields, ordered from broadest to narrowest.
KEYWORD_FILTER_FIELDS = ("doc_type", "issuer", "product", "generation")
# "2021", "2021-03", "2021.3.1", "2020년 10월 22일": year, then optional month and day.
FILTER_DATE_PATTERN = re.compile(
    r"(\d{4})\s*(?:[-./]|년)?\s*(?:(\d{1,2})\s*(?:[-./]|월)?\s*(?:(\d{1,2})\s*일?)?)?\.?"
)


def normalize_filter_date(raw_date: str) -> str | None:
    """Return "latest" or an ISO date; a missing month or day becomes the last day of that period."""
    stripped_date = raw_date.strip()
    if stripped_date.lower() == LATEST_EFFECTIVE_ON:
        return LATEST_EFFECTIVE_ON

    date_match = FILTER_DATE_PATTERN.fullmatch(stripped_date)
    if date_match is None:
        return None

    # Fill a missing month with December and a missing day with the month's last day.
    year_text, month_text, day_text = date_match.groups()
    year = int(year_text)
    month = int(month_text) if month_text else 12
    if not 1 <= month <= 12:
        return None
    day = int(day_text) if day_text else calendar.monthrange(year, month)[1]

    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def get_effective_date(query_filters: QueryFilters) -> date | None:
    """The reference date to check validity against; None for no date and for "latest"."""
    if query_filters.effective_on in (None, LATEST_EFFECTIVE_ON):
        return None

    return date.fromisoformat(query_filters.effective_on)


def build_effective_date_conditions(effective_date: date) -> list[models.Filter]:
    """effective_from is absent or <= date, and effective_to is absent or >= date; undated documents stay."""
    # Payloads store dates as UTC midnight RFC3339 and omit missing dates, so test absence with IsEmpty.
    effective_datetime = datetime.combine(effective_date, time.min, tzinfo=timezone.utc)

    return [
        models.Filter(should=[
            models.IsEmptyCondition(is_empty=models.PayloadField(key="effective_from")),
            models.FieldCondition(key="effective_from", range=models.DatetimeRange(lte=effective_datetime)),
        ]),
        models.Filter(should=[
            models.IsEmptyCondition(is_empty=models.PayloadField(key="effective_to")),
            models.FieldCondition(key="effective_to", range=models.DatetimeRange(gte=effective_datetime)),
        ]),
    ]


def build_qdrant_filter_from_query_filters(query_filters: QueryFilters) -> models.Filter | None:
    """None when nothing constrains the search, so callers fall back to an unfiltered query."""
    keyword_conditions: list[models.Condition] = [
        models.FieldCondition(key=field_name, match=models.MatchValue(value=getattr(query_filters, field_name)))
        for field_name in KEYWORD_FILTER_FIELDS
        if getattr(query_filters, field_name) is not None
    ]

    effective_date = get_effective_date(query_filters)
    date_conditions = build_effective_date_conditions(effective_date) if effective_date else []

    must_conditions = keyword_conditions + date_conditions
    return models.Filter(must=must_conditions) if must_conditions else None


def payload_is_effective_on_date(payload: ChunkPointPayload, effective_date: date) -> bool:
    starts_on_or_before = payload.effective_from is None or payload.effective_from <= effective_date
    ends_on_or_after = payload.effective_to is None or payload.effective_to >= effective_date

    return starts_on_or_before and ends_on_or_after


def is_document_review_expired(payload: ChunkPointPayload, today: date) -> bool:
    """Computed at query time from review_expiry, so the answer does not freeze at indexing day."""
    return payload.review_expiry is not None and payload.review_expiry < today


def chunk_payload_matches_query_filters(payload: ChunkPointPayload, query_filters: QueryFilters) -> bool:
    """Python twin of build_qdrant_filter_from_query_filters, for payloads already in memory."""
    for field_name in KEYWORD_FILTER_FIELDS:
        wanted_value = getattr(query_filters, field_name)
        if wanted_value is not None and getattr(payload, field_name) != wanted_value:
            return False

    effective_date = get_effective_date(query_filters)
    return effective_date is None or payload_is_effective_on_date(payload, effective_date)


def relax_query_filters_one_step(query_filters: QueryFilters) -> QueryFilters | None:
    """Drop the narrowest keyword condition (generation, then product, issuer, doc_type); the date stays.

    None once no keyword condition is left to drop.
    """
    for field_name in reversed(KEYWORD_FILTER_FIELDS):
        if getattr(query_filters, field_name) is not None:
            return query_filters.model_copy(update={field_name: None})

    return None


def get_document_version_group_key(payload: ChunkPointPayload) -> tuple[str, str, str]:
    """Versions of one document share doc_type, issuer and product and differ by effective_from."""
    return payload.doc_type, payload.issuer, payload.product


def keep_latest_document_versions(retrieved_chunks: list[RetrievedChunk]) -> list[RetrievedChunk]:
    """Within each version group keep the chunks of the latest effective_from; undated chunks stay, order kept."""
    # Latest start date per version group.
    latest_effective_from_by_group: dict[tuple[str, str, str], date] = {}
    for retrieved_chunk in retrieved_chunks:
        payload = retrieved_chunk.payload
        if payload.effective_from is not None:
            group_key = get_document_version_group_key(payload)
            latest_effective_from = latest_effective_from_by_group.get(group_key, payload.effective_from)
            latest_effective_from_by_group[group_key] = max(latest_effective_from, payload.effective_from)

    # Keep undated chunks and the latest version's chunks.
    return [
        retrieved_chunk
        for retrieved_chunk in retrieved_chunks
        if retrieved_chunk.payload.effective_from is None
        or retrieved_chunk.payload.effective_from
        == latest_effective_from_by_group[get_document_version_group_key(retrieved_chunk.payload)]
    ]
