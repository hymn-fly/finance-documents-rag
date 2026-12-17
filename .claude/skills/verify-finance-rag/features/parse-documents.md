# Parse documents

`run_parse_documents.py` reads `data/documents.csv`, parses each listed file with the parser for its format, judges each page's text quality, recovers weak pages, and chunks the result. It writes the parsed text, three report CSVs, and `chunks.jsonl`.

## Sub-features

- `parse-format` parses PDF (layout parser with table sentences), HTML, XML, TXT, and HWP/HWPX with the right parser.
- `parse-judge` gives every page a verdict and reasons, and gives the document a verdict.
- `parse-chunk` writes chunks with stable `chunk_id`s (`<doc_id>#<section>#<n>`), with repeated headers, footers, and page-number lines removed.
- `parse-only` limits a run to the listed doc IDs.
- `parse-output` writes the chunks to a custom path with `--output PATH`.
- `parse-skip` logs `[SKIP]` for a listed document whose file is missing and keeps going.

## How to get to it (user POV)

- `uv run python backend/run_parse_documents.py [--only DOC_ID ...] [--output PATH]`

## Driving it with verify.sh

Preconditions:

- The sandbox was created with `$S up <RUN_ID>`, and the doctor reports OK.

- **Mixed formats.** Run `$S run <RUN_ID> parse -- python backend/run_parse_documents.py --only fss_case_001 hanacard_std_2017 law_fcpa_xml`. The exit code is `0`. stdout has one `[JUDGE] <doc_id>: <verdict>` line and one `[OK  ] <doc_id> / <parser>` line per document, and ends with `[JUDGE SUMMARY] 3 documents: pass=...`.
- **Outputs written.** Run `ls $SB/data/parsed`. It lists `<doc_id>_<parser>.txt` for each succeeded document plus `parse_summary.csv`, `parse_report.csv`, and `parse_page_report.csv`. Pages in each `.txt` are separated by `----- page break -----`.
- **Chunks.** Run `grep -c '"doc_id": "fss_case_001"' $SB/data/chunks/chunks.jsonl`. The count equals the chunk count on that document's `[OK  ]` line.
- **Page verdicts.** Run `grep '^hanacard_std_2017,' $SB/data/parsed/parse_page_report.csv | cut -d, -f3,5,6 | head`. Each row shows the page number, the verdict (`pass`/`reparse`/`ocr`/`fail`/`llm`), and the reasons.
- **Custom output.** Run `$S run <RUN_ID> parse-out -- python backend/run_parse_documents.py --only fss_case_001 --output data/chunks/alt.jsonl`. stdout prints the path ending in `data/chunks/alt.jsonl`, and the file exists in `$SB`.
- **Missing file.** Run `$S run <RUN_ID> parse-skip -- python backend/run_parse_documents.py --only degraded_kbstar_deposit_2021`. stdout shows `[SKIP] degraded_kbstar_deposit_2021: file not found`, and the exit code is `0`.
- **Proof.** Copy `parse_report.csv`, `parse_page_report.csv`, and the `grep` output for the chunks you claim into `.verify-evidence/<RUN_ID>/`.

## Gotchas

- Each run **replaces** `parse_report.csv`, `parse_page_report.csv`, `parse_summary.csv`, and the chunks file with the selected documents only. That is why runs must stay in the sandbox.
- `degraded_*` rows in `documents.csv` have no file in `data/raw` (they are local derivatives that are not distributed), so they always log `[SKIP]`.
- `law_silson_std_pdf` has 492 pages and dominates full-corpus runs. Leave it out unless the change targets it.
- Parsed `.txt` files are written only for documents that succeeded. A `fail` document has a `[FAIL]` line and a report row but no `.txt` file.
