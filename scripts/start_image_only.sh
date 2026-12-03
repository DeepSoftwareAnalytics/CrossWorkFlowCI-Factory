#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
export HARDCI_TARGET_ACCEPTED="${HARDCI_TARGET_ACCEPTED:-100}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake"
cd "$REPO_ROOT"
exec python3 -u harbor_image_queue.py --follow >> "$HARDCI_STATE_DIR/harbor-intake/image-worker.log" 2>&1
