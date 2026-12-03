#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
state_dir=${HARDCI_STATE_DIR:-$PWD/state}
if [[ -f "$state_dir/harbor-intake/user-hold.json" ]]; then
  printf '%s\n' 'Harbor 采集已手动暂停。'
  exit 0
fi
export HARDCI_OWNER
programs=(scan_workflow_runs.py index_history.py campaign.py)
harbor_mode=false
if [[ -f "${HARDCI_STATE_DIR:-$PWD/state}/harbor-intake/policy.json" ]]; then
  harbor_mode=true
  programs=()
  if [[ "${HARDCI_DISABLE_QUOTA_SCAN:-0}" != "1" ]]; then
    programs+=(resume_quota_scan.py)
  fi
  programs+=(index_history.py harbor_intake.py harbor_review_queue.py harbor_difficulty_worker.py harbor_semantic_queue.py harbor_model_build.py harbor_image_queue.py harbor_eval_queue.py)
  if [[ "${HARDCI_ENABLE_BACKPORT:-0}" == "1" ]]; then
    programs+=(pr_backport_harvester.py)
  fi
  HARDCI_OWNER=${HARDCI_OWNER:-$(gh config get user --host github.com)}
else
  HARDCI_OWNER=$(gh api user --jq .login)
fi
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
for program in "${programs[@]}"; do
  args=()
  if [[ $program == index_history.py ]]; then args+=(--follow-scanned); fi
  if [[ $program == harbor_*.py || $program == resume_quota_scan.py || $program == pr_backport_harvester.py ]]; then args+=(--follow); fi
  if command -v ionice >/dev/null 2>&1; then
    ionice -c 2 -n 7 python3 -u "$program" "${args[@]}" &
  else
    python3 -u "$program" "${args[@]}" &
  fi
  children+=("$!")
done
if $harbor_mode; then
  # Poll user-hold.json (written automatically at HARDCI_TARGET_ACCEPTED) so
  # version-fingerprinted workers also shut down cleanly when target is reached.
  while true; do
    if [[ -f "$state_dir/harbor-intake/user-hold.json" ]]; then
      printf '%s\n' 'Harbor 目标已达成或已暂停 (user-hold.json)，正在安全停止所有子进程...'
      stop
      exit 0
    fi
    alive=0
    for pid in "${children[@]}"; do
      if kill -0 "$pid" 2>/dev/null; then
        alive=1
        break
      fi
    done
    (( alive )) || break
    sleep 10
  done
  wait
else
  wait -n
fi
