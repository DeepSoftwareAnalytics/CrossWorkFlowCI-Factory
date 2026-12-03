#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export HARDCI_OWNER
HARDCI_OWNER=$(gh api user --jq .login)
children=()
stop() {
  if (( ${#children[@]} )); then
    kill "${children[@]}" 2>/dev/null || true
    wait "${children[@]}" 2>/dev/null || true
  fi
}
trap stop EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
for program in scan_workflow_runs.py index_history.py campaign.py; do
  args=()
  if [[ $program == index_history.py ]]; then args+=(--follow-scanned); fi
  python3 -u "$program" "${args[@]}" &
  children+=("$!")
done
wait -n
