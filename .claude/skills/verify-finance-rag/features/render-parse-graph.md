# Render the parse graph

`backend/graph/parse_graph.py` renders the ingestion LangGraph (`parse_default` → `judge_default` → recovery → `chunk`/`fail`) as a PNG, so a user can check the node wiring after changing the graph.

## Sub-features

- `graph-render` writes `parse_graph.png` to the current folder and prints `Saved graph image to <absolute path>`.

## How to get to it (user POV)

- `PYTHONPATH=backend uv run python -m graph.parse_graph`

## Driving it with verify.sh

Preconditions:

- The sandbox was created with `$S up <RUN_ID>`.

- **Render.** Run `$S run <RUN_ID> graph -- env PYTHONPATH=backend python -m graph.parse_graph`. The exit code is `0`, and stdout shows `Saved graph image to $SB/parse_graph.png`.
- **Proof.** Copy `$SB/parse_graph.png` to `.verify-evidence/<RUN_ID>/` and open it with the Read tool. It shows the nodes `parse_default`, `judge_default`, `reparse_pages`, `ocr_pages`, `merge_recovery_results`, `llm_fallback`, `chunk`, and `fail`.

## Gotchas

- `draw_mermaid_png` calls the public mermaid.ink API by default, so it needs network access. A network failure is not a graph bug.
- The image is written to the current folder (`$SB` through `run`). Running it in the repo root overwrites the user's `parse_graph.png`.
