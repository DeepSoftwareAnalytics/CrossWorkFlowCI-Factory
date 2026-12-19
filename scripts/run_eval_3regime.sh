#!/usr/bin/env bash
# Sealed 3-regime Harbor evaluation runner (ported from ci-bench-test Hard v2).
#
# Usage:
#   CLAUDE_SETTINGS_JSON=~/.claude/settings.json EVAL_MODE=nolog bash scripts/run_eval_3regime.sh [tasks_path] [out_dir] [extra harbor args...]
#
# Optional environment variables:
#   CLAUDE_SETTINGS_JSON     Path to Claude Code settings JSON (with top-level "env" map)
#   EVAL_MODE                nolog (default) | wfonly | offline_log
#   JOBS_ROOT                Optional nop logs root passed to `cwci eval-prep --jobs-root` (for offline_log)
#   MODEL_OVERRIDE           Override model name passed to `harbor run -m`
#   BASE_URL_OVERRIDE        Override inference API base URL
#   CONCURRENCY              Number of concurrent Harbor trials (default: 2)
#   AGENT_TIMEOUT_MULT       Multiplier for agent timeout_sec (e.g. 2.67 or 3.0)
#   AGENT_SETUP_TIMEOUT_MULT Multiplier for agent setup timeout (default: 2.0)
#   CONTAINER_PROXY          Optional HTTP proxy used ONLY during container setup
#   CONTAINER_NO_PROXY       Optional no_proxy list when CONTAINER_PROXY is set
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SETTINGS_JSON="${CLAUDE_SETTINGS_JSON:-$HOME/.claude/settings.json}"
HARBOR_BIN="${HARDCI_HARBOR_BIN:-harbor}"
PYTHON_BIN="${CWCI_PYTHON_BIN:-python3}"

if [[ "${1:-}" == "--settings" ]]; then
  SETTINGS_JSON="$2"
  shift 2
fi

TASKS_PATH="${1:-$ROOT/harbor_tasks}"
OUT_DIR="${2:-$ROOT/jobs/eval_claude_code}"
CONCURRENCY="${CONCURRENCY:-2}"
EVAL_MODE="${EVAL_MODE:-nolog}"
JOBS_ROOT="${JOBS_ROOT:-}"
AGENT_TIMEOUT_MULT="${AGENT_TIMEOUT_MULT:-}"
AGENT_SETUP_TIMEOUT_MULT="${AGENT_SETUP_TIMEOUT_MULT:-2.0}"
EXTRA_ARGS=("${@:3}")

if [[ ! -f "$SETTINGS_JSON" ]]; then
  echo "Missing Claude settings JSON: $SETTINGS_JSON" >&2
  exit 1
fi

eval "$("$PYTHON_BIN" - "$SETTINGS_JSON" <<'PY'
import json, shlex, sys
cfg = json.load(open(sys.argv[1], encoding="utf-8"))
env = cfg.get("env", {})
keys = [
    "ANTHROPIC_AUTH_TOKEN",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "ANTHROPIC_MODEL",
    "ANTHROPIC_SMALL_FAST_MODEL",
    "ANTHROPIC_DEFAULT_SONNET_MODEL",
    "ANTHROPIC_DEFAULT_OPUS_MODEL",
    "ANTHROPIC_DEFAULT_HAIKU_MODEL",
    "CLAUDE_CODE_AUTO_COMPACT_WINDOW",
    "CLAUDE_CODE_MAX_CONTEXT_TOKENS",
    "CLAUDE_CODE_EFFORT_LEVEL",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC",
    "CLAUDE_CODE_DISABLE_1M_CONTEXT",
    "API_TIMEOUT_MS",
    "DISABLE_TELEMETRY",
]
for k in keys:
    if k in env and env[k] is not None:
        print(f"export {k}={shlex.quote(str(env[k]))}")
PY
)"

API_KEY_NAME="ANTHROPIC_AUTH_TOKEN"
if [[ -n "${ANTHROPIC_AUTH_TOKEN:-}" ]]; then
  unset ANTHROPIC_API_KEY || true
elif [[ -n "${ANTHROPIC_API_KEY:-}" ]]; then
  API_KEY_NAME="ANTHROPIC_API_KEY"
else
  echo "Neither ANTHROPIC_AUTH_TOKEN nor ANTHROPIC_API_KEY found in $SETTINGS_JSON" >&2
  exit 1
fi

