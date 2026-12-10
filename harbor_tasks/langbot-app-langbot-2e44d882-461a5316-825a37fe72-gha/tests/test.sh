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
python3 -m cwci.gha_engine.verifier \
  --spec /tests/verify_spec.json \
  --patch "$PATCH_FILE" \
  --reward-dir /logs/verifier \
  "${EXTRA_ARGS[@]}"
