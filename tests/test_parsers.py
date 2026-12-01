from pathlib import Path
from types import SimpleNamespace

import pdfplumber
import pymupdf
import pytest

from parsing import pdf_tables
from parsing.chunking import clean_page_text
from parsing.parsers import (
    PDF_PAGE_REPARSERS,
    assign_chars_to_reading_items,
    build_page_text_from_reading_items,
    count_upward_block_jumps,
    extract_page_text_with_pymupdf_layout,
    get_rotated_pymupdf_text_block_boxes,
    order_block_boxes_for_reading,
    sort_block_boxes_by_xy_cut,
)
from parsing.pdf_tables import convert_table_to_sentences, get_score_row_starts
from schemas import PdfLayoutBox, PdfLayoutChar, PdfTableCell, PdfTableLine, PdfTableRegion


def make_box(x0: float, top: float, x1: float, bottom: float) -> PdfLayoutBox:
    return PdfLayoutBox(x0=x0, top=top, x1=x1, bottom=bottom)


def make_char(x: float, y: float, text: str) -> PdfLayoutChar:
    return PdfLayoutChar(x0=x, top=y, x1=x + 1, bottom=y + 1, text=text)


# 빈 셀에는 값을 채우지 않고 원본 열 이름과 행 순서를 유지하는지 확인
def test_table_sentences_keep_empty_cells():
    table = SimpleNamespace(
        rows=[
            SimpleNamespace(cells=[(0, 0, 10, 10), (10, 0, 20, 10), (20, 0, 30, 10)]),
            SimpleNamespace(cells=[(0, 10, 10, 25), (10, 10, 20, 20), (20, 10, 30, 20)]),
            SimpleNamespace(cells=[None, (10, 20, 20, 25), (20, 20, 30, 25)]),
        ],
        columns=[SimpleNamespace(bbox=(x, 0, x + 10, 25)) for x in (0, 10, 20)],
        page=None,
        extract=lambda **kwargs: [["이름", "설명", "비고"], ["가|나", "문장\n계속", ""], [None, "다음", "12"]],
    )

    assert convert_table_to_sentences(table, 1.5) == [
        "이름: 가|나, 설명: 문장 계속", "이름: 가|나, 설명: 다음, 비고: 12",
    ]


# 항목 번호 세 개 중 한 항목의 점수가 없으면 나머지 점수도 임의로 붙이지 않는지 확인
def test_score_rows_reject_missing_score():
    content = [PdfTableLine(f"{i + 1}) 내용", 10, 10 + i * 10) for i in range(3)]
    scores = [PdfTableLine("80", 50, 10), PdfTableLine("10", 50, 30)]

    assert get_score_row_starts(content, scores) == []


# 헤더 문구와 무관하게 정렬된 숫자열과 설명을 짝짓고 독립 설명열이 둘이면 구획을 유지하는지 확인
@pytest.mark.parametrize("ambiguous", [False, True])
def test_numeric_rows_use_alignment(monkeypatch, ambiguous):
    texts = ["설명 하나\n이어서 설명\n설명 둘", "14\n10", "참조 하나\n참조 둘" if ambiguous else "공통"]
    cells = [PdfTableCell(make_box(i * 10, 0, i * 10 + 10, 40), text) for i, text in enumerate(texts)]
    labels = ["관찰 사항", "가중치", "범주"]
    monkeypatch.setattr(pdf_tables, "get_verified_cell_lines", lambda page, cell, tolerance: [
        PdfTableLine(text, cell.box.x0, top)
        for text, top in zip(cell.text.splitlines(), [0, 10, 20] if cell == cells[0] else [0, 20])
    ])

    rows = pdf_tables.split_numeric_row(None, cells, labels, 1.5)

    assert rows == ([] if ambiguous else [
        "관찰 사항: 설명 하나 이어서 설명, 가중치: 14, 범주: 공통",
        "관찰 사항: 설명 둘, 가중치: 10, 범주: 공통",
    ])


# 임의 헤더의 조항 비교표에서 명시적 항 참조로 대응을 찾고 원본 열 순서를 유지하는지 확인
def test_revision_rows_use_clause_links(monkeypatch):
    texts = ["제4조(안내)\n③ <현행 제2항과 같음>", "제4조(안내)\n② 기존 문구"]
    cells = [PdfTableCell(make_box(i * 10, 0, i * 10 + 10, 30), text) for i, text in enumerate(texts)]
    monkeypatch.setattr(pdf_tables, "get_verified_cell_lines", lambda page, cell, tolerance: [
        PdfTableLine(text, cell.box.x0, i * 10) for i, text in enumerate(cell.text.splitlines())
    ])

    rows = pdf_tables.split_revision_row(None, cells, ["버전 B", "버전 A"], 1.5)

    assert rows[1] == "조항: 제4조(안내), 버전 B: ③ <현행 제2항과 같음>, 버전 A: ② 기존 문구"


