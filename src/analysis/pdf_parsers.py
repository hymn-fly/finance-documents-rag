from parsing.parsers import (
    parse_pdf_with_pdfplumber,
    parse_pdf_with_pymupdf,
    parse_pdf_with_pypdf,
)

PDF_PARSERS = {
    "pdfplumber": parse_pdf_with_pdfplumber,
    "pymupdf": parse_pdf_with_pymupdf,
    "pypdf": parse_pdf_with_pypdf,
}
