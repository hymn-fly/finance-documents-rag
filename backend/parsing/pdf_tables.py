"""Detect open-sided PDF tables and convert their cells into row sentences."""

from __future__ import annotations

import re
from operator import itemgetter
from statistics import mean, median
from typing import TYPE_CHECKING

from pdfplumber.utils import cluster_objects

from parsing.schemas import (
    HorizontalSegment, NumericAlignment, PdfLayoutBox, PdfTableCell, PdfTableLine, RevisionBlock, RevisionRow,
)

if TYPE_CHECKING:
    from pdfplumber.page import Page
    from pdfplumber.table import Table
    from pdfplumber.utils.typing import T_obj

NUMBER_VALUE = re.compile(r"[+-]?\d[\d,]*(?:\.\d+)?\s*%?")
NUMBERED_ITEM = re.compile(r"\d+\)\s*\S")
CELL_ITEM = re.compile(r"(?:(?:\d+[.)]|[가-힣][.)]|[-•▪●])\s+|[①-⑳]|[^\W\d_][^:\n]{0,15}\s*:)")
SPACED_LABEL = re.compile(r"([가-힣]) ([가-힣])((?:\([^()]+\))?)")
ARTICLE_START = re.compile(r"^제\s*\d+\s*[조장](?:\s*의\s*\d+)?")
PARAGRAPH_START = re.compile(r"^[①-⑳](?:\s*[~～]\s*[①-⑳])?")
OLD_PARAGRAPH_REF = re.compile(r"<\s*현행\s*제\s*(\d+)\s*항과\s*같음\s*>")
NEW_PARAGRAPH = re.compile(r"<\s*항\s*신설\s*>")
SPAN_TOLERANCE = 1.5
REVISION_ALIGNMENT_PT = 6.0
PDFPLUMBER_X_TOLERANCE = 1.5
ROW_LINE_MIN_EXTENSION_PT = 30
ROW_LINE_MIN_COUNT = 3
COLUMN_LINE_MIN_ROW_COVERAGE = 0.9
SEPARATOR_MAX_THICKNESS_PT = 2
EDGE_JOIN_TOLERANCE_PT = 3


##############################################
###   Table to sentence conversion         ###
##############################################


def normalize_horizontal_space(text: str) -> str:
    return re.sub(r"[^\S\r\n]+", " ", text).strip()


def remove_whitespace(text: str) -> str:
    return re.sub(r"\s+", "", text)


def boxes_overlap_horizontally(first: PdfLayoutBox, second: PdfLayoutBox) -> float:
    return max(0, min(first.x1, second.x1) - max(first.x0, second.x0))


def extract_positioned_lines(page: Page, cell: PdfTableCell, x_tolerance: float) -> list[PdfTableLine]:
    lines = page.crop((cell.box.x0, cell.box.top, cell.box.x1, cell.box.bottom), strict=False).extract_text_lines(
        x_tolerance=x_tolerance, keep_blank_chars=True, return_chars=False,
    )

    return [
        PdfTableLine(text=normalize_horizontal_space(line["text"]), x0=line["x0"], top=line["top"])
        for line in lines if line["text"].strip()
    ]


def extract_positioned_rows(table: Table, x_tolerance: float) -> list[list[PdfTableCell]]:
    extracted = table.extract(x_tolerance=x_tolerance, keep_blank_chars=True)

    return [
        [
            PdfTableCell(box=PdfLayoutBox(x0=box[0], top=box[1], x1=box[2], bottom=box[3]), text=text)
            for box, text in zip(row.cells, values, strict=True)
            if box is not None and text is not None
        ]
        for row, values in zip(table.rows, extracted, strict=True)
    ]


def find_header_cells(rows: list[list[PdfTableCell]]) -> list[PdfTableCell]:
    # Require short labels and a body below before consuming a row as the header.
    if len(rows) < 2:
        return []

    labels = [cell for cell in rows[0] if cell.text.strip()]
    if len(labels) < 2:
        return []

    # Values, wrapped prose and list items remain body content.
    # cell의 줄바꿈은 2 이하로 설정. knia_4000.pdf 의 해지공제 비용에 7년 이상 열 때문에.
    return labels if all(
        len(cell.text.strip().splitlines()) <= 2 and len(remove_whitespace(cell.text)) <= 24
        and not NUMBER_VALUE.fullmatch(cell.text.strip()) and not CELL_ITEM.match(cell.text.strip())
        and not cell.text.strip().endswith((".", "다."))
        for cell in labels
    ) else []


