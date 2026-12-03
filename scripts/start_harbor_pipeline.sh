#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
export TMPDIR="${TMPDIR:-$HARDCI_STATE_DIR/tmp}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake" "$TMPDIR"
if [[ ! -f "$HARDCI_STATE_DIR/harbor-intake/policy.json" ]]; then
  cp "$REPO_ROOT/configs/policy.json" "$HARDCI_STATE_DIR/harbor-intake/policy.json"
fi
export HARDCI_HARBOR_BIN="${HARDCI_HARBOR_BIN:-$(command -v harbor || true)}"
export HARDCI_MODEL_CLI="${HARDCI_MODEL_CLI:-$(command -v agy || true)}"
export HARDCI_REVIEW_MODEL="${HARDCI_REVIEW_MODEL:-gemini-4-carbon-high}"
export HARDCI_SEMANTIC_WORKERS="${HARDCI_SEMANTIC_WORKERS:-5}"
export HARDCI_EVAL_WORKERS="${HARDCI_EVAL_WORKERS:-8}"
export HARDCI_BUILD_WORKERS="${HARDCI_BUILD_WORKERS:-6}"
export HARDCI_SOURCE_WORKERS="${HARDCI_SOURCE_WORKERS:-6}"
export HARDCI_SCAN_WORKERS="${HARDCI_SCAN_WORKERS:-8}"
export HARDCI_DISABLE_QUOTA_SCAN="${HARDCI_DISABLE_QUOTA_SCAN:-0}"
export HARDCI_DISABLE_TIER2="${HARDCI_DISABLE_TIER2:-1}"
export HARDCI_ENABLE_BACKPORT="${HARDCI_ENABLE_BACKPORT:-0}"
export HARDCI_BACKPORT_WORKERS="${HARDCI_BACKPORT_WORKERS:-0}"
export HARDCI_BACKPORT_BUILD_SLOTS="${HARDCI_BACKPORT_BUILD_SLOTS:-0}"
export HARDCI_TARGET_ACCEPTED="${HARDCI_TARGET_ACCEPTED:-100}"
cd "$REPO_ROOT"
exec ./run.sh >> "$HARDCI_STATE_DIR/harbor-intake/pipeline.log" 2>&1
