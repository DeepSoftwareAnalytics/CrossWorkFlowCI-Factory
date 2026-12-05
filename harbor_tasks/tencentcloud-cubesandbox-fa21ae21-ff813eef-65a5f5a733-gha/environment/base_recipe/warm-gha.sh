#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Go modules...'
if [ -f CubeAPI/examples/go/go.mod ]; then (cd CubeAPI/examples/go && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f CubeMaster/go.mod ]; then (cd CubeMaster && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f CubeMaster/tools/schedsim/go.mod ]; then (cd CubeMaster/tools/schedsim && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f CubeNet/cubevs/go.mod ]; then (cd CubeNet/cubevs && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f CubeOps/go.mod ]; then (cd CubeOps && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f CubeTemplateCenter/go.mod ]; then (cd CubeTemplateCenter && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f Cubelet/go.mod ]; then (cd Cubelet && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f OpsAgent/go.mod ]; then (cd OpsAgent && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f cube-lifecycle-manager/go.mod ]; then (cd cube-lifecycle-manager && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f cubecow/examples/go-test/go.mod ]; then (cd cubecow/examples/go-test && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f examples/cube-bench/go.mod ]; then (cd examples/cube-bench && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f examples/mcp-gateway/go.mod ]; then (cd examples/mcp-gateway && timeout 300 go mod download all || timeout 300 go mod download || true); fi
echo '[cwci-gha-warm] Warming Cargo crates...'
if [ -f Cargo.toml ]; then (timeout 420 cargo fetch --locked || timeout 420 cargo fetch || true); fi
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