def get_cell_header(cell: PdfTableCell, headers: list[PdfTableCell]) -> str:
    overlaps = [boxes_overlap_horizontally(cell.box, header.box) for header in headers]
    if not overlaps or max(overlaps) == 0 or overlaps.count(max(overlaps)) != 1:
        return ""

    text = normalize_horizontal_space(headers[overlaps.index(max(overlaps))].text)
    return SPACED_LABEL.sub(r"\1\2\3", text) if SPACED_LABEL.fullmatch(text) else text


def format_cell_text(text: str) -> str:
    # Keep lists and stacked numeric values distinct within a single field.
    lines = [normalize_horizontal_space(line) for line in text.splitlines() if line.strip()]
    if len(lines) > 1 and all(NUMBER_VALUE.fullmatch(line) for line in lines):
        return " / ".join(lines)

    # A continuation line stays within the preceding condition or item.
    return "".join(
        ("" if index == 0 else " / " if CELL_ITEM.match(line) else " ") + line
        for index, line in enumerate(lines)
    )


def format_table_row(fields: list[tuple[str, str]]) -> str:
    return ", ".join(f"{label}: {value}" for label, value in fields if value)


def get_score_row_starts(content: list[PdfTableLine], scores: list[PdfTableLine]) -> list[int]:
    # Only a column of independent numeric values can anchor these rows.
    if len(scores) < 2 or len(content) < len(scores) or not all(NUMBER_VALUE.fullmatch(line.text) for line in scores):
        return []

    # Use the content's line pitch to allow for font/baseline differences.
    pitch = median(next_line.top - line.top for line, next_line in zip(content, content[1:]))
    tolerance = pitch / 3
    starts: list[int] = []
    for score in scores:
        matches = [index for index, line in enumerate(content) if abs(line.top - score.top) <= tolerance]
        if len(matches) != 1:
            return []
        starts.append(matches[0])

    # Marked items must agree with the score positions, including missing values.
    if starts[0] != 0 or starts != sorted(set(starts)):
        return []
    numbered = [
        index for index, line in enumerate(content)
        if NUMBERED_ITEM.match(line.text) and abs(line.x0 - content[0].x0) <= SPAN_TOLERANCE
    ]
    if numbered and numbered != starts:
        return []

    return starts


def get_verified_cell_lines(page: Page, cell: PdfTableCell, x_tolerance: float) -> list[PdfTableLine] | None:
    lines = extract_positioned_lines(page, cell, x_tolerance)

    if remove_whitespace(cell.text) != remove_whitespace("".join(line.text for line in lines)):
        return None

    return lines


def get_numeric_column(cells: list[PdfTableCell]) -> int | None:
    candidates = []
    for index, cell in enumerate(cells):
        lines = [line.strip() for line in cell.text.splitlines() if line.strip()]
        if len(lines) >= 2 and all(NUMBER_VALUE.fullmatch(line) for line in lines):
            candidates.append(index)

    return candidates[0] if len(candidates) == 1 else None


def find_aligned_content_column(
    page: Page, cells: list[PdfTableCell], score_index: int, scores: list[PdfTableLine], x_tolerance: float,
) -> NumericAlignment | None:
    # Rule out rows whose cells do not cover the same span.
    top = max(cell.box.top for cell in cells)
    bottom = min(cell.box.bottom for cell in cells)
    scores_box = cells[score_index].box
    if top > scores_box.top + SPAN_TOLERANCE or bottom < scores_box.bottom - SPAN_TOLERANCE:
        return None

    # Require a single text column that provides confirmed starts for all numeric values.
    aligned = []
    for index, cell in enumerate(cells):
        if index == score_index or not cell.text.strip():
            continue
        if cell.box.top < scores_box.top - SPAN_TOLERANCE or cell.box.bottom > scores_box.bottom + SPAN_TOLERANCE:
            continue
        content = get_verified_cell_lines(page, cell, x_tolerance)
        if content and (starts := get_score_row_starts(content, scores)):
            aligned.append(NumericAlignment(index, content, starts))

    return aligned[0] if len(aligned) == 1 else None


