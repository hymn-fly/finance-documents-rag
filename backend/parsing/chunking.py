"""Build article-aware chunks from the text of an accepted parse result."""

import json
import re
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Iterator, Mapping, Set
from dataclasses import dataclass
from pathlib import Path
from typing import TypedDict

from parsing.schemas import ArticleSegment, PageCharOffset
from parsing.text_quality import DOT_LEADER_PATTERN
from schemas import Chunk, DocumentRecord, ParseResult

MAX_CHUNK_CHARS = 1200
CHUNK_OVERLAP_CHARS = 200
CHUNKS_JSONL_PATH = Path(__file__).resolve().parent.parent.parent / "data" / "chunks" / "chunks.jsonl"
PAGE_EDGE_LINE_COUNT = 3
MAX_REPETITION_KEY_LENGTH = 40
MIN_REPEATED_PAGES = 3
MIN_REPEATED_PAGE_PERCENT = 30
MIN_NUMBERED_PAGES = 2
FLATTENED_TABLE_HEADER_LABELS = frozenset({"현행", "개정(안)", "비고", "현행개정(안)비고", "보장종목"})

HORIZONTAL_SPACE = r"[^\S\r\n]*"
ARTICLE_NUMBER_PATTERN = re.compile(
    rf"제{HORIZONTAL_SPACE}\d+{HORIZONTAL_SPACE}조(?:{HORIZONTAL_SPACE}의{HORIZONTAL_SPACE}\d+)?"
)
ARTICLE_LINE_START_PATTERN = re.compile(
    rf"(?:\A|(?<=\n)|(?<=\r)){HORIZONTAL_SPACE}({ARTICLE_NUMBER_PATTERN.pattern}){HORIZONTAL_SPACE}"
)
ARTICLE_CITATION_PATTERN = re.compile(r'및|에\s*따라|중\s*["“”]|제\s*\d+\s*항|의\s*규정')
TITLE_BRACKETS = {"(": ("(", ")"), "[": ("[［", "]］"), "［": ("[［", "]］"), "【": ("【", "】")}
ANY_TITLE_BRACKET_PATTERN = re.compile(r"[()（）\[\]［］【】]")
TOC_PAGE_NUMBER_PATTERN = re.compile(r"(?<=[\s)\]］】])\d+$")
STANDALONE_PAGE_NUMBER_PATTERN = re.compile(
    r"(?:\d+(?:\s*/\s*\d+)?|\(\s*\d+\s*\)|p\.\s*\d+|[-–—]\s*\d+\s*[-–—])",
    re.IGNORECASE,
)
DASHED_PAGE_NUMBER = r"[-–—]\s*\d+\s*[-–—]"
EMBEDDED_PAGE_NUMBER_PATTERN = re.compile(rf"^{DASHED_PAGE_NUMBER}(?=\s)|(?<=\s){DASHED_PAGE_NUMBER}$")
PAGE_NUMBER_DIGITS_PATTERN = re.compile(r"\d+")
LINE_BREAK = r"(?:\r\n?|\n)"
LINE_BREAK_PATTERN = re.compile(LINE_BREAK)
CHUNK_BREAK_PATTERNS = (
    re.compile(rf"{LINE_BREAK}(?:[^\S\r\n]*{LINE_BREAK})+"),
    LINE_BREAK_PATTERN,
    re.compile(r"""[.!?。！？]+["'”’」』]?(?=\s|$)"""),
)
# "□ 실손의료보험 특별약관1(중증 비급여 실손의료비)" or "<배상책임보험>", each with an optional "<개정 ...>".
# A checkbox line does not match.
SECTION_TITLE_PATTERN = re.compile(
    r"^[^\S\r\n]*(?:"
    r"□[^\S\r\n]*(?P<boxed>[^□<\r\n]*(?:보험|특별약관\d*)(?:\([^)\r\n]*\))?)"
    r"|<(?P<angled>[^<>\r\n]*보험)>"
    r")[^\S\r\n]*(?:<[^\r\n]*)?$",
    re.MULTILINE,
)
SECTION_TITLED_DOC_TYPE = "표준약관"
WHITESPACE_PATTERN = re.compile(r"\s")


@dataclass(frozen=True)
class ArticleHeader:
    offset: int
    article: str
    article_title: str


@dataclass(frozen=True)
class SectionTitle:
    offset: int
    title: str