MODEL="${MODEL_OVERRIDE:-${ANTHROPIC_MODEL:-${ANTHROPIC_DEFAULT_SONNET_MODEL:-}}}"
if [[ -z "$MODEL" ]]; then
  echo "No model configured; set MODEL_OVERRIDE or ANTHROPIC_MODEL in $SETTINGS_JSON" >&2
  exit 1
fi

BASE_URL="${BASE_URL_OVERRIDE:-${ANTHROPIC_BASE_URL:-https://api.anthropic.com}}"
CONTAINER_PROXY="${CONTAINER_PROXY:-}"
DEFAULT_NO_PROXY="localhost,127.0.0.1,::1,10.0.0.0/8,172.16.0.0/12,192.168.0.0/16"
CONTAINER_NO_PROXY="${CONTAINER_NO_PROXY:-$DEFAULT_NO_PROXY}"

PROXY_ENV_FILE=""
OVERLAY_TASKS_DIR=""
cleanup() {
  [[ -n "$PROXY_ENV_FILE" ]] && rm -f "$PROXY_ENV_FILE"
  [[ -n "$OVERLAY_TASKS_DIR" ]] && rm -rf "$OVERLAY_TASKS_DIR"
}
trap cleanup EXIT

OVERLAY_TASKS_DIR="$(mktemp -d "/tmp/cwci_eval_${EVAL_MODE}_XXXXXX")"
PREP_ARGS=(--tasks-dir "$TASKS_PATH" --out-dir "$OVERLAY_TASKS_DIR" --mode "$EVAL_MODE")
if [[ -n "$JOBS_ROOT" ]]; then
  PREP_ARGS+=(--jobs-root "$JOBS_ROOT")
fi
"$PYTHON_BIN" -m cwci eval-prep "${PREP_ARGS[@]}"

HARBOR_ARGS=(
  -p "$OVERLAY_TASKS_DIR"
  -a claude-code
  -m "$MODEL"
  --base-url "$BASE_URL"
  --api-key-name "$API_KEY_NAME"
  --extra-docker-compose "$ROOT/scripts/egress_bridge_override.yaml"
  --ae "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1"
  --ae "DISABLE_TELEMETRY=1"
  --agent-setup-timeout-multiplier "$AGENT_SETUP_TIMEOUT_MULT"
  -n "$CONCURRENCY"
  -o "$OUT_DIR"
)

if [[ -n "$AGENT_TIMEOUT_MULT" ]]; then
  HARBOR_ARGS+=(--agent-timeout-multiplier "$AGENT_TIMEOUT_MULT")
fi

for var in \
  ANTHROPIC_SMALL_FAST_MODEL \
  ANTHROPIC_DEFAULT_SONNET_MODEL \
  ANTHROPIC_DEFAULT_OPUS_MODEL \
  ANTHROPIC_DEFAULT_HAIKU_MODEL \
  CLAUDE_CODE_AUTO_COMPACT_WINDOW \
  CLAUDE_CODE_MAX_CONTEXT_TOKENS \
  CLAUDE_CODE_EFFORT_LEVEL \
  CLAUDE_CODE_DISABLE_1M_CONTEXT \
  API_TIMEOUT_MS; do
  if [[ -n "${!var:-}" ]]; then
    HARBOR_ARGS+=(--ae "${var}=${!var}")
  fi
done

if [[ -n "$CONTAINER_PROXY" ]]; then
  PROXY_ENV_FILE="$(mktemp /tmp/cwci-proxy-env.XXXXXX)"
  cat > "$PROXY_ENV_FILE" <<EOF
http_proxy=${CONTAINER_PROXY}
https_proxy=${CONTAINER_PROXY}
HTTP_PROXY=${CONTAINER_PROXY}
HTTPS_PROXY=${CONTAINER_PROXY}
no_proxy=${CONTAINER_NO_PROXY}
NO_PROXY=${CONTAINER_NO_PROXY}
EOF
  HARBOR_ARGS+=(
    --env-file "$PROXY_ENV_FILE"
    --ae "http_proxy=${CONTAINER_PROXY}"
    --ae "https_proxy=${CONTAINER_PROXY}"
    --ae "HTTP_PROXY=${CONTAINER_PROXY}"
    --ae "HTTPS_PROXY=${CONTAINER_PROXY}"
    --ae "no_proxy=${CONTAINER_NO_PROXY}"
    --ae "NO_PROXY=${CONTAINER_NO_PROXY}"
  )
fi

"$HARBOR_BIN" run "${HARBOR_ARGS[@]}" "${EXTRA_ARGS[@]}"