def split_numeric_row(page: Page, cells: list[PdfTableCell], labels: list[str], x_tolerance: float) -> list[str]:
    # Infer the numeric role from the values and align them to a unique text column.
    score_index = get_numeric_column(cells)
    if score_index is None:
        return []
    scores = get_verified_cell_lines(page, cells[score_index], x_tolerance)
    if not scores or not (alignment := find_aligned_content_column(page, cells, score_index, scores, x_tolerance)):
        return []
    content_index, content, starts = alignment.content_index, alignment.lines, alignment.starts

    # Only single-value fields may be shared without independent row boundaries.
    shared_indices = set(range(len(cells))) - {content_index, score_index}
    if any(
        len(remove_whitespace(cells[index].text)) > 24
        or any(CELL_ITEM.match(line.lstrip()) for line in cells[index].text.splitlines())
        for index in shared_indices
    ):
        return []

    # Partition the content and retain columns in their original order.
    rows = []
    values = [format_cell_text(cell.text) for cell in cells]
    for start, end, score in zip(starts, starts[1:] + [len(content)], scores, strict=True):
        values[content_index] = " ".join(line.text for line in content[start:end])
        values[score_index] = score.text
        rows.append(format_table_row(list(zip(labels, values, strict=True))))

    return rows


def split_revision_blocks(lines: list[PdfTableLine], *, notes: bool = False) -> list[RevisionBlock]:
    # Start a block at a clause, paragraph, insertion placeholder or remark bullet.
    groups: list[list[PdfTableLine]] = []
    for line in lines:
        new_note = notes and bool(re.match(r"^[-•▪]\s", line.text))
        new_clause = not notes and (
            ARTICLE_START.match(line.text) or PARAGRAPH_START.match(line.text) or NEW_PARAGRAPH.fullmatch(line.text)
        )
        if not groups or new_note or new_clause:
            groups.append([])
        groups[-1].append(line)

    # Carry each article context down to its own paragraphs only.
    blocks = []
    article = ""
    for group in groups:
        first = group[0].text
        heading = not notes and bool(ARTICLE_START.match(first))
        if heading:
            article = first
        marker = PARAGRAPH_START.match(first) if not notes else None
        paragraph = remove_whitespace(marker[0]) if marker else ""
        blocks.append(RevisionBlock(" ".join(line.text for line in group), group[0].top, article, paragraph, heading))

    return blocks


def article_key(article: str) -> str:
    match = ARTICLE_START.match(article)

    return remove_whitespace(match[0]) if match else ""


def revision_match_priority(current: RevisionBlock, proposal: RevisionBlock) -> int:
    # A shared article number or title establishes the comparison scope.
    aligned = abs(current.top - proposal.top) <= REVISION_ALIGNMENT_PT
    same_article = bool(current.article and article_key(current.article) == article_key(proposal.article))
    current_title = re.search(r"\(([^()]+)\)", current.article)
    proposal_title = re.search(r"\(([^()]+)\)", proposal.article)
    same_title = bool(current_title and proposal_title and remove_whitespace(current_title[1]) == remove_whitespace(proposal_title[1]))
    if current.heading or proposal.heading:
        return 2 if aligned and current.heading and proposal.heading and (same_article or same_title) else 0

    # An explicit reference can account for renumbering and vertical displacement.
    reference = OLD_PARAGRAPH_REF.search(proposal.text)
    if reference:
        number = int(reference[1])
        return 3 if same_article and 1 <= number <= 20 and current.paragraph == chr(0x245F + number) else 0

    # Pair additions and shifted paragraphs only inside an established scope.
    if not (same_article or same_title) or not aligned:
        return 0
    if NEW_PARAGRAPH.fullmatch(current.text):
        return 2 if proposal.paragraph else 0

    if not current.paragraph or not proposal.paragraph:
        return 0
    if current.paragraph == proposal.paragraph:
        return 1

    # A different number needs shared wording or an explicit reference.
    old_text = remove_whitespace(PARAGRAPH_START.sub("", current.text))
    new_text = remove_whitespace(PARAGRAPH_START.sub("", proposal.text))
    return 1 if len(old_text) >= 16 and old_text[:16] == new_text[:16] else 0


def get_unique_best_index(priorities: list[int]) -> int | None:
    best = max(priorities, default=0)

    return priorities.index(best) if best > 0 and priorities.count(best) == 1 else None


