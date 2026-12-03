#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake"
cd "$REPO_ROOT"
exec python3 -u -m cwci publish-accepted \
  --state-dir "$HARDCI_STATE_DIR" \
  --repo-dir "$REPO_ROOT" \
  --follow \
  --interval "${HARDCI_PUBLISH_INTERVAL:-30}" \
  >> "$HARDCI_STATE_DIR/harbor-intake/publisher.log" 2>&1
