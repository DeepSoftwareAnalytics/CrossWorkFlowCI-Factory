#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Go modules...'
if [ -f cli/go.mod ]; then (cd cli && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f daemon/go.mod ]; then (cd daemon && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/app-gateway/go.mod ]; then (cd framework/app-gateway && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/app-service/go.mod ]; then (cd framework/app-service && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/app-service/build/mesh-in-agent/ensure-placeholder-cert/go.mod ]; then (cd framework/app-service/build/mesh-in-agent/ensure-placeholder-cert && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/backup-server/go.mod ]; then (cd framework/backup-server && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/bfl/go.mod ]; then (cd framework/bfl && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/cm-sidecar/go.mod ]; then (cd framework/cm-sidecar && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/integration/go.mod ]; then (cd framework/integration && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/kube-state-metrics/go.mod ]; then (cd framework/kube-state-metrics && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/l4-bfl-proxy/go.mod ]; then (cd framework/l4-bfl-proxy && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f framework/oac/go.mod ]; then (cd framework/oac && timeout 300 go mod download all || timeout 300 go mod download || true); fi
echo '[cwci-gha-warm] Warming Python environment & wheels...'
if [ ! -d /opt/venv ]; then (command -v uv >/dev/null 2>&1 && UV_PYTHON_DOWNLOADS=automatic uv venv --seed --python 3.12 /opt/venv) || python3 -m venv /opt/venv; fi
export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv
if command -v uv >/dev/null 2>&1 && [ -f uv.lock ]; then UV_PYTHON_DOWNLOADS=automatic timeout 360 uv sync --all-extras --all-groups --frozen || UV_PYTHON_DOWNLOADS=automatic timeout 360 uv sync --all-extras || true; fi
if [ -f pyproject.toml ]; then (command -v uv >/dev/null 2>&1 && timeout 360 uv pip install --python /opt/venv/bin/python -e '.[dev,test]' || command -v uv >/dev/null 2>&1 && timeout 360 uv pip install --python /opt/venv/bin/python -e . || timeout 360 pip install --cache-dir /opt/wheels -e '.[dev,test]' || timeout 360 pip install --cache-dir /opt/wheels -e . || true); fi
for req in requirements.txt requirements-dev.txt requirements-test.txt dev-requirements.txt test-requirements.txt; do [ -f "$req" ] && (timeout 240 pip install --cache-dir /opt/wheels -r "$req" || true); done
pip install --cache-dir /opt/wheels pytest pytest-asyncio || true
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
if [ -f package-lock.json ]; then (timeout 300 npm ci --ignore-scripts || timeout 300 npm install --ignore-scripts || true); fi
exit 0
