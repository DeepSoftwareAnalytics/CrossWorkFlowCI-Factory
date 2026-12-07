#!/usr/bin/env bash
set -euo pipefail

REPO_DIR="/home/huangy956/CrossWorkFlowCI-Factory-publish"
PYTHON_BIN="/home/huangy956/swebench-pro-v2-runtime/bin/python3"
CODEX_BIN="/home/huangy956/.local/bin/codex"
LOG_DIR="/var/tmp/huangy956-cwci-logs"
STATE_JSON="${LOG_DIR}/patrol_state.json"
LOCK_FILE="${LOG_DIR}/codex_patrol.lock"
LAST_CODEX_TS_FILE="${LOG_DIR}/last_codex_patrol_epoch"
PATROL_LOG="${LOG_DIR}/codex_patrol.log"

PATROL_INTERVAL_SEC="${CWCI_PATROL_INTERVAL_SEC:-900}"        # 15 min Layer-1 zero-token patrol
CODEX_COOLDOWN_SEC="${CWCI_CODEX_COOLDOWN_SEC:-1200}"         # 20 min min gap between Codex alert runs
CODEX_ROUTINE_SEC="${CWCI_CODEX_ROUTINE_SEC:-3600}"           # 60 min max gap for routine Codex audit
CODEX_TIMEOUT_SEC="${CWCI_CODEX_TIMEOUT_SEC:-1500}"           # 25 min hard cap per Codex run

mkdir -p "${LOG_DIR}"

export http_proxy="http://127.0.0.2:7896"
export https_proxy="http://127.0.0.2:7896"
export HTTP_PROXY="http://127.0.0.2:7896"
export HTTPS_PROXY="http://127.0.0.2:7896"
export PATH="/home/huangy956/swebench-pro-v2-runtime/bin:/home/huangy956/.local/bin:/usr/local/bin:/usr/bin:/bin"

exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "[codex-patrol-loop] Another instance is already running; exiting." >&2
  exit 1
fi

echo "[codex-patrol-loop] Started at $(date '+%F %T %Z') (interval=${PATROL_INTERVAL_SEC}s, cooldown=${CODEX_COOLDOWN_SEC}s, routine=${CODEX_ROUTINE_SEC}s)"

while true; do
  echo "============================================================"
  echo "[layer1] Running zero_token_patrol.py at $(date '+%F %T %Z')"
  "${PYTHON_BIN}" -u "${REPO_DIR}/scripts/zero_token_patrol.py" || echo "[layer1] WARNING: zero_token_patrol exited non-zero"

  now_epoch=$(date +%s)
  last_codex=0
  if [[ -f "${LAST_CODEX_TS_FILE}" ]]; then
    last_codex=$(cat "${LAST_CODEX_TS_FILE}" 2>/dev/null || echo 0)
  fi
  since_last=$((now_epoch - last_codex))

  needs_codex=$("${PYTHON_BIN}" -c "
import json, pathlib
p = pathlib.Path('${STATE_JSON}')
if not p.exists():
    print('false')
else:
    d = json.loads(p.read_text())
    print('true' if d.get('needs_codex_attention') else 'false')
" 2>/dev/null || echo "false")

  run_reason=""
  if [[ "${needs_codex}" == "true" && ${since_last} -ge ${CODEX_COOLDOWN_SEC} ]]; then
    run_reason="alert_triggered (since_last=${since_last}s)"
  elif [[ ${since_last} -ge ${CODEX_ROUTINE_SEC} ]]; then
    run_reason="routine_60m_audit (since_last=${since_last}s)"
  fi

  if [[ -n "${run_reason}" ]]; then
    echo "[layer2] Launching Codex patrol (${run_reason}) at $(date '+%F %T %Z')"
    echo "${now_epoch}" > "${LAST_CODEX_TS_FILE}"
    out_msg="${LOG_DIR}/codex_last_msg_$(date +%Y%m%d_%H%M%S).txt"
    timeout "${CODEX_TIMEOUT_SEC}" "${CODEX_BIN}" exec \
      -C "${REPO_DIR}" \
      --dangerously-bypass-approvals-and-sandbox \
      --ephemeral \
      -o "${out_msg}" \
      - < "${REPO_DIR}/docs/CODEX_PATROL_PROMPT.md" || echo "[layer2] Codex patrol finished with rc=$?"
    echo "[layer2] Codex patrol completed at $(date '+%F %T %Z'); summary saved to ${out_msg}"
  else
    echo "[layer2] Skipping Codex (needs_codex=${needs_codex}, since_last=${since_last}s < cooldown/routine)"
  fi

  sleep "${PATROL_INTERVAL_SEC}"
done