@dataclass(frozen=True)
class ChunkSpan:
    start: int
    end: int
    page_start: int
    page_end: int


@dataclass(frozen=True)
class PageNumberMarker:
    template: str
    number: int
    standalone: bool


class ChunkMetadata(TypedDict):
    doc_type: str
    issuer: str
    product: str
    generation: str
    effective_from: str
    effective_to: str
    review_expiry: str
    category: str
    format: str
    parser_name: str
    synthetic_degraded: bool


def is_table_of_contents_line(line: str) -> bool:
    stripped_line = line.strip()
    article_match = ARTICLE_NUMBER_PATTERN.match(stripped_line)

    return bool(
        DOT_LEADER_PATTERN.search(stripped_line)
        or (
            article_match
            and TOC_PAGE_NUMBER_PATTERN.search(stripped_line, article_match.end())
        )
    )

# 목차 줄 제거
def remove_table_of_contents_lines(page_text: str) -> str:
    return "".join(
        line for line in page_text.splitlines(keepends=True)
        if not is_table_of_contents_line(line)
    )


def get_page_number_marker(line: str) -> PageNumberMarker | None:
    # Locate a page number in a standalone line or bordering a text label.
    stripped_line = line.strip()
    if "|" in stripped_line or ARTICLE_NUMBER_PATTERN.match(stripped_line):
        return None

    standalone_match = STANDALONE_PAGE_NUMBER_PATTERN.fullmatch(stripped_line)
    marker_match = standalone_match or EMBEDDED_PAGE_NUMBER_PATTERN.search(stripped_line)
    if marker_match is None:
        return None

    # Keep other digits in the template, including the total in a page fraction.
    digits = PAGE_NUMBER_DIGITS_PATTERN.search(stripped_line, *marker_match.span())
    if digits is None or len(digits[0]) > MAX_REPETITION_KEY_LENGTH:
        return None

    template = stripped_line[:digits.start()] + "#" + stripped_line[digits.end():]
    return PageNumberMarker(" ".join(template.split()), int(digits[0]), standalone_match is not None)


def normalize_line_to_repetition_key(line: str) -> str:
    marker = get_page_number_marker(line)

    return marker.template if marker else " ".join(line.split())


def get_page_edge_line_indexes(lines: list[str], edge_line_count: int) -> set[int]:
    if edge_line_count <= 0:
        return set()

    nonblank_indexes = [index for index, line in enumerate(lines) if line.strip()]

    return set(nonblank_indexes[:edge_line_count] + nonblank_indexes[-edge_line_count:])


def get_page_edge_lines(page_text: str, edge_line_count: int = PAGE_EDGE_LINE_COUNT) -> list[str]:
    lines = page_text.splitlines()
    edge_indexes = get_page_edge_line_indexes(lines, edge_line_count)

    return [lines[index] for index in sorted(edge_indexes)]


def get_eligible_edge_line_key(line: str) -> str | None:
    if ARTICLE_NUMBER_PATTERN.match(line.lstrip()):
        return None

    collapsed_line = " ".join(line.split())
    key = normalize_line_to_repetition_key(line)
    # Keys with a masked page number must qualify through the numbering sequence.
    if key != collapsed_line or len(key) > MAX_REPETITION_KEY_LENGTH:
        return None

    # Preserve table headings and runs of hyphens used to redact contract text.
    if "|" in key or key.replace(" ", "") in FLATTENED_TABLE_HEADER_LABELS or not key.strip("-"):
        return None

    return key


def count_pages_per_edge_line_key(page_texts: list[str]) -> Counter[str]:
    page_counts: Counter[str] = Counter()

    for page_text in page_texts:
        page_counts.update({
            key for line in get_page_edge_lines(page_text)
            if (key := get_eligible_edge_line_key(line)) is not None
        })

    return page_counts


def find_repeated_header_footer_keys(page_texts: list[str]) -> set[str]:
    """Find keys using only the usable pages supplied by the caller."""
    page_count = len(page_texts)
    if page_count < MIN_REPEATED_PAGES:
        return set()

    return {
        key for key, count in count_pages_per_edge_line_key(page_texts).items()
        if count >= MIN_REPEATED_PAGES and count * 100 >= page_count * MIN_REPEATED_PAGE_PERCENT
    }