# 정상적인 단 전환은 역행에서 제외하고 같은 단의 위쪽 이동만 세는지 확인
def test_count_jumps_distinguishes_columns():
    columns = [make_box(x, y, x + 20, y + 5) for x in (0, 40) for y in (0, 10, 20, 30)]
    reversed_column = list(reversed(columns[:4]))

    assert count_upward_block_jumps(columns) == 0
    assert count_upward_block_jumps(reversed_column) == 3


# 머리글과 하단 블록 사이에서 왼쪽 단과 오른쪽 단을 각각 읽는지 확인
def test_xy_cut_keeps_columns_together():
    header = make_box(0, 0, 100, 8)
    footer = make_box(0, 56, 100, 65)
    left = [make_box(0, y, 40, y + 10) for y in (14, 32)]
    right = [make_box(60, y, 100, y + 10) for y in (14, 32)]

    assert sort_block_boxes_by_xy_cut([footer, right[0], left[1], header, left[0], right[1]]) == [
        header, *left, *right, footer,
    ]


# 두 단의 문단 여백이 같은 높이에 있어도 가로로 섞어 읽지 않는지 확인
def test_xy_cut_keeps_aligned_columns():
    left = [make_box(0, y, 40, y + 10) for y in (0, 45)]
    right = [make_box(60, y, 100, y + 10) for y in (0, 45)]

    assert sort_block_boxes_by_xy_cut([right[0], left[1], left[0], right[1]]) == [*left, *right]


# 단 하나인 문서는 위쪽부터 정렬하는지 확인
def test_xy_cut_sorts_single_column():
    boxes = [make_box(0, y, 50, y + 4) for y in (0, 9, 22, 37)]

    assert sort_block_boxes_by_xy_cut(boxes[::-1]) == boxes


# 저장 순서는 정상일 때 유지하고 역행이 세 번이면 XY-cut을 쓰는지 확인
def test_reading_order_switches_on_jumps():
    boxes = [make_box(0, y, 50, y + 4) for y in (0, 9, 22, 37)]

    stream = order_block_boxes_for_reading(boxes)
    jumbled = order_block_boxes_for_reading(boxes[::-1])

    assert (stream.reading_order, stream.boxes) == ("stream", boxes)
    assert (jumbled.reading_order, jumbled.boxes) == ("xy_cut", boxes)


# 표 안 블록의 역행은 페이지 읽기 순서 판정에서 제외하는지 확인
def test_reading_order_ignores_table_jumps():
    boxes = [make_box(0, y, 20, y + 4) for y in (30, 20, 10, 0)]
    table = PdfTableRegion(box=make_box(0, 0, 20, 35), sentences=["표"])

    assert order_block_boxes_for_reading(boxes, [table]).reading_order == "stream"


# 표 우선, 가장 가까운 블록, 각 글자의 단일 배정을 함께 확인
def test_assign_chars_uses_one_destination():
    boxes = [make_box(0, 0, 20, 30), make_box(60, 0, 80, 30)]
    table = PdfTableRegion(box=make_box(5, 10, 75, 23), sentences=["표"])
    chars = [make_char(7, 12, "표"), make_char(70, 12, "셀"), make_char(55, 5, "밖"), make_char(5, 1, "글")]

    items = assign_chars_to_reading_items(chars, [table], boxes)

    assert items.table_chars == [chars[:2]]
    assert items.block_chars == [[chars[3]], [chars[2]]]
    assert items.table_indices_by_block == [[0], []]


# 두 블록에 걸친 표의 행 문장을 첫 글자의 블록에서 한 번만 출력하는지 확인
def test_build_page_emits_table_once(monkeypatch):
    boxes = [make_box(0, 0, 20, 30), make_box(60, 0, 80, 30)]
    table = PdfTableRegion(box=make_box(5, 10, 75, 23), sentences=["항목: 표"])
    chars = [make_char(5, 1, "앞"), make_char(7, 12, "표"), make_char(70, 12, "셀"), make_char(70, 27, "뒤")]
    items = assign_chars_to_reading_items(chars, [table], boxes)
    monkeypatch.setattr(pdfplumber.utils, "extract_text", lambda chars, **kwargs: "".join(c["text"] for c in chars))

    assert build_page_text_from_reading_items(items, [table]) == "앞\n항목: 표\n뒤"


# 90도 회전 보정이 텍스트 블록에 적용되고 이미지 블록은 제외되는지 확인
def test_rotated_boxes_match_pdfplumber():
    mu_page = SimpleNamespace(
        rotation_matrix=pymupdf.Matrix(0, 1, -1, 0, 100, 0),
        get_text=lambda mode: [(10, 20, 30, 40, "text", 0, 0), (0, 0, 10, 10, "", 1, 1)],
    )

    assert get_rotated_pymupdf_text_block_boxes(mu_page) == [make_box(60, 10, 80, 30)]


