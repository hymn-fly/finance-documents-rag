# Search and evaluate retrieval

A user searches the indexed chunks with a Korean query (dense BGE-M3 search over Qdrant). They score retrieval against a golden question set and get per-question ranks, MRR, and Recall@5.

## Sub-features

- `search-adhoc` returns the top-k chunks with their scores for a free-text query.
- `eval-golden` prints each question's rank for its gold chunks, RR, Recall@5, and a preview of the top 5 hits (`*` marks a gold hit), then ends with two `[SUMMARY]` lines.
- `eval-guard` stops with `ValueError: Gold chunk ids not found in <collection>` when a gold chunk is not indexed.
- `eval-options` sets the question file, collection, and depth with `--golden-path`, `--collection`, and `--top-k`.

## How to get to it (user POV)

- `uv run python src/run_evaluate_retrieval.py [--golden-path PATH] [--collection NAME] [--top-k K]`. The default golden file is `data/golden/student_q.jsonl`.
- Ad hoc search from Python with `retrieval.dense_search.search_chunks_by_query(query, top_k=...)`.

## Driving it with verify.sh

Preconditions:

- `$S doctor <RUN_ID> --online` reports that the token was accepted.
- The sandbox has an index, either from `$S up <RUN_ID> --with-index` (the user's current index) or from an index drive.

- **Ad hoc search.** Run `$S run <RUN_ID> search -- python -c "from retrieval.dense_search import search_chunks_by_query as s; [print(round(h.score,3), h.payload.chunk_id) for h in s('리볼빙 수수료', top_k=5)]"`. It prints 5 lines of `score chunk_id`, with `hanacard_std_2017#...` among them when that document is indexed.
- **Golden evaluation.** Run `$S run <RUN_ID> eval -- python src/run_evaluate_retrieval.py --golden-path data/golden/student_q.jsonl --top-k 10`. The exit code is `0`. stdout has one block per question and ends with `[SUMMARY] MRR: x.xxxx | Recall@5: x.xxxx`.
- **Guard.** Run the evaluation against a sandbox index that does not contain the gold documents, such as a fresh sandbox where only `fss_case_001` was indexed. It exits non-zero and stderr shows `Gold chunk ids not found in finance_chunks_bge_m3: ...`.
- **Before/after.** For a retrieval or chunking change, run the golden evaluation in two sandboxes with the same inputs (old code and new code) and record both `[SUMMARY]` lines.
- **Proof.** The `eval.stdout` and `eval.cmd` files, plus the summary lines.

## Gotchas

- Gold `chunk_id`s are tied to the chunking output. After a chunking change, the old IDs may no longer exist and the guard fires. That shows the golden set needs updating. It is not a retrieval regression.
- According to its commit history, `data/golden/seed_golden.jsonl` still needs `gold_chunk_ids` filled in. Expect the guard or zero scores there until that is done.
- Every question makes one Cloudflare embedding call, so the 401 token problem described in [Index chunks](./index-chunks.md) also blocks this feature.
- `--with-index` copies the user's index as it is now. A result from that copy describes their last indexing run, not code edited since then.