def remove_repeated_header_footer_lines(
    page_text: str, repeated_keys: Set[str], *, page_number_lines: Set[str] = frozenset(),
) -> str:
    if not repeated_keys and not page_number_lines:
        return page_text

    lines = page_text.splitlines(keepends=True)
    edge_indexes = get_page_edge_line_indexes(lines, PAGE_EDGE_LINE_COUNT)

    return "".join(
        line for index, line in enumerate(lines)
        if index not in edge_indexes or (
            line.strip() not in page_number_lines and get_eligible_edge_line_key(line) not in repeated_keys
        )
    )


def find_page_number_offsets(pages: Mapping[int, str]) -> dict[str, int]:
    # A constant offset requires the printed number to advance with the original page.
    counts: dict[tuple[str, bool], Counter[int]] = defaultdict(Counter)
    for page, text in pages.items():
        markers = {
            marker for line in get_page_edge_lines(text)
            if (marker := get_page_number_marker(line)) is not None
            and marker.number > 0 and len(marker.template) <= MAX_REPETITION_KEY_LENGTH
        }
        for marker in markers:
            counts[marker.template, marker.standalone][marker.number - page] += 1

    # Use only the best-supported offset per format and keep ambiguous ties.
    offsets: dict[str, int] = {}
    for (template, standalone), offset_counts in counts.items():
        (offset, support), *runner_up = offset_counts.most_common(2)
        if runner_up and runner_up[0][1] == support:
            continue

        # Standalone markers can be confirmed in short documents. Labels use the repetition threshold.
        minimum = MIN_NUMBERED_PAGES if standalone else MIN_REPEATED_PAGES
        if support >= minimum and (standalone or support * 100 >= len(pages) * MIN_REPEATED_PAGE_PERCENT):
            offsets[template] = offset

    return offsets


def find_page_number_lines(page_text: str, page: int, offsets: Mapping[str, int]) -> set[str]:
    if not offsets:
        return set()

    return {
        line.strip() for line in get_page_edge_lines(page_text)
        if (marker := get_page_number_marker(line)) is not None
        and offsets.get(marker.template) == marker.number - page
    }


def extract_bracketed_article_title(page_text: str, start: int, limit: int) -> str | None:
    opening_brackets, closing_brackets = TITLE_BRACKETS[page_text[start]]
    depth = 1

    # Avoid treating a malformed title as part of the next article candidate.
    for index in range(start + 1, limit):
        character = page_text[index]
        if character in opening_brackets:
            depth += 1
        elif character in closing_brackets:
            depth -= 1
            if depth == 0:
                return page_text[start + 1:index].strip() or None

    return None


def get_unbracketed_article_title(line: str, title_text: str) -> str | None:
    if (
        len(line) <= 30
        and not ANY_TITLE_BRACKET_PATTERN.search(title_text)
        and not ARTICLE_CITATION_PATTERN.search(title_text)
    ):
        return title_text

    return None


def find_article_headers(page_text: str) -> list[ArticleHeader]:
    # Find candidates at line starts and use the next candidate to bound wrapped titles.
    headers: list[ArticleHeader] = []
    matches = list(ARTICLE_LINE_START_PATTERN.finditer(page_text))
    limits = [match.start() for match in matches[1:]] + [len(page_text)] if matches else []

    for match, limit in zip(matches, limits, strict=True):
        # Bracketed titles may wrap, while a plain title must fit on one short line.
        title_start = match.end()
        if title_start < limit and page_text[title_start] in TITLE_BRACKETS:
            title = extract_bracketed_article_title(page_text, title_start, limit)
        else:
            line_break = LINE_BREAK_PATTERN.search(page_text, title_start, limit)
            line_end = line_break.start() if line_break else limit
            line = page_text[match.start():line_end].strip()
            title_text = page_text[title_start:line_end].strip()
            title = get_unbracketed_article_title(line, title_text)

        # Keep the original line offset while normalising the article number.
        if title is not None:
            article = "".join(match[1].split())
            headers.append(ArticleHeader(match.start(), article, title))

    return headers


def create_article_segment(
    text: str, page: int, header: ArticleHeader | None = None,
) -> ArticleSegment:
    return ArticleSegment(
        text=text,
        article=header.article if header else "",
        article_title=header.article_title if header else "",
        page_start=page,
        page_end=page,
        page_char_offsets=[PageCharOffset(page=page, start=0, end=len(text))],
    )


