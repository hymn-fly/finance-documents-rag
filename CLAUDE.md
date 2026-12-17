# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

Coding conventions (naming, blank-line blocks, single responsibility, schemas, CHANGELOG entries, test style) live in AGENTS.md and apply here:

@AGENTS.md

## Commands

```bash
uv sync                                   # install deps (incl. dev group: pytest)
uv run pytest                             # all tests
uv run pytest tests/test_chunking.py::test_name   # single test
uv run pytest -k judge_page               # by keyword

# Pipeline (run in order)
uv run python src/run_parse_documents.py [--only DOC_ID ...] [--output PATH]     # → data/parsed/, data/chunks/chunks.jsonl
uv run python src/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...] [--delete-doc DOC_ID ...]  # → data/index/qdrant
uv run python src/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k K] [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-candidate-k N]

uv run python src/graph/parse_graph.py    # render parse_graph.png
```

Indexing and evaluation need `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_API_TOKEN` in `.env` (BGE-M3 embeddings via Cloudflare Workers AI). No linter is configured.

## Architecture

RAG pipeline over heterogeneous Korean finance documents (PDF, HWP/HWPX, HTML, XML, TXT): parse → per-page quality judgement → recovery → chunk → embed → Qdrant (local, `data/index/qdrant`, default collection `finance_chunks_bge_m3`) → retrieval evaluation against `data/golden/*.jsonl`.

**Imports**: `src/` is the import root (`pythonpath = ["src"]` in pytest; scripts run as `python src/...`). Import as `from parsing.x import ...`, `from schemas import ...` — never `from src.`.

**Schemas**: shared models (`DocumentRecord`, `ParseResult`, `Chunk`, `DocReport`, `PageReport`, `PageVerdict`, `PageExtractor`) are in `src/schemas.py`; each package (`parsing/`, `graph/`, `index/`, `evaluation/`) has its own `schemas.py` for package-local contracts.

**Ingestion graph** (`src/graph/parse_graph.py`, `build_document_parse_graph()`): a LangGraph run once per document. State is `DocumentParseGraphState` (TypedDict) with per-page `PageExtraction` entries merged by a reducer (`merge_page_extractions` in `graph/schemas.py`).
- `parse_default`: PDFs use the layout parser (PyMuPDF block bboxes/order + pdfplumber text per bbox + pdfplumber `find_tables()` converted to header:value row sentences, see `parsing/pdf_tables.py`); other formats use `run_non_pdf_parser`.
- `judge_default`: `parsing/parse_judgement.py` assigns each page `pass` / `reparse` / `ocr` / `fail` from text-quality metrics (`parsing/text_quality.py`: whitespace/Hangul/broken-char/single-syllable ratios) and image presence. Non-PDF pages can't be recovered → `reparse`/`ocr` become `fail`.
- `reparse_pages` (tries `PDF_PAGE_REPARSERS` in order: pdfplumber_layout → pymupdf → pypdf) and `ocr_pages` run in parallel, joined by deferred `merge_recovery_results`. Recovered text that passes judgement → `pass`, otherwise → `llm`.
- `ocr_pages` does not run OCR; it reads `data/ocr_cache/{doc_id}.json`, valid only if its `source_sha256` matches the source file.
- `llm_fallback`: `parsing/llm_page_extraction.py` is currently a stub (returns `None`, logs `[LLM NEEDED]`).
- `chunk` if any page passed (failed pages stay as empty text so physical page numbers are preserved), else `fail`.

**Chunking** (`parsing/chunking.py`): also cleans repeated headers/footers and page-number lines (detected via consistent printed-vs-physical page offset) before splitting.

**Outputs**: `run_parse_documents.py` reads `data/documents.csv` and writes parsed text plus `parse_report`/`page_report` CSVs to `data/parsed/`. `src/analysis/` holds one-off parser-comparison/stat scripts, not part of the pipeline.

`doc/` contains the todo list, architecture review, and problem-solving history (Korean); `CHANGELOG.md` records past fixes with verification details — check it before reworking parsing/table/chunking heuristics.