def match_revision_blocks(current: list[RevisionBlock], proposed: list[RevisionBlock]) -> list[RevisionRow]:
    # Require mutual preference so two proposals cannot claim the same current paragraph.
    priorities = [[revision_match_priority(old, new) for new in proposed] for old in current]
    best_current = [
        get_unique_best_index([ratings[index] for ratings in priorities]) for index in range(len(proposed))
    ]

    # Keep unmatched blocks under their original column labels.
    rows = []
    matched_proposals = set()
    for index, (old, ratings) in enumerate(zip(current, priorities, strict=True)):
        best = get_unique_best_index(ratings)
        if best is not None and best_current[best] == index:
            rows.append(RevisionRow(current=old, proposal=proposed[best]))
            matched_proposals.add(best)
        else:
            rows.append(RevisionRow(current=old))

    rows.extend(RevisionRow(proposal=new) for index, new in enumerate(proposed) if index not in matched_proposals)

    return rows


def attach_revision_notes(rows: list[RevisionRow], notes: list[RevisionBlock]) -> None:
    # Anchor a note to the start of the applicable proposed change, not its wrapped lines.
    for note in notes:
        matches = [
            row for row in rows if row.proposal and abs(note.top - row.proposal.top) <= REVISION_ALIGNMENT_PT
            and row.note is None
        ]
        if len(matches) == 1:
            matches[0].note = note
        else:
            rows.append(RevisionRow(note=note))


def format_revision_row(row: RevisionRow, labels: list[str], column_order: list[int]) -> str:
    # Include article context on independently searchable paragraph rows.
    articles = dict.fromkeys(block.article for block in (row.current, row.proposal) if block and block.article)
    fields = [("조항", " / ".join(articles))] if articles and not any(
        block and block.heading for block in (row.current, row.proposal)
    ) else []

    fields.extend(
        (labels[index], block.text)
        for index, block in sorted(zip(column_order, (row.current, row.proposal, row.note)))
        if block
    )

    return format_table_row(fields)


def has_article_markers(cell: PdfTableCell) -> bool:
    return any(ARTICLE_START.match(line.lstrip()) for line in cell.text.splitlines())


def get_revision_direction(lines: list[PdfTableLine]) -> int:
    return sum(
        bool(OLD_PARAGRAPH_REF.search(line.text)) - bool(NEW_PARAGRAPH.fullmatch(line.text))
        for line in lines
    )


def split_revision_row(page: Page, cells: list[PdfTableCell], labels: list[str], x_tolerance: float) -> list[str]:
    # Two columns with clause markers can be compared, with at most one annotation column.
    clause_columns = [index for index, cell in enumerate(cells) if has_article_markers(cell)]
    if len(clause_columns) != 2 or len(cells) > 3:
        return []
    other_columns = [index for index in range(len(cells)) if index not in clause_columns]
    column_order = clause_columns + other_columns

    # Keep original cells if the positioned read disagrees or the clause structures are unrelated.
    positioned = [get_verified_cell_lines(page, cells[index], x_tolerance) for index in column_order]
    if any(lines is None for lines in positioned):
        return []
    first, second = positioned[0] or [], positioned[1] or []
    if get_revision_direction(first) > get_revision_direction(second):
        first, second = second, first
        column_order[:2] = reversed(column_order[:2])
    rows = match_revision_blocks(split_revision_blocks(first), split_revision_blocks(second))
    if not any(row.current and row.proposal and row.current.heading for row in rows):
        return []

    # Retain annotation blocks and read the labels directly from the PDF.
    if other_columns:
        attach_revision_notes(rows, split_revision_blocks(positioned[2] or [], notes=True))

    return [format_revision_row(row, labels, column_order) for row in sorted(rows, key=lambda row: row.top)]


