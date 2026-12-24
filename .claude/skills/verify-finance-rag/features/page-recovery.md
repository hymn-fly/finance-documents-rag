# Page recovery

During parsing, pages judged `reparse` or `ocr` go through recovery. Reparse tries other PDF extractors in order, and OCR reads a cached OCR result. Recovered pages that pass judgement count as usable. The rest go to an LLM fallback, which reads the page image with an OpenAI model. Pages that still do not pass end up `fail`.

## Sub-features

- `recover-ocr-cache` takes the text of image-only PDF pages from `data/ocr_cache/<doc_id>.json` when its `source_sha256` matches the source file.
- `recover-reparse` tries `pdfplumber_layout`, then `pymupdf`, then `pypdf` on `reparse` pages.
- `recover-llm` logs `[LLM NEEDED]` for pages no extractor could recover, then sends each page image to OpenAI (`OPENAI_API_KEY` needed, small cost per page).
- `recover-page-numbers` keeps failed pages as empty text so physical page numbers stay correct.
- `recover-non-pdf` turns `reparse`/`ocr` into `fail` for formats other than PDF.

## How to get to it (user POV)

- Recovery runs inside `uv run python backend/run_parse_documents.py`. It has no separate command. The results appear in `parse_report.csv` and `parse_page_report.csv`.

## Driving it with verify.sh

Preconditions:

- The sandbox was created with `$S up <RUN_ID>`, and the doctor reports OK.
- `data/raw/knia_3500_scan.pdf` and `data/ocr_cache/knia_3500_scan.json` exist.

- **OCR cache.** Run `$S run <RUN_ID> recover -- python backend/run_parse_documents.py --only knia_3500_scan`. stdout shows `[JUDGE] knia_3500_scan: pass` and `[OK  ] ... 9 chunks` (at the time of writing).
- **Document report.** Run `grep '^knia_3500_scan,' $SB/data/parsed/parse_report.csv`. `ocr_page_count` is `8`, `ocr_pages` is `[1, 2, ..., 8]`, and `fail_page_count` is `0`.
- **Page report.** Run `grep '^knia_3500_scan,' $SB/data/parsed/parse_page_report.csv | head -2`. Each row has the reason `텍스트 부족 (0자) 및 이미지 있음` (not enough text, 0 characters, and the page has an image), extractor `ocr_cache`, attempted extractors `["pymupdf_layout_pdfplumber_text", "ocr_cache"]`, and final verdict `pass`.
- **Recovered text.** Run `head -c 300 $SB/data/parsed/knia_3500_scan_*.txt`. The Korean text matches the cache, not an empty page.
- **Reparse / LLM.** To exercise reparse or the LLM fallback, parse `hana_credit_terms_2009` (pages 2-6 go to the LLM), or find a document whose page report has `reparse` or `llm` rows (`grep -E ',(reparse|llm),' data/parsed/parse_page_report.csv | cut -d, -f1 | sort -u` reads the user's last report and writes nothing). Parse it in the sandbox and check its `attempted_extractors` and `[LLM NEEDED]` lines in stdout or stderr.
- **Proof.** Copy the `knia_3500_scan` rows of both CSVs into `.verify-evidence/<RUN_ID>/`.

## Gotchas

- The OCR cache counts only when `source_sha256` matches. If the raw PDF is replaced, OCR recovery silently stops: the pages become `llm` and then `fail`. Report that as a failure. Do not edit the cache to make it pass.
- `degraded_hana_mortgage_2025` and `degraded_kbstar_deposit_2021` have cache files but no raw PDF, so they log `[SKIP]`. They cannot prove recovery.
- LLM text can differ slightly between runs, so chunk text and counts on those pages may change. A failed request appears as `llm: <error>` in `page_reasons`.
