---
name: verify-finance-rag
description: Drive the finance-documents-rag pipeline (CLI batch scripts: parse → index → search/evaluate over Korean finance documents) in a disposable sandbox and capture proof that a change works end to end. Use after changing parsing, judgement, recovery, chunking, indexing, retrieval, or evaluation code, or whenever you need to show real pipeline output instead of only pytest results.
---

# Verify finance-documents-rag

The user surface is four CLI scripts run with `uv run python backend/<script>.py`. Each one is a short batch job, so nothing stays running. The risk is the user's data instead. Every script writes to fixed paths under `data/` (`data/parsed/*.csv`, `data/chunks/chunks.jsonl`, `data/index/qdrant`). Local Qdrant also allows only one process at a time. **Never run the pipeline scripts in the repo root to verify something.** Run them through `verify.sh`, which runs them in a sandbox.

All paths in the code come from `__file__`, so a copy of `backend/` placed in another folder reads and writes that folder's `data/`. `verify.sh up` builds that folder:

- `backend/` is copied from the working tree, including uncommitted edits. Local logs and Python caches are excluded.
- `data/raw`, `data/bundled`, `data/ocr_cache`, `data/golden`, `data/documents.csv`, and `.env` are symlinked from the repo. Treat them as read-only.
- `data/parsed`, `data/chunks`, and `data/index` start empty and belong to the sandbox.

Paths:

- Sandbox: `${TMPDIR:-/tmp}/finance-rag-verify/<RUN_ID>/` (deleted by `down`)
- Evidence: `<repo>/.verify-evidence/<RUN_ID>/` (kept by `down`, gitignored)

Helper: `.claude/skills/verify-finance-rag/verify.sh` (executable). Run it from the repo root as shown below. Choose a fresh `RUN_ID` for each verification, such as `chunk-fix-1`. Two runs with different IDs can work side by side.

## Launch

```bash
S=.claude/skills/verify-finance-rag/verify.sh
$S up <RUN_ID>                       # parse-first runs: empty outputs
$S up <RUN_ID> --with-chunks         # also copy repo chunks.jsonl (index without re-parsing)
$S up <RUN_ID> --with-index          # also copy repo data/index/qdrant (search/evaluate against the current index)
```

The sandbox is ready when the helper prints `[verify] READY sandbox=... evidence=...`. Run `uv sync` once in the repo first if the doctor reports missing deps. There are no migrations, seeds, or servers. The pipeline's starting data is `data/raw` plus `data/documents.csv`.

If you edit `backend/` after `up`, the sandbox still holds the old code. Run `down` and then `up` again before you drive.

## Doctor

```bash
$S doctor <RUN_ID>            # offline: marker, backend freshness, uv deps, inputs, .env keys present, sandbox outputs
$S doctor <RUN_ID> --online   # plus one bge-m3 embedding call to prove the Cloudflare token works
```

Run the doctor first and again whenever something looks wrong. The check passes when the output ends with `[verify] doctor OK`. A `warn sandbox backend differs` line means you are about to test stale code. Run `--online` before any index, search, or evaluate drive, because offline checks only test that the keys are present, not that they are valid.

## Drive

Every drive goes through `run`, which runs the command inside the sandbox using the repo's uv environment. It saves `<LABEL>.cmd`, `.stdout`, `.stderr`, and `.exit` to the evidence folder and returns the command's exit code:

```bash
$S run <RUN_ID> <LABEL> -- python backend/run_parse_documents.py --only fss_case_001 knia_3500_scan
$S run <RUN_ID> <LABEL> -- python backend/run_index_chunks.py --only fss_case_001
$S run <RUN_ID> <LABEL> -- python backend/run_evaluate_retrieval.py --golden-path data/golden/seed_golden.jsonl --top-k 10
$S run <RUN_ID> <LABEL> -- env PYTHONPATH=backend python -c "from retrieval.dense_search import search_chunks_by_query as s; [print(round(h.score,3), h.payload.chunk_id) for h in s('리볼빙 수수료', top_k=5)]"
```

Use `--only DOC_ID ...` to keep parse and index runs small. Full-corpus parsing has 51 documents, and the 492-page `law_silson_std_pdf` dominates the run time. Doc IDs come from the first column of `data/documents.csv`. The feature recipes are in [`features/README.md`](features/README.md). Read the matching feature file before you drive.

## Evidence

Inspect the outputs inside the sandbox (`$SB=${TMPDIR:-/tmp}/finance-rag-verify/<RUN_ID>`). Copy what proves the claim into the evidence folder **before** `down`:

```bash
E=.verify-evidence/<RUN_ID>; SB="${TMPDIR:-/tmp}/finance-rag-verify/<RUN_ID>"
cp "$SB"/data/parsed/parse_report.csv "$SB"/data/parsed/parse_page_report.csv "$E"/
grep '"doc_id": "fss_case_001"' "$SB"/data/chunks/chunks.jsonl > "$E"/fss_case_001.chunks.jsonl
```

Proof standards:

- Drive the real scripts through their CLI flags. Do not call internal functions, change node state by hand, or import a single parser in place of a pipeline run. The one exception is ad hoc search, which has no CLI and uses `retrieval.dense_search.search_chunks_by_query`, the same function the evaluator calls.
- Capture both the action and the result: the `.cmd` and `.stdout` files written by `run`, plus the output files the run wrote, such as report CSV rows, chunk lines, Qdrant point counts, and per-question ranks.
- Check side effects as well as the logs. For a parsing change, show the changed rows in `parse_page_report.csv` (verdict, extractor, attempted_extractors) or in the chunk text, not just `[OK  ]` lines.
- When a change should move a metric, record the before and after values from two runs with different RUN_IDs (old code and new code) and the same inputs.
- Show that the repo's own outputs stayed the same: compare `md5 -q data/parsed/parse_report.csv data/chunks/chunks.jsonl` before and after.
- Index, search, and evaluate make real Cloudflare Workers AI calls. Nothing is mocked, and no dry-run mode exists.

## Cleanup

```bash
$S down <RUN_ID>
```

`down` deletes only the sandbox folder, and only if it contains the `.verify-sandbox` marker written by `up`. It does not touch the evidence folder or anything symlinked from the repo. There are no background processes to kill. If a drive hangs, interrupt only the command you started. Run `down` after every failed attempt as well. Delete `.verify-evidence/<RUN_ID>` yourself only when the user no longer needs it.

## Helpers

`verify.sh` subcommands (`verify.sh` with no arguments prints usage):

| Command | Effect |
| --- | --- |
| `up RUN_ID [--with-chunks] [--with-index]` | Creates the sandbox and writes `sandbox.txt` (git HEAD, number of uncommitted files) to the evidence folder |
| `doctor RUN_ID [--online]` | Read-only health check. Exits non-zero if a check fails |
| `run RUN_ID LABEL -- CMD...` | Runs CMD in the sandbox with `uv run --project <repo>` and records cmd/stdout/stderr/exit |
| `down RUN_ID` | Deletes the sandbox and keeps the evidence |