# 목차처럼 보이는 값이 마크다운 셀에 있어도 페이지 정리에서 행이 보존되는지 확인
def test_clean_page_keeps_markdown_rows():
    markdown = "| 제1조 목적 ··· 3 |\n| --- |\n| 12 |"

    assert clean_page_text(markdown) == markdown


def read_pdf_page(document: str, page_number: int, *, directory: str = "raw"):
    path = Path(__file__).resolve().parents[1] / "data" / directory / f"{document}.pdf"
    if not path.exists():
        pytest.skip(f"원본 PDF가 없음: {document}")

    with pymupdf.open(path) as mu_pdf, pdfplumber.open(path) as pl_pdf:
        return extract_page_text_with_pymupdf_layout(mu_pdf[page_number - 1], pl_pdf.pages[page_number - 1])


# DB 약관 10쪽에서 두 단이 섞이지 않고 90일 면책 문구의 띄어쓰기가 유지되는지 확인
def test_layout_db_page_ten():
    page = read_pdf_page("db_silson_2101", 10)
    text = " ".join(page.text.split())

    assert "가입 후 1년간 보장 제외 질병입원특약" not in text
    assert "가입 후 90일간 보장 제외" in text


# iM 가계대출 7쪽에서 XY-cut이 ❷ 제목을 해당 예시 앞으로 옮기는지 확인
def test_layout_im_page_seven():
    page = read_pdf_page("im_household_2025", 7)

    assert page.reading_order == "xy_cut"
    assert page.text.index("❷") < page.text.index("(예시)")

# 실손 29쪽의 2번 설명 두 줄이 합쳐지고 7개 지급률이 순서대로 연결되는지 확인
def test_law_numbered_score_rows():
    page = read_pdf_page("law_silson_std", 29, directory="bundled")
    rows = [line for line in page.text.splitlines() if line.startswith("장해의 분류:")]

    assert [row.rpartition("지급률: ")[2] for row in rows] == ["80", "45", "25", "15", "5", "10", "10"]
    assert rows[0] == "장해의 분류: 1) 두 귀의 청력을 완전히 잃었을 때, 지급률: 80"
    assert rows[1].endswith("청력에 심한 장해를 남긴 때, 지급률: 45")


# 실손 30쪽에서 번호 없이 각 점수와 설명을 묶고 병합된 항목명과 0점을 보존하는지 확인
def test_law_unnumbered_score_rows():
    page = read_pdf_page("law_silson_std", 30, directory="bundled")
    rows = [line for line in page.text.splitlines() if line.startswith("항목: ")]

    assert [row.rpartition("점수: ")[2] for row in rows] == ["14", "10", "4", "6", "4", "2", "0", "20", "12", "8"]
    assert rows[0] == "항목: 검사 소견, 내용: 양측 전정기능 소실, 점수: 14"
    assert all(row.startswith("항목: 기능 장해 소견, 내용: ") for row in rows[-3:])
    assert "러지는 경우, 점수: 20" in rows[-3]
    assert "균형을 잡으려 멈추어야 하는 경우, 점수: 12" in rows[-2]
    assert "중앙에서 60cm 이상 벗어나는 경우, 점수: 8" in rows[-1]


# 하나카드 1쪽에서 신설 항과 번호가 밀린 항을 대응시키고 비고는 한 번만 연결하는지 확인
def test_hana_revision_renumbering():
    page = read_pdf_page("hanacard_diff_2016", 1)
    rows = page.text.splitlines()
    addition = next(row for row in rows if "현행: <항 신설>" in row)

    assert "개정(안): ② 카드사는" in addition and "비고: - 판매가 중단된" in addition
    assert any("현행: ② <생략>, 개정(안): ③ <현행 제2항과 같음>" in row for row in rows)
    assert page.text.count("비고:") == 1


# 하나카드 6쪽에서 개정안에만 있는 이전 쪽 이어지는 문단이 독립 행으로 남는지 확인
def test_hana_revision_continuation():
    page = read_pdf_page("hanacard_diff_2016", 6)
    rows = page.text.splitlines()

    assert "개정(안): 이 현저히 어려운 경우" in rows
    assert any(row.startswith("개정(안): ② 회원은") and "현행:" not in row for row in rows)
    assert any("①~③ <생략>, 개정(안): ① ~③ <현행과 동일>" in row for row in rows)


# 세 재추출기가 모두 1부터 시작하는 원래 쪽 번호로 해당 쪽의 텍스트만 반환하는지 확인
@pytest.mark.parametrize(("extractor", "extract"), PDF_PAGE_REPARSERS, ids=[name for name, _ in PDF_PAGE_REPARSERS])
def test_extract_pdf_page(tmp_path, extractor, extract):
    pdf_path = tmp_path / "pages.pdf"
    with pymupdf.open() as pdf:
        pdf.new_page().insert_text((72, 72), "First page")
        pdf.new_page().insert_text((72, 72), "Second page")
        pdf.save(pdf_path)

    assert extract(pdf_path, 2).strip() == "Second page"
