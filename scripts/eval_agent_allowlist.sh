#!/usr/bin/env bash
set -euo pipefail
# Run a coding agent against a Harbor 1.4 task with kernel-level egress isolation:
# - Agent phase: Harbor allowlist (only allows inference API domain, blocks github.com / raw.githubusercontent.com / api.github.com)
# - Verifier phase: strict no-network (deny-all)
#
# Usage:
#   ALLOWLIST_DOMAINS="open.bigmodel.cn" scripts/eval_agent_allowlist.sh harbor_tasks/<slug> claude-code <model>

TASK_PATH="${1:?Usage: $0 <task_dir> <agent> <model> [jobs_dir]}"
AGENT="${2:?Usage: $0 <task_dir> <agent> <model> [jobs_dir]}"
MODEL="${3:?Usage: $0 <task_dir> <agent> <model> [jobs_dir]}"
JOBS_DIR="${4:-jobs/eval_allowlist}"
HARBOR_BIN="${HARDCI_HARBOR_BIN:-harbor}"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OVERRIDE_FILE="${EGRESS_OVERRIDE_FILE:-$SCRIPT_DIR/egress_bridge_override.yaml}"
ALLOWLIST_DOMAINS="${ALLOWLIST_DOMAINS:-open.bigmodel.cn}"

echo "=== Running $AGENT ($MODEL) on $TASK_PATH with egress allowlist=[$ALLOWLIST_DOMAINS] ==="
exec "$HARBOR_BIN" run \
  -p "$TASK_PATH" \
  -a "$AGENT" \
  -m "$MODEL" \
  --extra-docker-compose "$OVERRIDE_FILE" \
  --agent-network-mode allowlist \
  --agent-allowlist "$ALLOWLIST_DOMAINS" \
  --verifier-network-mode no-network \
  --jobs-dir "$JOBS_DIR"
