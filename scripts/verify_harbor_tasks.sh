#!/usr/bin/env bash
set -euo pipefail
TASKS_DIR="${TASKS_DIR:-harbor_tasks}"
JOBS_DIR="${JOBS_DIR:-jobs/qa_verify}"
HARBOR_BIN="${HARDCI_HARBOR_BIN:-harbor}"
mkdir -p "$JOBS_DIR"

targets=("$@")
if (( ${#targets[@]} == 0 )); then
  mapfile -t targets < <(find "$TASKS_DIR" -mindepth 1 -maxdepth 1 -type d | sort)
else
  for i in "${!targets[@]}"; do
    [[ -d "${targets[$i]}" ]] || targets[$i]="$TASKS_DIR/${targets[$i]}"
  done
fi

for task in "${targets[@]}"; do
  slug="$(basename "$task")"
  echo "=== Verifying $slug (nop == 0, oracle == 1) ==="
  "$HARBOR_BIN" run -p "$task" -a nop --jobs-dir "$JOBS_DIR/$slug" --job-name nop
  "$HARBOR_BIN" run -p "$task" -a oracle --jobs-dir "$JOBS_DIR/$slug" --job-name oracle
done