def append_page_prefix_to_segment(segment: ArticleSegment, prefix: str, page: int) -> None:
    start = len(segment.text)
    segment.text += prefix

    segment.page_end = page
    segment.page_char_offsets.append(PageCharOffset(page=page, start=start, end=len(segment.text)))


def split_pages_into_article_segments(
    page_texts: list[str], *, skip_empty_pages: bool = False,
) -> list[ArticleSegment]:
    segments: list[ArticleSegment] = []

    # Attribute each inter-page newline to the page it follows.
    for page, page_text in enumerate(page_texts, start=1):
        if skip_empty_pages and not page_text.strip():
            continue
        if page < len(page_texts):
            page_text += "\n"
        if not page_text:
            continue

        # Keep a page without headers in its own body segment.
        headers = find_article_headers(page_text)
        if not headers:
            segments.append(create_article_segment(page_text, page))
            continue

        # Text before the first header can continue a segment from the adjacent page.
        prefix = page_text[:headers[0].offset]
        if prefix:
            if segments and segments[-1].page_end == page - 1:
                append_page_prefix_to_segment(segments[-1], prefix, page)
            else:
                segments.append(create_article_segment(prefix, page))

        # Each header starts a new segment up to the next header or page end.
        header_ends = [header.offset for header in headers[1:]] + [len(page_text)]
        for header, end in zip(headers, header_ends, strict=True):
            segments.append(create_article_segment(page_text[header.offset:end], page, header))

    return segments


def find_chunk_end(text: str, start: int, previous_end: int) -> int:
    limit = min(start + MAX_CHUNK_CHARS, len(text))
    if limit == len(text):
        return limit

    # Search beyond the previous chunk so every split covers new text.
    search_start = max(previous_end, start + CHUNK_OVERLAP_CHARS)
    for break_pattern in CHUNK_BREAK_PATTERNS[:2]:
        matches = list(break_pattern.finditer(text, search_start, limit))
        if matches:
            return matches[-1].end()

    # A short complete row can end before the preferred minimum chunk length.
    if text[limit] in "\r\n":
        return limit
    if line_break := LINE_BREAK_PATTERN.search(text, max(start, previous_end), limit):
        return line_break.end()

    sentence_breaks = list(CHUNK_BREAK_PATTERNS[2].finditer(text, search_start, limit))
    if sentence_breaks:
        return sentence_breaks[-1].end()

    return limit


def find_overlap_start(text: str, start: int, end: int) -> int:
    target = max(start, end - CHUNK_OVERLAP_CHARS)
    tolerance = CHUNK_OVERLAP_CHARS // 4
    search_start = max(start, target - tolerance - 1)
    search_end = min(end - 1, target + tolerance)

    # Use the closest whitespace boundary within 50 characters of the target.
    boundaries = (match.end() for match in WHITESPACE_PATTERN.finditer(text, search_start, search_end))

    overlap_start = min(boundaries, key=lambda offset: (abs(offset - target), -offset), default=target)

    # Reduce overlap when it would force the next complete line to be split.
    if text[end - 1] in "\r\n":
        line_break = LINE_BREAK_PATTERN.search(text, end)
        next_line_end = line_break.start() if line_break else len(text)
        if next_line_end - end <= MAX_CHUNK_CHARS:
            return max(overlap_start, next_line_end - MAX_CHUNK_CHARS)

    return overlap_start


def split_segment_with_overlap(segment: ArticleSegment) -> Iterator[ChunkSpan]:
    page_offsets = segment.page_char_offsets
    page_starts = [offset.start for offset in page_offsets]
    start = previous_end = 0

    # Map the first and last included characters to their source pages.
    while previous_end < len(segment.text):
        end = find_chunk_end(segment.text, start, previous_end)
        first_page = page_offsets[bisect_right(page_starts, start) - 1].page
        last_page = page_offsets[bisect_right(page_starts, end - 1) - 1].page
        yield ChunkSpan(start, end, first_page, last_page)

        # Only look for an overlap if more text still needs to be covered.
        previous_end = end
        if end < len(segment.text):
            start = find_overlap_start(segment.text, start, end)


def find_section_titles(segment_text: str) -> list[SectionTitle]:
    return [
        SectionTitle(match.start(), (match["boxed"] or match["angled"]).strip())
        for match in SECTION_TITLE_PATTERN.finditer(segment_text)
    ]


