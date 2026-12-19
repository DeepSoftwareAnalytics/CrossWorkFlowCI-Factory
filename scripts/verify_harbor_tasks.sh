#!/usr/bin/env bash
# Mandatory QA gate for packaged Harbor tasks (aligned with ci-bench-test Hard v2):
#   1) cwci lint-tasks --strict
#   2) nop == 0.0 (plus STRICT_NON_LINT_NOP=1 pseudo-hard lint-only check)
#   3) oracle == 1.0
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TASKS_DIR="${TASKS_DIR:-$ROOT/harbor_tasks}"
JOBS_DIR="${JOBS_DIR:-$ROOT/jobs/qa_verify}"
HARBOR_BIN="${HARDCI_HARBOR_BIN:-harbor}"
PYTHON_BIN="${CWCI_PYTHON_BIN:-python3}"
STRICT_NON_LINT_NOP="${STRICT_NON_LINT_NOP:-0}"
mkdir -p "$JOBS_DIR"

targets=("$@")
if (( ${#targets[@]} == 0 )); then
  mapfile -t targets < <(find "$TASKS_DIR" -mindepth 1 -maxdepth 1 -type d | sort)
else
  for i in "${!targets[@]}"; do
    [[ -d "${targets[$i]}" ]] || targets[$i]="$TASKS_DIR/${targets[$i]}"
  done
fi

FAILED=0
for task in "${targets[@]}"; do
  slug="$(basename "$task")"
  echo "=== Verifying $slug (lint --strict, nop == 0.0, oracle == 1.0) ==="
  "$PYTHON_BIN" -m cwci lint-tasks "$task" --strict || { FAILED=1; continue; }
  "$HARBOR_BIN" run -p "$task" -a nop --jobs-dir "$JOBS_DIR/$slug" --job-name nop
  "$HARBOR_BIN" run -p "$task" -a oracle --jobs-dir "$JOBS_DIR/$slug" --job-name oracle

  "$PYTHON_BIN" - "$JOBS_DIR/$slug" "$STRICT_NON_LINT_NOP" <<'PY' || FAILED=1
import glob, json, re, sys
from pathlib import Path

base = Path(sys.argv[1])
strict = sys.argv[2] == "1"

def read_reward(side: str):
    paths = sorted(glob.glob(str(base / side / "*" / "result.json")))
    if not paths:
        paths = sorted(glob.glob(str(base / side / "result.json")))
    if not paths:
        return None
    doc = json.loads(Path(paths[-1]).read_text(encoding="utf-8"))
    if "verifier_result" in doc:
        return (doc.get("verifier_result") or {}).get("rewards", {}).get("reward")
    stats = ((doc.get("stats") or {}).get("evals") or {})
    for ev in stats.values():
        m = ((ev.get("metrics") or [{}])[0]).get("mean")
        if m is not None:
            return m
    return None

nop_r = read_reward("nop")
ora_r = read_reward("oracle")
if nop_r != 0.0 or ora_r != 1.0:
    print(f"[QA-GHA] FAILED for {base.name}: nop={nop_r}, oracle={ora_r} (expected 0.0 / 1.0)", file=sys.stderr)
    sys.exit(1)

logs = sorted(glob.glob(str(base / "nop" / "*" / "verifier" / "gha_logs" / "ci_evaluation.log")))
if logs:
    txt = Path(logs[-1]).read_text(encoding="utf-8", errors="replace")
    failed = re.findall(r"\[([^\]]+)\] Failed: (.+)", txt)
    lint_re = re.compile(r"\b(lint|format|prettier|biome|ruff|style|allowlist|knip|checkstyle)\b", re.I)
    if failed and all(lint_re.search(f"{j} {s}") for j, s in failed):
        print(f"[QA-GHA WARN] pseudo-hard risk ({base.name}): nop only failed lint/style step(s): {failed}", file=sys.stderr)
        if strict:
            sys.exit(1)
print(f"[QA-GHA] PASS {base.name} (nop=0.0, oracle=1.0)")
PY
done

exit "$FAILED"
