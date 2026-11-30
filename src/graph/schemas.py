from pathlib import Path
from typing import Annotated, TypedDict

from pydantic import BaseModel

from schemas import Chunk, DocReport, DocumentRecord, PageExtractor, PageReadingOrder, PageVerdict, ParseResult


class PageExtraction(BaseModel):
    page: int
    text: str
    extractor: PageExtractor
    attempted_extractors: list[PageExtractor]
    reading_order: PageReadingOrder | None
    status: PageVerdict
    reasons: list[str]


class LlmPageExtractionRequest(BaseModel):
    doc_id: str
    pdf_path: Path
    page: int
    reasons: list[str]


def merge_page_extractions(
    existing: dict[int, PageExtraction], updates: dict[int, PageExtraction],
) -> dict[int, PageExtraction]:
    return {**existing, **updates}


class DocumentParseGraphUpdate(TypedDict, total=False):
    default_parse_result: ParseResult
    default_report: DocReport
    pages: Annotated[dict[int, PageExtraction], merge_page_extractions]
    final_parse_result: ParseResult
    chunks: list[Chunk]
    failure_reasons: list[str]


class DocumentParseGraphState(DocumentParseGraphUpdate):
    document: DocumentRecord
