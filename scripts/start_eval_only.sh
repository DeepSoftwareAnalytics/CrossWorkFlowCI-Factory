#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
export HARDCI_HARBOR_BIN="${HARDCI_HARBOR_BIN:-$(command -v harbor)}"
export HARDCI_TARGET_ACCEPTED="${HARDCI_TARGET_ACCEPTED:-100}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake"
cd "$REPO_ROOT"
exec python3 -u harbor_eval_queue.py --follow >> "$HARDCI_STATE_DIR/harbor-intake/eval.log" 2>&1