def convert_table_to_sentences(table: Table, x_tolerance: float) -> list[str]:
    # Resolve header cells and retain row spans in source order.
    rows = [row for row in extract_positioned_rows(table, x_tolerance) if any(cell.text.strip() for cell in row)]
    headers = find_header_cells(rows)
    
    body = rows[1:] if headers else rows
    column_numbers = {column.bbox[0]: index for index, column in enumerate(table.columns, 1)}

    # Carry a previous cell into the next physical row only when its geometry spans that row.
    output = []
    active_cells: list[PdfTableCell] = []
    for row in body:
        top = min(cell.box.top for cell in row)
        active_cells = [cell for cell in active_cells if cell.box.bottom > top + SPAN_TOLERANCE]
        cells = sorted([*active_cells, *row], key=lambda cell: cell.box.x0)
        active_cells = [cell for cell in cells if cell.text.strip()]
        labelled = [(cell, get_cell_header(cell, headers)) for cell in cells]
        fields = [(cell, label) for cell, label in labelled if label or cell.text.strip()]
        cells = [cell for cell, _ in fields]
        labels = [label or f"열 {column_numbers[cell.box.x0]}" for cell, label in fields]

        # Special layouts expand only when their expected correspondence can be established.
        if expanded := (
            split_numeric_row(table.page, cells, labels, x_tolerance)
            or split_revision_row(table.page, cells, labels, x_tolerance)
        ):
            output.extend(expanded)
        else:
            output.append(format_table_row(list(zip(labels, (format_cell_text(cell.text) for cell in cells), strict=True))))

    return output


##############################################
###   Single column table detection        ###
##############################################


def count_distinct_filled_cells_in_row(row: list[str | None]) -> int:
    return len({cell.strip() for cell in row if cell is not None and cell.strip()})


def is_single_column_table(table: Table, *, x_tolerance: float = PDFPLUMBER_X_TOLERANCE) -> bool:
    rows = table.extract(x_tolerance=x_tolerance, keep_blank_chars=True)

    return all(count_distinct_filled_cells_in_row(row) <= 1 for row in rows)


##############################################
###   Open sided table completion          ###
##############################################


def is_separator_edge(page: Page, edge: T_obj) -> bool:
    page_left, page_top, page_right, page_bottom = page.bbox
    if not (
        edge["x0"] <= page_right and edge["x1"] >= page_left
        and edge["top"] <= page_bottom and edge["bottom"] >= page_top
    ):
        return False

    if edge["object_type"] == "line":
        return True

    # pdfplumber flattens rectangle edges but retains the source rectangle's points.
    if edge["object_type"] != "rect_edge":
        return False

    cross_axis_index = 1 if edge["orientation"] == "h" else 0
    cross_axis = [point[cross_axis_index] for point in edge["pts"]]

    return max(cross_axis) - min(cross_axis) <= SEPARATOR_MAX_THICKNESS_PT


def join_separator_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    joined: list[tuple[float, float]] = []
    for start, end in sorted(intervals):
        if joined and start <= joined[-1][1] + EDGE_JOIN_TOLERANCE_PT:
            previous_start, previous_end = joined[-1]
            joined[-1] = (previous_start, max(previous_end, end))
        else:
            joined.append((start, end))

    return joined


def join_collinear_horizontal_separators(page: Page) -> list[HorizontalSegment]:
    separators = [edge for edge in page.horizontal_edges if is_separator_edge(page, edge)]
    groups = cluster_objects(separators, itemgetter("top"), EDGE_JOIN_TOLERANCE_PT)

    segments = []
    for group in groups:
        y = mean({edge["top"] for edge in group})
        intervals = join_separator_intervals([(edge["x0"], edge["x1"]) for edge in group])
        segments.extend(HorizontalSegment(y, start, end) for start, end in intervals)

    return segments


def find_inner_row_lines(table: Table, segments: list[HorizontalSegment]) -> list[HorizontalSegment]:
    left, top, right, bottom = table.bbox
    tolerance = EDGE_JOIN_TOLERANCE_PT

    return [
        segment for segment in segments
        if top - tolerance <= segment.y <= bottom + tolerance
        and segment.x0 <= left + tolerance and segment.x1 >= right - tolerance
    ]


def find_row_lines_extending_past_table(table: Table, segments: list[HorizontalSegment]) -> list[HorizontalSegment]:
    left, _, right, _ = table.bbox

    return [
        segment for segment in find_inner_row_lines(table, segments)
        if left - segment.x0 >= ROW_LINE_MIN_EXTENSION_PT or segment.x1 - right >= ROW_LINE_MIN_EXTENSION_PT
    ]


