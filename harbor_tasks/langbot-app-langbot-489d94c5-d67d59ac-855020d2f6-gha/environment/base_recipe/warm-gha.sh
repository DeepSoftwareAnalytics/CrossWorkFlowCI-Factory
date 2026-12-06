#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Python environment & wheels...'
if [ ! -d /opt/venv ]; then (command -v uv >/dev/null 2>&1 && UV_PYTHON_DOWNLOADS=automatic uv venv --seed --python 3.12 /opt/venv) || python3 -m venv /opt/venv; fi
export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv
if command -v uv >/dev/null 2>&1 && [ -f uv.lock ]; then UV_PYTHON_DOWNLOADS=automatic timeout 150 uv sync --all-extras --all-groups --frozen || UV_PYTHON_DOWNLOADS=automatic timeout 150 uv sync --all-extras || true; fi
if [ -f pyproject.toml ]; then (command -v uv >/dev/null 2>&1 && timeout 150 uv pip install --python /opt/venv/bin/python -e '.[dev,test]' || command -v uv >/dev/null 2>&1 && timeout 150 uv pip install --python /opt/venv/bin/python -e . || timeout 150 pip install --cache-dir /opt/wheels -e '.[dev,test]' || timeout 150 pip install --cache-dir /opt/wheels -e . || true); fi
for req in requirements.txt requirements-dev.txt requirements-test.txt dev-requirements.txt test-requirements.txt; do [ -f "$req" ] && (timeout 120 pip install --cache-dir /opt/wheels -r "$req" || true); done
pip install --cache-dir /opt/wheels pytest pytest-asyncio || true
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] && [ -f pnpm-lock.yaml ]; then (command -v pnpm >/dev/null 2>&1 || corepack enable || npm install -g pnpm || true); (timeout 150 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 || timeout 150 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store || true); (timeout 150 pnpm install --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store || timeout 150 pnpm install --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store || true); fi
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] && [ -f package-lock.json ]; then (timeout 150 npm ci --ignore-scripts || timeout 150 npm install --ignore-scripts || true); fi
exit 0
