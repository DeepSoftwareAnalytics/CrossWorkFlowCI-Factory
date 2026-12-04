#!/bin/bash
set -eu
_cwci_clean_runtime_artifacts() {
  # Remove untracked runtime test debris (.db/.sqlite*/.wal/.shm/.pid) left by agent self-tests
  # without touching Git-tracked files, baseline fixtures, or pre-warmed caches.
  while IFS= read -r -d '' _art; do
    _rel="${_art#./}"
    if [[ -f /opt/.cwci-initial-artifacts.txt ]] && grep -Fxq -- "$_rel" /opt/.cwci-initial-artifacts.txt 2>/dev/null; then
      continue
    fi
    if [[ -d .git ]] && command -v git >/dev/null 2>&1 && git ls-files --error-unmatch -- "$_rel" >/dev/null 2>&1; then
      continue
    fi
    rm -f -- "$_art"
  done < <(find . \( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git -o -name .cargo -o -name .gradle -o -name .m2 \) -prune -o -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \) -print0 2>/dev/null)
}
(cd /app && _cwci_clean_runtime_artifacts)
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
