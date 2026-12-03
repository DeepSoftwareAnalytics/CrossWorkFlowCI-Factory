#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
state_dir=${HARDCI_STATE_DIR:-$PWD/state}
if [[ -f "$state_dir/harbor-intake/user-hold.json" ]]; then
  printf '%s\n' 'Harbor 采集已暂停或已达成目标 (user-hold.json)。'
  exit 0
fi
export HARDCI_OWNER=${HARDCI_OWNER:-$(gh config get user --host github.com 2>/dev/null || gh api user --jq .login)}

subcommands=()
if [[ "${HARDCI_DISABLE_QUOTA_SCAN:-0}" != "1" ]]; then
  subcommands+=("scan --follow")
fi
subcommands+=(
  "index --follow-scanned"
  "intake --follow"
  "review-packets --follow"
  "difficulty --follow"
  "semantic --follow"
  "model-build --follow"
  "image-build --follow"
  "eval --follow"
)
if [[ "${HARDCI_ENABLE_BACKPORT:-0}" == "1" ]]; then
  subcommands+=("backport --follow")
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

for spec in "${subcommands[@]}"; do
  read -r -a args <<< "$spec"
  if command -v ionice >/dev/null 2>&1; then
    ionice -c 2 -n 7 python3 -u -m cwci "${args[@]}" &
  else
    python3 -u -m cwci "${args[@]}" &
  fi
  children+=("$!")
done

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
