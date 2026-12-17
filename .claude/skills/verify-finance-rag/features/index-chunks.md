# Index chunks

`run_index_chunks.py` embeds chunks with BGE-M3 on Cloudflare Workers AI and upserts them into a local Qdrant collection. For each document in the chunks file, it replaces that document's previous points. `--delete-doc` removes documents.

## Sub-features

- `index-embed-upsert` embeds the selected chunks, creates the collection and payload indexes when missing, and prints `[INDEX] <collection>: N chunks from D documents, P points total`.
- `index-replace-doc` deletes a document's old points before upserting, so re-indexing does not duplicate them.
- `index-exclude-duplicates` skips `kakao_deposit_2026_txt` and `law_silson_std_hwp`.
- `index-only` limits a run to the listed doc IDs, and `--collection NAME` targets another collection.
- `index-delete` removes listed doc IDs and exits (`[DELETE] ...`).
- `index-empty` prints `[SKIP] no chunks to index` when nothing is selected.

## How to get to it (user POV)

- `uv run python backend/run_index_chunks.py [--chunks-path PATH] [--collection NAME] [--only DOC_ID ...]`
- `uv run python backend/run_index_chunks.py --delete-doc DOC_ID ...`

## Driving it with verify.sh

Preconditions:

- `$S doctor <RUN_ID> --online` reports that the token was accepted.
- The sandbox has chunks, either from a parse drive or from `$S up <RUN_ID> --with-chunks`.

- **First index.** Run `$S run <RUN_ID> index -- python backend/run_index_chunks.py --only fss_case_001`. The exit code is `0`, and stdout shows `[INDEX] finance_chunks_bge_m3: 20 chunks from 1 documents, 20 points total` (the count matches the chunk count from parsing).
- **Re-index replaces.** Run the same command again with the label `index-again`. `points total` stays the same and does not double.
- **Excluded duplicate.** Run `$S run <RUN_ID> index-excluded -- python backend/run_index_chunks.py --only law_silson_std_hwp`. stdout shows `[SKIP] no chunks to index`.
- **Delete.** Run `$S run <RUN_ID> index-delete -- python backend/run_index_chunks.py --delete-doc fss_case_001`. stdout shows `[DELETE] finance_chunks_bge_m3: fss_case_001`.
- **Second view.** Run `$S run <RUN_ID> count -- python -c "from retrieval.dense_search import get_local_qdrant_client as c; print(c().count('finance_chunks_bge_m3').count)"`. This shows the point count after each step.
- **Proof.** The `.stdout` files from each step, plus the `count` output.

## Gotchas

- At the time of writing, the token in the repo `.env` returned `401 Unauthorized`. Run `doctor --online` first. When it fails, report this feature as blocked and do not mock the embedding.
- Embedding runs before any Qdrant writes, so a failed API call leaves the collection as it was.
- Local Qdrant takes a file lock. Run only one index, search, or evaluate command per sandbox at a time.
- Indexing the full corpus sends thousands of chunks to Cloudflare. Use `--only` unless the full corpus is the point.
