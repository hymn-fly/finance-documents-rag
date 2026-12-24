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
uv run python backend/run_parse_documents.py [--only DOC_ID ...] [--output PATH]     # → data/parsed/, data/chunks/chunks.jsonl
uv run python backend/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...] [--delete-doc DOC_ID ...]  # → data/index/qdrant
uv run python backend/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k K] [--retriever {dense,bm25,hybrid}] [--rerank] [--rerank-provider {local,cloudflare} ...] [--rerank-candidate-k N] [--self-query] [--query-mode {original,rewritten,both} ...] [--extract-parameters] [--generate-answers] [--output PATH]  # → data/eval/retrieval_{golden file stem}_{YYYYMMDD_HHMMSS}.json
uv run python backend/run_evaluate_calculation.py [--only QUESTION_ID ...] [--runs N] [--workers N] [--golden-path PATH] [--output PATH]  # whole agent on calc_golden.jsonl → data/eval/calculation_*.jsonl
uv run python backend/run_answer_question.py "<question>" [--as-of YYYY-MM-DD]   # answer one question

uv run python backend/graph/parse_graph.py    # render parse_graph.png
uv run uvicorn run_answer_api:app --app-dir backend --workers 1   # answer API on :8000 (POST /api, /api/stream)

# Chat UI (frontend/, pnpm); dev server proxies /api to :8000
cd frontend && pnpm install && pnpm dev   # :5173
cd frontend && pnpm test                  # vitest
cd frontend && pnpm build                 # tsc + vite build
```

Indexing and evaluation need `CLOUDFLARE_ACCOUNT_ID` / `CLOUDFLARE_API_TOKEN` in `.env` (BGE-M3 embeddings via Cloudflare Workers AI). The agent also needs `OPENAI_API_KEY` (without it a deterministic fake model runs). `--golden-path` defaults to `student_q.jsonl` (3 questions); pass `data/golden/seed_golden.jsonl` for the 40-question set. No linter is configured.

## Architecture

RAG pipeline over heterogeneous Korean finance documents (PDF, HWP/HWPX, HTML, XML, TXT): parse → per-page quality judgement → recovery → chunk → embed → Qdrant (local, `data/index/qdrant`, default collection `finance_chunks_bge_m3`) → retrieval evaluation against `data/golden/*.jsonl`.

**Imports**: `backend/` is the import root (`pythonpath = ["backend"]` in pytest; scripts run as `python backend/...`). Import as `from parsing.x import ...`, `from schemas import ...` — never `from backend.`.

**Schemas**: shared models (`DocumentRecord`, `ParseResult`, `Chunk`, `DocReport`, `PageReport`, `PageVerdict`, `PageExtractor`) are in `backend/schemas.py`; each package (`parsing/`, `graph/`, `index/`, `evaluation/`) has its own `schemas.py` for package-local contracts.

**Ingestion graph** (`backend/graph/parse_graph.py`, `build_document_parse_graph()`): a LangGraph run once per document. State is `DocumentParseGraphState` (TypedDict) with per-page `PageExtraction` entries merged by a reducer (`merge_page_extractions` in `graph/schemas.py`).
- `parse_default`: PDFs use the layout parser (PyMuPDF block bboxes/order + pdfplumber text per bbox + pdfplumber `find_tables()` converted to header:value row sentences, see `parsing/pdf_tables.py`); other formats use `run_non_pdf_parser`.
- `judge_default`: `parsing/parse_judgement.py` assigns each page `pass` / `reparse` / `ocr` / `fail` from text-quality metrics (`parsing/text_quality.py`: whitespace/Hangul/broken-char/single-syllable ratios) and image presence. Non-PDF pages can't be recovered → `reparse`/`ocr` become `fail`.
- `reparse_pages` (tries `PDF_PAGE_REPARSERS` in order: pdfplumber_layout → pymupdf → pypdf) and `ocr_pages` run in parallel, joined by deferred `merge_recovery_results`. Recovered text that passes judgement → `pass`, otherwise → `llm`.
- `ocr_pages` does not run OCR; it reads `data/ocr_cache/{doc_id}.json`, valid only if its `source_sha256` matches the source file.
- `llm_fallback`: `parsing/llm_page_extraction.py` sends each page as a 200 dpi image to an OpenAI model (`settings.openai_page_extraction_model`, default `gpt-6-luna`; needs `OPENAI_API_KEY`). A failed request or text that fails judgement → `fail`. Results are not cached, so every parse run calls the API again.
- `chunk` if any page passed (failed pages stay as empty text so physical page numbers are preserved), else `fail`.

**Answer graph** (`backend/agent/agent_graph.py`, `answer_customer_question()`): preprocess → selfquery → retrieve → grade, then calc → answer, or bump_retry → rewrite → retrieve (at most `settings.max_retries`), or abstain. State is `AgentState` in `agent/schemas.py`; `notices` and `trace` merge by reducer, so nodes return only new entries.
- Personal information is masked in `answer_customer_question()` before the graph starts, because LangSmith records the graph input. Never put the raw question in the state.
- The first search uses only the question; a retry adds an LLM rewrite (ADR-005). `retrieval/agent_retrieval.py` relaxes filters that match nothing and keeps the version in force on the reference date. `RERANK_PROVIDER` picks the reranker: `local` (bge-reranker-v2-m3, default) or `cloudflare` (bge-reranker-base on Workers AI).
- `add_split_table_neighbors()` runs after reranking: when a page break cut one table into two chunks (`seq` ± 1), it puts the other piece next to the retrieved one (at most 4), so grading, calculation and answer share the same evidence and `[n]` numbers.
- calc: the LLM splits the question into cases (`CalculationPlan`, one per value asked for, at most `calculation.max_cases` in `policy.yaml`). Each case reads its parameters twice in parallel, from the question alone and from the evidence; the question wins, and missing document values are asked for once more. Amounts and periods are never read with the evidence in view. The JSON schemas come from the calculator's signature and `calculation/calc_specs.yaml` (`document_fallback`, `document_only`, `required_when`). When the evidence mixes 실손 generations, code keeps the one the case is about. `calculation/financial_calculators.py` does the arithmetic and rejects bad units through `validate_call`. `calculation/` must not import from `agent/`.
- The state, API and logs hold `calculations`, one `CalculationOutcome` per case with its `case_label`; a failed case keeps its reason and does not affect the others.
- Both `LLM_MODEL_MAIN` and `LLM_MODEL_SMALL` default to `openai:gpt-6-luna` on the Responses API with `OPENAI_REASONING_EFFORT=low` (set it empty for a non-reasoning model). Streamed `json_schema` output rejects a `$ref` next to a description, so nested schemas use `method="function_calling"`.
- Customer-facing messages live in `agent/policy.yaml`, loaded into `AgentPolicy`.
- `stream_customer_answer()` subscribes to LangGraph `updates` (→ `AnswerProgress` per node, with the node's `state_update` excluded from JSON), `messages` (→ `AnswerToken`, only from the `answer` node) and `values` (→ final `CustomerAnswer`, the canonical text).

**Answer API** (`backend/run_answer_api.py`): `POST /api` and `POST /api/stream` (SSE: `progress` → `token`… → `answer`, or `error`). A middleware sets `X-Request-ID`; both endpoints go through `api_log.answer_logging.stream_customer_answer_with_request_log()`, which writes `request`/`step`/`answer`/`error` lines to `backend/logs/YYYY-MM-DD.jsonl` (gitignored). The request line holds the masked question only; a failed log write never stops the answer.

**Frontend** (`frontend/src/`): `api/` (types mirroring the backend schemas, SSE reader, `streamCustomerAnswer`), `chat/` (turn reducer, progress, answer text with citation buttons, question form with reference date, example questions), `evidence/` (clause panel, highlighter colors), `calculation/` (one card per calculated case), `developer/` (folded "처리 과정" panel), `styles/`. Each question is independent and kept in memory only.

**Chunking** (`parsing/chunking.py`): also cleans repeated headers/footers and page-number lines (detected via consistent printed-vs-physical page offset) before splitting. In 표준약관 files, which hold several terms, each chunk gets the `section_title` in force where it starts (`□ 실손의료보험 특별약관1…`, `<배상책임보험>`). It is prefixed to the text for embedding, BM25 and reranking (`index/search_text.py`) and shown in the evidence header; `text` and `chunk_id` do not change.

**Outputs**: `run_parse_documents.py` reads `data/documents.csv` and writes parsed text plus `parse_report`/`page_report` CSVs to `data/parsed/`. `backend/analysis/` holds one-off parser-comparison/stat scripts, not part of the pipeline.

`doc/` contains the todo list, architecture review, and problem-solving history (Korean); 
