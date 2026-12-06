#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Python environment & wheels...'
if [ ! -d /opt/venv ]; then (command -v uv >/dev/null 2>&1 && UV_PYTHON_DOWNLOADS=automatic uv venv --seed --python 3.12 /opt/venv) || python3 -m venv /opt/venv; fi
if command -v uv >/dev/null 2>&1; then for _mpv in $(grep -hoE '3\.(10|11|12|13)' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 4); do (UV_PYTHON_DOWNLOADS=automatic timeout 90 uv python install "$_mpv" || true); done; fi
export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv
if command -v uv >/dev/null 2>&1; then for _ulock in $(find . -maxdepth 3 -name uv.lock -not -path '*/.git/*' -not -path '*/node_modules/*' -not -path '*/target/*' 2>/dev/null | sort); do _udir=$(dirname "$_ulock"); (cd "$_udir" && (UV_PYTHON_DOWNLOADS=automatic timeout 150 uv sync --all-extras --all-groups --frozen || UV_PYTHON_DOWNLOADS=automatic timeout 150 uv sync --all-extras || true)); done; fi
if [ -f pyproject.toml ]; then (command -v uv >/dev/null 2>&1 && timeout 150 uv pip install --python /opt/venv/bin/python -e '.[dev,test]' || command -v uv >/dev/null 2>&1 && timeout 150 uv pip install --python /opt/venv/bin/python -e . || timeout 150 pip install --cache-dir /opt/pip-cache -e '.[dev,test]' || timeout 150 pip install --cache-dir /opt/pip-cache -e . || true); fi
for req in $(find . -maxdepth 3 \( -name 'requirements*.txt' -o -name '*-requirements.txt' \) -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 8); do (timeout 120 pip download -d /opt/wheels -r "$req" || true); (timeout 120 pip install --cache-dir /opt/pip-cache --find-links /opt/wheels -r "$req" || true); done
pip download -d /opt/wheels pytest pytest-asyncio pytest-xdist || true
pip install --cache-dir /opt/pip-cache --find-links /opt/wheels pytest pytest-asyncio pytest-xdist || true
find /opt/pip-cache /root/.cache/pip /opt/eco-cache/uv -type f \( -name '*.whl' -o -name '*.tar.gz' \) -exec ln -sf {} /opt/wheels/ \; 2>/dev/null || true
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ]; then for _pl in $(find . -maxdepth 3 -name pnpm-lock.yaml -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do _pdir=$(dirname "$_pl"); (command -v pnpm >/dev/null 2>&1 || corepack enable || npm install -g pnpm || true); (cd "$_pdir" && (timeout 150 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store --config.minimum-release-age=0 || timeout 150 pnpm fetch --store-dir=/opt/npm-cache/pnpm-store || true) && (timeout 150 pnpm install --frozen-lockfile --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store || timeout 150 pnpm install --ignore-scripts --store-dir=/opt/npm-cache/pnpm-store || true)); done; fi
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ]; then for _nl in $(find . -maxdepth 3 -name package-lock.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do _ndir=$(dirname "$_nl"); (cd "$_ndir" && (timeout 150 npm ci --ignore-scripts || timeout 150 npm install --ignore-scripts || true)); done; fi
exit 0
