#!/usr/bin/env bash
# Drive the finance-documents-rag pipeline in a disposable sandbox and capture evidence.
#
#   verify.sh up     RUN_ID [--with-chunks] [--with-index]   create the sandbox
#   verify.sh doctor RUN_ID [--online]                       read-only health check (--online: one embedding call)
#   verify.sh run    RUN_ID LABEL -- python backend/<script>.py [args...]
#   verify.sh down   RUN_ID                                  delete the sandbox, keep evidence
#
# Sandbox:  ${TMPDIR:-/tmp}/finance-rag-verify/RUN_ID   (copy of backend/, inputs symlinked read-only)
# Evidence: <repo>/.verify-evidence/RUN_ID/              (survives `down`, gitignored)
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
SANDBOX_BASE="${TMPDIR:-/tmp}"
SANDBOX_BASE="${SANDBOX_BASE%/}/finance-rag-verify"
MARKER_FILE=".verify-sandbox"

die() { echo "[verify] ERROR: $*" >&2; exit 1; }

require_run_id() {
  [[ -n "${1:-}" ]] || die "RUN_ID is required"
  [[ "$1" =~ ^[A-Za-z0-9._-]+$ ]] || die "RUN_ID may only contain letters, digits, . _ -"
}

sandbox_dir()  { echo "$SANDBOX_BASE/$1"; }
evidence_dir() { echo "$REPO_ROOT/.verify-evidence/$1"; }

cmd_up() {
  local run_id="${1:-}"; require_run_id "$run_id"; shift
  local with_chunks=0 with_index=0
  for flag in "$@"; do
    case "$flag" in
      --with-chunks) with_chunks=1 ;;
      --with-index)  with_index=1 ;;
      *) die "unknown flag: $flag" ;;
    esac
  done

  local sandbox; sandbox="$(sandbox_dir "$run_id")"
  [[ ! -e "$sandbox" ]] || die "sandbox already exists: $sandbox (run 'down' first or pick another RUN_ID)"

  # Code: a snapshot of the working tree's backend/, so the run tests exactly what is on disk now.
  mkdir -p "$sandbox/data/chunks" "$sandbox/data/parsed" "$sandbox/data/index"
  rsync -a --exclude '__pycache__' --exclude '/logs/' "$REPO_ROOT/backend/" "$sandbox/backend/"

  # Inputs: read-only symlinks into the repo. Outputs (parsed/, chunks/, index/) stay inside the sandbox.
  for input in raw bundled ocr_cache golden documents.csv; do
    [[ -e "$REPO_ROOT/data/$input" ]] && ln -s "$REPO_ROOT/data/$input" "$sandbox/data/$input"
  done
  [[ -f "$REPO_ROOT/.env" ]] && ln -s "$REPO_ROOT/.env" "$sandbox/.env"

  # Optional copies of the user's current outputs, for index/evaluate runs that skip parsing.
  if (( with_chunks )); then cp "$REPO_ROOT/data/chunks/chunks.jsonl" "$sandbox/data/chunks/chunks.jsonl"; fi
  if (( with_index )); then
    cp -R "$REPO_ROOT/data/index/qdrant" "$sandbox/data/index/qdrant"
  fi

  # Provenance marker: doctor and down refuse directories without it.
  {
    echo "run_id=$run_id"
    echo "repo=$REPO_ROOT"
    echo "git_head=$(git -C "$REPO_ROOT" rev-parse --short HEAD)"
    echo "git_dirty_files=$(git -C "$REPO_ROOT" status --porcelain | wc -l | tr -d ' ')"
    echo "created=$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } > "$sandbox/$MARKER_FILE"

  mkdir -p "$(evidence_dir "$run_id")"
  cp "$sandbox/$MARKER_FILE" "$(evidence_dir "$run_id")/sandbox.txt"
  echo "[verify] READY sandbox=$sandbox evidence=$(evidence_dir "$run_id")"
}