def get_section_title_at(section_titles: list[SectionTitle], offset: int, carried_title: str) -> str:
    """Last title at or before the offset, or the one carried over from earlier segments."""
    preceding_titles = [section.title for section in section_titles if section.offset <= offset]

    return preceding_titles[-1] if preceding_titles else carried_title


def get_chunk_metadata(document: DocumentRecord, parser_name: str) -> ChunkMetadata:
    return ChunkMetadata(
        doc_type=document.doc_type,
        issuer=document.issuer,
        product=document.product,
        generation=document.generation,
        effective_from=document.effective_from,
        effective_to=document.effective_to,
        review_expiry=document.review_expiry,
        category=document.category,
        format=document.format,
        parser_name=parser_name,
        synthetic_degraded=document.synthetic_degraded,
    )


def clean_page_text(
    page_text: str, repeated_keys: Set[str] | None = None, *, page_number_lines: Set[str] = frozenset(),
) -> str:
    if repeated_keys is None:
        page_text = remove_table_of_contents_lines(page_text)
        repeated_keys = frozenset()

    page_without_repeated_lines = remove_repeated_header_footer_lines(
        page_text, repeated_keys, page_number_lines=page_number_lines,
    )

    return re.sub(r"\n{2,}", "\n", page_without_repeated_lines)


def chunk_document(
    document: DocumentRecord, parse_result: ParseResult, *, usable_pages: set[int] | None = None,
) -> list[Chunk]:
    # Remove TOC lines before using the selected pages to find recurring edge text.
    pages_without_toc = [
        remove_table_of_contents_lines(page_text) if usable_pages is None or page in usable_pages else ""
        for page, page_text in enumerate(parse_result.page_texts, start=1)
    ]
    repetition_page_numbers = usable_pages if usable_pages is not None else {
        page for page, page_text in enumerate(parse_result.page_texts, start=1) if page_text.strip()
    }
    repetition_pages = {
        page: page_text for page, page_text in enumerate(pages_without_toc, start=1)
        if page in repetition_page_numbers
    }
    repeated_keys = find_repeated_header_footer_keys(list(repetition_pages.values()))
    page_number_offsets = find_page_number_offsets(repetition_pages)

    # Keep original page positions while cleaning text before assigning offsets.
    cleaned_pages = [
        clean_page_text(page_text, repeated_keys, page_number_lines=find_page_number_lines(
            page_text, page, page_number_offsets,
        ))
        for page, page_text in enumerate(pages_without_toc, start=1)
    ]
    segments = split_pages_into_article_segments(cleaned_pages, skip_empty_pages=usable_pages is not None)

    # Carry the sequence across repeated article names and all unlabelled body segments.
    sequences: Counter[str] = Counter()
    metadata = get_chunk_metadata(document, parse_result.parser_name)
    chunks: list[Chunk] = []

    # A title applies until the next one, across segments.
    has_section_titles = document.doc_type == SECTION_TITLED_DOC_TYPE
    current_section_title = ""

    for segment in segments:
        section_titles = find_section_titles(segment.text) if has_section_titles else []
        # Keep only the original segment's text and the pages actually covered by each span.
        article_label = segment.article or "본문"
        for span in split_segment_with_overlap(segment):
            sequences[article_label] += 1
            seq = sequences[article_label]
            text = segment.text[span.start:span.end]
            chunks.append(Chunk(
                chunk_id=f"{document.doc_id}#{article_label}#{seq}",
                doc_id=document.doc_id,
                text=text,
                article=segment.article,
                article_title=segment.article_title,
                section_title=get_section_title_at(section_titles, span.start, current_section_title),
                seq=seq,
                page_start=span.page_start,
                page_end=span.page_end,
                n_chars=len(text),
                meta=metadata.copy(),
            ))
        current_section_title = get_section_title_at(section_titles, len(segment.text), current_section_title)

    return chunks


def save_chunks_to_jsonl(chunks: list[Chunk], output_path: Path = CHUNKS_JSONL_PATH) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    print(output_path)

    with output_path.open("w", encoding="utf-8", newline="\n") as jsonl_file:
        for chunk in chunks:
            jsonl_file.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")


def load_chunks_from_jsonl(input_path: Path = CHUNKS_JSONL_PATH) -> list[Chunk]:
    with input_path.open(encoding="utf-8") as jsonl_file:
        return [Chunk(**json.loads(line)) for line in jsonl_file if line.strip()]
