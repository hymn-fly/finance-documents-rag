from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Literal

from pydantic import BaseModel


class DocumentRecord(BaseModel):
    """Document source and metadata from documents.csv."""

    doc_id: str
    format: str
    path: Path
    doc_type: str = ""
    issuer: str = ""
    product: str = ""
    generation: str = ""
    effective_from: str = ""
    effective_to: str = ""
    review_expiry: str = ""
    category: str = ""
    synthetic_degraded: bool = False


type PageReadingOrder = Literal["stream", "xy_cut"]
type PageVerdict = Literal["pass", "reparse", "ocr", "llm", "fail"]
type PageExtractor = Literal[
    "pymupdf_layout_pdfplumber_text", "hwp_hwpx_parser", "html_regex", "xml_etree", "plain_text",
    "pdfplumber_layout", "pymupdf", "pypdf", "ocr_cache", "llm",
]


class ParseResult(BaseModel):
    """Outcome of running one parser on one document."""

    doc_id: str
    parser_name: str
    succeeded: bool
    page_texts: list[str] = []
    page_reading_orders: list[PageReadingOrder | None] = []
    page_extractors: list[PageExtractor] = []
    total_chars: int = 0
    elapsed_seconds: float = 0.0
    error_message: str = ""


# The parsing schemas import PageReadingOrder, which must be defined before this import.
from parsing.schemas import DocVerdict, TextQualityMetrics  # noqa: E402


class PageReport(BaseModel):
    page: int
    reading_order: PageReadingOrder | None = None
    verdict: PageVerdict
    reasons: list[str]
    metrics: TextQualityMetrics
    has_image: bool
    image_count: int = 0
    extractor: PageExtractor | None = None
    attempted_extractors: list[PageExtractor] = []


class DocReport(BaseModel):
    doc_id: str
    parser_name: str
    verdict: DocVerdict
    reasons: list[str]
    usable_page_count: int
    reparse_page_count: int
    ocr_page_count: int
    page_reports: list[PageReport]


@dataclass(frozen=True)
class DocumentRunReport:
    """Parsing, judgement and chunk count for one document in the batch."""

    parse_result: ParseResult
    judgement: DocReport
    chunk_count: int
    default_judgement: DocReport | None = None


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    text: str
    article: str = ""
    article_title: str = ""
    # Terms the chunk belongs to (실손의료보험 특별약관1), for files that hold several standard terms.
    section_title: str = ""
    seq: int = 0
    page_start: int = 0
    page_end: int = 0
    n_chars: int = 0
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)