cmd_doctor() {
  local run_id="${1:-}"; require_run_id "$run_id"
  local online="${2:-}"
  local sandbox; sandbox="$(sandbox_dir "$run_id")"
  local problems=0
  ok()   { echo "  ok    $*"; }
  bad()  { echo "  FAIL  $*"; problems=$((problems + 1)); }
  warn() { echo "  warn  $*"; }

  echo "[verify] doctor $run_id"
  [[ -f "$sandbox/$MARKER_FILE" ]] && ok "sandbox $sandbox (created by verify.sh)" || bad "no sandbox marker at $sandbox — run 'up'"

  # The sandbox must still match the code under test.
  if [[ ! -d "$sandbox/backend" ]]; then
    bad "sandbox has no backend snapshot — recreate with down/up to test current code"
  elif diff -rq -x '__pycache__' -x 'logs' "$REPO_ROOT/backend" "$sandbox/backend" >/dev/null; then
    ok "sandbox backend matches repo backend"
  else
    warn "sandbox backend differs from repo backend (edited since 'up'?) — recreate with down/up to test current code"
  fi

  # Python environment and the libraries every stage imports.
  if (cd "$REPO_ROOT" && uv run --quiet python -c "import langgraph, qdrant_client, fitz, pdfplumber, pypdf, dotenv" 2>/dev/null); then
    ok "uv environment imports langgraph/qdrant_client/fitz/pdfplumber/pypdf/dotenv"
  else
    bad "uv environment missing deps — run 'uv sync' in $REPO_ROOT"
  fi

  # Inputs.
  local raw_count; raw_count="$(ls "$REPO_ROOT/data/raw" 2>/dev/null | wc -l | tr -d ' ')"
  (( raw_count > 0 )) && ok "data/raw has $raw_count files" || bad "data/raw is empty or missing (gitignored; copy source documents in)"
  [[ -f "$REPO_ROOT/data/documents.csv" ]] && ok "data/documents.csv present" || bad "data/documents.csv missing"

  # Credentials for index/search/evaluate (presence only, values never printed).
  local key
  for key in CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN; do
    if [[ -f "$REPO_ROOT/.env" ]] && grep -Eq "^${key}=.+" "$REPO_ROOT/.env"; then ok "$key set in .env"
    else warn "$key not set in .env — index/search/evaluate will fail; parse-only runs are fine"; fi
  done

  # Optional: prove the token is accepted with one tiny embedding request (no writes).
  if [[ "$online" == "--online" ]]; then
    local probe
    probe="$(cd "$REPO_ROOT" && uv run --quiet python -c "
import sys; sys.path.insert(0, 'backend')
from dotenv import load_dotenv; load_dotenv()
from index.cloudflare_embedding import embed_query_with_cloudflare_bge_m3, load_cloudflare_credentials_from_env
try:
    print('dim', len(embed_query_with_cloudflare_bge_m3('ping', load_cloudflare_credentials_from_env())))
except Exception as error:
    print('error', type(error).__name__, str(error).split(' for url')[0])
" 2>&1 | tail -1)"
    [[ "$probe" == dim* ]] && ok "Cloudflare bge-m3 accepted the token ($probe)" || bad "Cloudflare bge-m3 rejected the request: $probe"
  fi

  # Sandbox outputs so far.
  [[ -s "$sandbox/data/chunks/chunks.jsonl" ]] && ok "sandbox chunks.jsonl: $(wc -l < "$sandbox/data/chunks/chunks.jsonl" | tr -d ' ') chunks" || warn "sandbox has no chunks.jsonl yet"
  [[ -d "$sandbox/data/index/qdrant/collection" ]] && ok "sandbox qdrant collections: $(ls "$sandbox/data/index/qdrant/collection" | tr '\n' ' ')" || warn "sandbox has no qdrant index yet"

  (( problems == 0 )) && echo "[verify] doctor OK" || { echo "[verify] doctor found $problems problem(s)"; return 1; }
}

cmd_run() {
  local run_id="${1:-}"; require_run_id "$run_id"
  local label="${2:-}"; [[ -n "$label" ]] || die "LABEL is required"
  [[ "${3:-}" == "--" ]] || die "usage: verify.sh run RUN_ID LABEL -- python backend/<script>.py [args...]"
  shift 3
  local sandbox; sandbox="$(sandbox_dir "$run_id")"
  [[ -f "$sandbox/$MARKER_FILE" ]] || die "no sandbox for $run_id — run 'up' first"
  local evidence; evidence="$(evidence_dir "$run_id")"; mkdir -p "$evidence"

  # Run inside the sandbox with the repo's uv environment; keep command, output, and exit code.
  printf '%q ' "$@" > "$evidence/$label.cmd"; echo >> "$evidence/$label.cmd"
  local exit_code=0
  (cd "$sandbox" && uv run --quiet --project "$REPO_ROOT" "$@") \
    > >(tee "$evidence/$label.stdout") 2> >(tee "$evidence/$label.stderr" >&2) || exit_code=$?
  wait
  echo "$exit_code" > "$evidence/$label.exit"
  echo "[verify] $label exit=$exit_code evidence=$evidence/$label.{cmd,stdout,stderr,exit}"
  return "$exit_code"
}

cmd_down() {
  local run_id="${1:-}"; require_run_id "$run_id"
  local sandbox; sandbox="$(sandbox_dir "$run_id")"
  [[ -e "$sandbox" ]] || { echo "[verify] nothing to remove at $sandbox"; return 0; }
  [[ -f "$sandbox/$MARKER_FILE" ]] || die "$sandbox has no $MARKER_FILE; refusing to delete"
  rm -rf "$sandbox"
  echo "[verify] removed $sandbox; evidence kept at $(evidence_dir "$run_id")"
}

subcommand="${1:-}"; shift || true
case "$subcommand" in
  up) cmd_up "$@" ;;
  doctor) cmd_doctor "$@" ;;
  run) cmd_run "$@" ;;
  down) cmd_down "$@" ;;
  *) sed -n '2,10p' "$0"; exit 2 ;;
esac
