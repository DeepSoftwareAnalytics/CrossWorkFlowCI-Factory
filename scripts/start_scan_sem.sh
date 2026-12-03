#!/usr/bin/env bash
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
export HARDCI_STATE_DIR="${HARDCI_STATE_DIR:-$REPO_ROOT/state}"
export HARDCI_TARGET_ACCEPTED="${HARDCI_TARGET_ACCEPTED:-100}"
mkdir -p "$HARDCI_STATE_DIR/harbor-intake"
cd "$REPO_ROOT"
if [[ -f "$HARDCI_STATE_DIR/harbor-intake/user-hold.json" ]]; then
  exit 0
fi
python3 -u resume_quota_scan.py --follow >> "$HARDCI_STATE_DIR/harbor-intake/pipeline.log" 2>&1 &
scan_pid=$!
python3 -u harbor_semantic_queue.py --follow >> "$HARDCI_STATE_DIR/harbor-intake/pipeline.log" 2>&1 &
sem_pid=$!
trap 'kill "$scan_pid" "$sem_pid" 2>/dev/null || true; wait "$scan_pid" "$sem_pid" 2>/dev/null || true' EXIT INT TERM
while kill -0 "$scan_pid" 2>/dev/null || kill -0 "$sem_pid" 2>/dev/null; do
  if [[ -f "$HARDCI_STATE_DIR/harbor-intake/user-hold.json" ]]; then
    kill "$scan_pid" "$sem_pid" 2>/dev/null || true
    wait "$scan_pid" "$sem_pid" 2>/dev/null || true
    exit 0
  fi
  sleep 10
done
wait "$scan_pid" "$sem_pid" || true
