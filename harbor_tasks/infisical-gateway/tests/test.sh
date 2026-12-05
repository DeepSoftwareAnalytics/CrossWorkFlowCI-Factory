#!/bin/bash
set -eu
cd /app/frontend
export CI=true
logs=/logs/verifier
mkdir -p "$logs"
printf '0\n' > "$logs/reward.txt"
type_rc=0
NODE_OPTIONS=--max-old-space-size=8192 npm run type:check > "$logs/type-check.log" 2>&1 || type_rc=$?
printf '%s\n' "$type_rc" > "$logs/type-check.exit"
lint_rc=0
npm run lint > "$logs/lint.log" 2>&1 || lint_rc=$?
printf '%s\n' "$lint_rc" > "$logs/lint.exit"
if [[ "$type_rc" == 0 && "$lint_rc" == 0 ]]; then
    printf '1\n' > "$logs/reward.txt"
fi
