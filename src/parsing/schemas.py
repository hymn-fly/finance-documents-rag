"""Data contracts for PDF parsing, text judgement, and chunking."""

from dataclasses import dataclass
from typing import Literal, TypedDict

from pydantic import BaseModel


class TextQualityMetrics(BaseModel):
    """Character and token quality metrics for extracted text."""

    total_chars: int
    whitespace_ratio: float
    hangul_ratio: float
    broken_char_ratio: float
    single_char_token_ratio: float
    long_hangul_run_ratio: float


type DocVerdict = Literal["pass", "reparse", "ocr", "fail"]


class PageImageInfo(BaseModel):
    page: int
    image_count: int
    has_image: bool


# Shared reports use the verdict and metrics above. Import the shared reading order after they are defined.
from schemas import PageReadingOrder  # noqa: E402


class PdfLayoutBox(BaseModel, frozen=True):
    x0: float
    top: float
    x1: float
    bottom: float


class LayoutGap(BaseModel):
    start: float
    end: float


@dataclass(frozen=True)
class PdfTableLine:
    text: str
    x0: float
    top: float


@dataclass(frozen=True)
class PdfTableCell:
    box: PdfLayoutBox
    text: str


class PdfTableRegion(BaseModel):
    box: PdfLayoutBox
    sentences: list[str]


class OrderedBlockBoxes(BaseModel):
    boxes: list[PdfLayoutBox]
    reading_order: PageReadingOrder


class PdfPageText(BaseModel):
    page: int
    text: str
    reading_order: PageReadingOrder


class PdfLayoutChar(TypedDict):
    x0: float
    top: float
    x1: float
    bottom: float
    text: str


@dataclass
class PdfReadingItems:
    block_chars: list[list[PdfLayoutChar]]
    table_chars: list[list[PdfLayoutChar]]
    table_indices_by_block: list[list[int]]


@dataclass(frozen=True)
class NumericAlignment:
    content_index: int
    lines: list[PdfTableLine]
    starts: list[int]


@dataclass(frozen=True)
class RevisionBlock:
    text: str
    top: float
    article: str = ""
    paragraph: str = ""
    heading: bool = False


@dataclass
class RevisionRow:
    current: RevisionBlock | None = None
    proposal: RevisionBlock | None = None
    note: RevisionBlock | None = None

    @property
    def top(self) -> float:
        return min(block.top for block in (self.current, self.proposal, self.note) if block is not None)


class PageCharOffset(BaseModel):
    """Half-open character range of a page within one article segment."""

    page: int
    start: int
    end: int


class ArticleSegment(BaseModel):
    """Contiguous document text with its article and source page ranges."""

    text: str
    article: str
    article_title: str
    page_start: int
    page_end: int
    page_char_offsets: list[PageCharOffset]


class CachedOcrPage(BaseModel):
    text: str



@dataclass(frozen=True)
class HorizontalSegment:
    y: float
    x0: float
    x1: float
