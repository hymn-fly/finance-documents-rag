# finance-documents-rag verification map

This folder is the maintained source for verifying the pipeline's user-facing behavior. Read this index first, then follow the matching feature file as the recipe.

## Baseline preconditions

- Run `uv sync` in the repo. The source documents are in `data/raw/`, which is gitignored, so it must be filled locally.
- Create a fresh sandbox with `S=.claude/skills/verify-finance-rag/verify.sh; $S up <RUN_ID>` and set `SB="${TMPDIR:-/tmp}/finance-rag-verify/<RUN_ID>"`.
- `$S doctor <RUN_ID>` ends with `doctor OK`. Before any feature that embeds text, `$S doctor <RUN_ID> --online` reports `Cloudflare bge-m3 accepted the token`.
- Never run the pipeline scripts in the repo root, and never point them at `data/index/qdrant` in the repo.

## Driving conventions

- Every command runs as `$S run <RUN_ID> <LABEL> -- python ...` from the repo root. Use a separate label for each step.
- Keep runs small with `--only DOC_ID ...`. These doc IDs are fast and cover the main paths: `fss_case_001` (HTML), `knia_3500_scan` (scanned PDF recovered from the OCR cache), `hanacard_std_2017` (text PDF with tables), and `law_fcpa_xml` (XML law).
- Read the outputs from `$SB/data/...`. Never read them from `data/...` in the repo while you verify.

## Proof and skip reporting

- CLI proof is the `.cmd`, `.stdout`, `.stderr`, and `.exit` files that `run` writes, plus the output rows the claim depends on, copied into `.verify-evidence/<RUN_ID>/` before `down`.
- Name the feature ID and the doc IDs with every artifact.
- If a precondition is missing (such as a missing raw file or a rejected Cloudflare token), report the command you tried and the reason. Do not substitute another document or path and call the feature verified.

## Feature entry contract

Each feature file starts with an H1 and one paragraph, followed by exactly four H2s in this order: `Sub-features`, `How to get to it (user POV)`, `Driving it with verify.sh`, and `Gotchas`.

## Features

- [Parse documents](./parse-documents.md): parsing by format, page judgement, chunking, and the report CSVs.
- [Page recovery](./page-recovery.md): reparse fallbacks, OCR-cache recovery, the LLM fallback, and failed pages.
- [Index chunks](./index-chunks.md): embedding, per-document replacement, excluded duplicates, and `--delete-doc`.
- [Search and evaluate retrieval](./evaluate-retrieval.md): ad hoc dense search and golden-set MRR/Recall@5.
- [Render the parse graph](./render-parse-graph.md): the LangGraph diagram PNG.
