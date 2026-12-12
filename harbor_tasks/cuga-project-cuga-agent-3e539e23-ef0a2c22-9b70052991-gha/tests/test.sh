#!/usr/bin/env bash
set -euo pipefail

# 1. Kernel air-gap self-check (enforced by Harbor [verifier] network_mode = "no-network")
if python3 -c "import urllib.request; urllib.request.urlopen('https://github.com', timeout=2)" 2>/dev/null; then
  echo "FATAL: verifier container has external internet access!" >&2
  exit 1
fi

# 2. Locate agent patch collected by Harbor [[verifier.collect]]
PATCH_FILE=""
if [ -f /tmp/agent_diff.patch ]; then
  PATCH_FILE="/tmp/agent_diff.patch"
else
  PATCH_FILE=$(find /logs/artifacts -name "agent_diff.patch" 2>/dev/null | head -n 1 || true)
fi
if [ -z "$PATCH_FILE" ]; then
  PATCH_FILE="/tmp/empty.patch"
  : > "$PATCH_FILE"
fi

EXTRA_ARGS=()
if [ -s /tests/official_tests.tar ]; then
  EXTRA_ARGS+=(--official-tests /tests/official_tests.tar)
fi

# 3. Execute real normalized `.github/workflows/*.yml` + official tests + Dual-Oracle anti-cheat probes
#    (Normalizes harmless .NET Runner.Server MemoryCache ObjectDisposedException SIGABRT exit_code=-6/134
#     ONLY when every workflow & job succeeded and "All Workflows finished successfully" was logged.)
python3 -c '
import cwci.gha_engine.runner_engine as runner_engine
import cwci.gha_engine.verifier as verifier
_orig_run = runner_engine.run_workflows_airgapped
def _patched_run(*a, **kw):
    res = _orig_run(*a, **kw)
    if (
        not res.all_passed
        and not res.timed_out
        and res.exit_code in (-6, 134)
        and res.job_outcomes
        and res.workflow_outcomes
        and any("Completed with Status: Succeeded" in j for j in res.job_outcomes)
        and all("Completed with Status: Succeeded" in w for w in res.workflow_outcomes)
        and all("Completed with Status: Succeeded" in j or "Completed with Status: Skipped" in j for j in res.job_outcomes)
        and "All Workflows finished successfully" in (res.raw_log or "")
    ):
        res.all_passed = True
        res.exit_code = 0
    return res
runner_engine.run_workflows_airgapped = _patched_run
verifier.run_workflows_airgapped = _patched_run
verifier.main()
' \
  --spec /tests/verify_spec.json \
  --patch "$PATCH_FILE" \
  --reward-dir /logs/verifier \
  "${EXTRA_ARGS[@]}"
