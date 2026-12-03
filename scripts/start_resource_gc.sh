#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake"
cd "$REPO_ROOT"
if command -v ionice >/dev/null 2>&1; then
  exec nice -n 10 ionice -c 3 python3 -u harbor_resource_gc.py --follow --interval "${HARDCI_GC_INTERVAL:-90}" >> "$HARDCI_STATE_DIR/harbor-intake/resource-gc.log" 2>&1
else
  exec nice -n 10 python3 -u harbor_resource_gc.py --follow --interval "${HARDCI_GC_INTERVAL:-90}" >> "$HARDCI_STATE_DIR/harbor-intake/resource-gc.log" 2>&1
fi