def find_column_lines_covering_rows(page: Page, row_lines: list[HorizontalSegment]) -> list[float]:
    # Limit vertical evidence to the bounding box of the row segments.
    left = min(line.x0 for line in row_lines)
    right = max(line.x1 for line in row_lines)
    top = min(line.y for line in row_lines)
    bottom = max(line.y for line in row_lines)
    minimum_height = (bottom - top) * COLUMN_LINE_MIN_ROW_COVERAGE
    separators = [
        edge for edge in page.vertical_edges
        if left < edge["x0"] < right and edge["top"] < bottom and edge["bottom"] > top
        and is_separator_edge(page, edge)
    ]

    # Join thin strokes across row boundaries before checking coverage.
    columns = []
    for group in cluster_objects(separators, itemgetter("x0"), EDGE_JOIN_TOLERANCE_PT):
        intervals = join_separator_intervals([(edge["top"], edge["bottom"]) for edge in group])
        if any(min(end, bottom) - max(start, top) >= minimum_height for start, end in intervals):
            columns.append(mean({edge["x0"] for edge in group}))

    return columns


def has_words_outside_table(page: Page, table: Table, completed_box: PdfLayoutBox) -> bool:
    left, _, right, _ = table.bbox
    outside_spans = [(completed_box.x0, left), (right, completed_box.x1)]

    return any(
        page.crop((start, completed_box.top, end, completed_box.bottom), strict=False).extract_words()
        for start, end in outside_spans if end - start > EDGE_JOIN_TOLERANCE_PT
    )


def complete_open_sided_table(
    page: Page, table: Table, *, x_tolerance: float = PDFPLUMBER_X_TOLERANCE,
) -> Table | None:
    # Require several distinct separators that span the table and extend past its side.
    segments = join_collinear_horizontal_separators(page)
    extending_lines = find_row_lines_extending_past_table(table, segments)
    if len({line.y for line in extending_lines}) < ROW_LINE_MIN_COUNT:
        return None

    # Extend the sides using the outer separators and keep full-width inner row breaks.
    left = min(line.x0 for line in extending_lines)
    right = max(line.x1 for line in extending_lines)
    row_lines = find_inner_row_lines(table, segments)
    row_positions = sorted({line.y for line in row_lines})
    box = PdfLayoutBox(x0=left, top=row_positions[0], x1=right, bottom=row_positions[-1])
    column_positions = [
        position for position in find_column_lines_covering_rows(page, row_lines)
        if left + EDGE_JOIN_TOLERANCE_PT < position < right - EDGE_JOIN_TOLERANCE_PT
    ]

    # Detect the new grid inside the completed region.
    cropped_page = page.crop((box.x0, box.top, box.x1, box.bottom), strict=False)
    candidates = cropped_page.find_tables({
        "horizontal_strategy": "explicit",
        "vertical_strategy": "explicit",
        "explicit_horizontal_lines": row_positions,
        "explicit_vertical_lines": [left, *column_positions, right],
    })
    if len(candidates) != 1 or is_single_column_table(candidates[0], x_tolerance=x_tolerance):
        return None

    # Accept the wider grid only if it recovers text from outside the original sides.
    completed = candidates[0]
    x0, top, x1, bottom = completed.bbox
    completed_box = PdfLayoutBox(x0=x0, top=top, x1=x1, bottom=bottom)

    return completed if has_words_outside_table(page, table, completed_box) else None


def get_table_area(table: Table) -> float:
    left, top, right, bottom = table.bbox

    return (right - left) * (bottom - top)


def table_contains_candidate(table: Table, candidate: Table) -> bool:
    left, top, right, bottom = table.bbox
    candidate_left, candidate_top, candidate_right, candidate_bottom = candidate.bbox
    tolerance = EDGE_JOIN_TOLERANCE_PT

    return (
        left - tolerance <= candidate_left and top - tolerance <= candidate_top
        and right + tolerance >= candidate_right and bottom + tolerance >= candidate_bottom
    )


def remove_tables_inside_completed_tables(tables: list[Table], completed_tables: list[Table]) -> list[Table]:
    # Keep the largest completions when rounding makes two bounds nearly equal.
    outer_tables = []
    for table in sorted(completed_tables, key=get_table_area, reverse=True):
        if not any(table_contains_candidate(outer, table) for outer in outer_tables):
            outer_tables.append(table)

    return [
        table for table in tables
        if table in outer_tables or not any(table_contains_candidate(outer, table) for outer in outer_tables)
    ]
