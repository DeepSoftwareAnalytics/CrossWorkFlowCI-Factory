#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=sum.golang.google.cn GOTOOLCHAIN=auto
export npm_config_registry=https://registry.npmjs.org NPM_CONFIG_REGISTRY=https://registry.npmjs.org
export YARN_NPM_REGISTRY_SERVER=https://registry.npmjs.org
export PIP_PREFER_BINARY=1 PIP_RETRIES=2 PIP_DEFAULT_TIMEOUT=15 UV_HTTP_TIMEOUT=30 UV_HTTP_RETRIES=2 PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 CARGO_NET_RETRY=2 CARGO_HTTP_TIMEOUT=30 NPM_CONFIG_FETCH_RETRIES=2 NPM_CONFIG_FETCH_RETRY_MINTIMEOUT=2000 NPM_CONFIG_FETCH_RETRY_MAXTIMEOUT=10000 NPM_CONFIG_FETCH_TIMEOUT=20000
echo '[cwci-gha-warm] Warming Python environment & wheels...'
export UV_CACHE_DIR=/opt/eco-cache/uv UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python PIP_CACHE_DIR=/opt/pip-cache
mkdir -p /opt/eco-cache/uv /opt/eco-cache/uv-python /opt/pip-cache /opt/wheels /root/.cache && ln -sfn /opt/eco-cache/uv /root/.cache/uv
if [ ! -d /opt/venv ]; then (command -v uv >/dev/null 2>&1 && UV_PYTHON_DOWNLOADS=automatic uv venv --seed --python 3.12 /opt/venv) || python3 -m venv /opt/venv; fi
if command -v uv >/dev/null 2>&1; then _CWCI_MPVS=$({ if [ -f .python-version ]; then sed -E 's/#.*//; s/^[[:space:]]+//; s/[[:space:]]+$//' .python-version | grep -xE '3\.(10|11|12|13|14)(\.[0-9]+)?'; fi; grep -hiE 'python[-_ ]?version|UV_PYTHON' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | grep -oE '3\.(10|11|12|13|14)(\.[0-9]+)?'; } | sort -u | head -n 2); for _mpv in $_CWCI_MPVS; do (UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python UV_PYTHON_DOWNLOADS=automatic timeout 180 uv python install "$_mpv" || true); done; ls -d /opt/eco-cache/uv-python/*/lib /root/.local/share/uv/python/*/lib 2>/dev/null > /etc/ld.so.conf.d/cwci-python.conf || true; for _lpy in /opt/eco-cache/uv-python/*/lib/libpython3.*.so* /root/.local/share/uv/python/*/lib/libpython3.*.so*; do [ -e "$_lpy" ] && ln -sf "$_lpy" /usr/local/lib/ 2>/dev/null || true; done; ldconfig 2>/dev/null || true; fi
export PATH="/opt/venv/bin:$PATH" VIRTUAL_ENV=/opt/venv
if command -v uv >/dev/null 2>&1; then for _ulock in $(find . -maxdepth 3 -name uv.lock -not -path '*/.git/*' -not -path '*/node_modules/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 3); do _udir=$(dirname "$_ulock"); (cd "$_udir" && { UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-packages --all-extras --all-groups --frozen || UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-extras --all-groups --frozen; _urc=$?; [ "$_urc" -eq 124 ] && exit 124; if [ "$_urc" -ne 0 ]; then UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-packages --all-extras --all-groups --prerelease=allow || UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-extras --all-groups --prerelease=allow || UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-groups --frozen || UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --frozen; _urc_fb=$?; [ "$_urc_fb" -eq 124 ] && exit 124; fi; }); (cd "$_udir" && { UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-packages --all-extras --all-groups --frozen --no-install-project || UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-extras --all-groups --frozen --no-install-project; _urc2=$?; [ "$_urc2" -eq 124 ] && exit 124; if [ "$_urc2" -ne 0 ]; then UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-extras --all-groups --prerelease=allow --no-install-project || UV_PROJECT_ENVIRONMENT=/opt/venv UV_PYTHON_DOWNLOADS=automatic timeout 600 uv sync --python /opt/venv/bin/python --all-groups --frozen --no-install-project; _urc2_fb=$?; [ "$_urc2_fb" -eq 124 ] && exit 124; fi; }); if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then grep -hoE 'uv sync [^\n;&|]*--(no-extra|extra)[^\n;&|]*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 2 | while IFS= read -r _ucmd; do (cd "$_udir" && UV_PYTHON_DOWNLOADS=automatic timeout 120 sh -c "$_ucmd" || true); done; grep -hoE 'uv sync [^\n;&|]*--(all-packages|only-dev)[^\n;&|]*' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | sort -u | head -n 2 | while IFS= read -r _ucmd2; do (cd "$_udir" && UV_PYTHON_DOWNLOADS=automatic timeout 120 sh -c "$_ucmd2" || true); done; for _mpv in ${_CWCI_MPVS:-}; do (cd "$_udir" && { UV_PROJECT_ENVIRONMENT="/tmp/_cwci_uv_${_mpv}" UV_PYTHON_DOWNLOADS=automatic timeout 90 uv sync --python "$_mpv" --all-packages --all-extras --all-groups --frozen --no-install-project || UV_PROJECT_ENVIRONMENT="/tmp/_cwci_uv_${_mpv}" UV_PYTHON_DOWNLOADS=automatic timeout 90 uv sync --python "$_mpv" --all-groups --frozen --no-install-project || true; }); rm -rf "/tmp/_cwci_uv_${_mpv}"; done; fi; done; if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then grep -hoE 'uv pip install [^\n;&|]+' .github/workflows/*.yml .github/workflows/*.yaml 2>/dev/null | grep -vE '\-e\b| \.$' | sort -u | head -n 3 | while IFS= read -r _upcmd; do (UV_PYTHON_DOWNLOADS=automatic timeout 90 sh -c "$_upcmd" || true); done; fi; fi
if [ -f pyproject.toml ]; then { command -v uv >/dev/null 2>&1 && timeout 120 uv pip install --python /opt/venv/bin/python -e '.[dev,test]'; _prc=$?; if [ "$_prc" -ne 0 ] && [ "$_prc" -ne 124 ]; then (command -v uv >/dev/null 2>&1 && timeout 120 uv pip install --python /opt/venv/bin/python -e .) || timeout 120 pip install --prefer-binary --cache-dir /opt/pip-cache -e '.[dev,test]' || timeout 120 pip install --prefer-binary --cache-dir /opt/pip-cache -e . || true; fi; }; fi
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] || [ "${CWCI_WARM_DELTA:-0}" = "1" ]; then for req in $(find . -maxdepth 4 \( -name 'requirements*.txt' -o -name '*-requirements.txt' \) -not -path '*/.git/*' -not -path '*/node_modules/*' 2>/dev/null | sort | head -n 12); do { timeout 90 pip download -d /opt/wheels -r "$req"; _rrc=$?; [ "$_rrc" -eq 124 ] || timeout 90 pip install --cache-dir /opt/pip-cache --find-links /opt/wheels -r "$req" || true; }; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then timeout 60 pip download -d /opt/wheels uv pip setuptools wheel build hatchling editables flit-core poetry-core typing-extensions pytest pytest-asyncio pytest-xdist || true; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then timeout 60 pip install --cache-dir /opt/pip-cache --find-links /opt/wheels pytest pytest-asyncio pytest-xdist || true; fi
find /opt/pip-cache /root/.cache/pip -type f \( -name '*.whl' -o -name '*.tar.gz' \) -exec ln -sft /opt/wheels {} + 2>/dev/null || true
export GRADLE_USER_HOME=/root/.gradle
while IFS= read -r _pom; do
  (
    cd "$(dirname "$_pom")" || exit 1
    _mvn=(mvn)
    if [ -f mvnw ]; then _mvn=(bash ./mvnw); fi
    timeout 150 "${_mvn[@]}" -B -DskipTests dependency:go-offline || true
    timeout 120 "${_mvn[@]}" -B -DskipTests dependency:resolve-plugins || true
    timeout 150 "${_mvn[@]}" -B -q test-compile -DskipTests || true
  )
done < <(if [ -f pom.xml ]; then echo ./pom.xml; else
  find . -maxdepth 4 -name pom.xml -not -path '*/target/*' -not -path '*/node_modules/*' | sort | head -n 6
fi)
if [ -f ./gradlew ]; then
  if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] || ! timeout 90 bash ./gradlew --offline --no-daemon help >/dev/null 2>&1; then
    timeout 120 bash ./gradlew --no-daemon buildEnvironment || true
    timeout 180 bash ./gradlew --no-daemon dependencies ||
      timeout 180 bash ./gradlew --no-daemon dependencies || true
  fi
  timeout 180 bash ./gradlew --no-daemon testClasses || true
  timeout 90 bash ./gradlew --offline --no-daemon help || exit 1
fi
for _z3s in ./tools/get-z3.sh ./scripts/get-z3.sh; do if [ -f "$_z3s" ]; then (timeout 120 bash "$_z3s" || true); for _zb in ./z3 ./source/z3 ./tools/z3; do if [ -x "$_zb" ]; then cp -f "$_zb" /usr/local/bin/z3 && chmod +x /usr/local/bin/z3; fi; done; fi; done
if [ -f Makefile ] && grep -qE '^bin/[A-Za-z0-9_.-]+:' Makefile 2>/dev/null; then mkdir -p /opt/cwci-make-bin; for _mt in $(grep -oE '^bin/[A-Za-z0-9_.-]+:' Makefile | cut -d: -f1 | head -n 5); do (timeout 120 make "$_mt" || true); [ -f "$_mt" ] && cp -f "$_mt" /opt/cwci-make-bin/ && chmod +x "/opt/cwci-make-bin/$(basename "$_mt")" || true; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then echo '[cwci-gha-warm] Executing extracted workflow setup/install steps...'; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'python -m pip install -e .' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'python -m pip install --disable-pip-version-check --no-cache-dir --require-hashes --no-deps -r requirements/uv.lock' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --require-hashes -r requirements/tck-py3.12.lock' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install -e . --no-deps' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --require-hashes -r requirements/test-py3.12.lock' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'python -m pip install --upgrade pip uv' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --require-hashes -r requirements/test-cpu-graph-plugins-py3.12.lock' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install -e . --no-deps; then' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --require-hashes -r requirements/test-polars-py3.12.lock' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'python -m pip install --no-deps torch==2.8.0+cpu -f https://download.pytorch.org/whl/cpu' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --constraint /tmp/dgl-constraints.txt torch==2.0.1 torchdata==0.6.1 dgl==2.1.0' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'uv pip install --constraint /tmp/dgl-constraints.txt -e .[test,testai,ai,dgl-cpu]' || true); fi
if [ ! -x /opt/eco-cache/bun/bun ] && [ -x /root/.bun/bin/bun ]; then mkdir -p /opt/eco-cache/bun && cp -fL /root/.bun/bin/bun /opt/eco-cache/bun/bun && chmod +x /opt/eco-cache/bun/bun; fi
if [ ! -x /opt/eco-cache/pnpm/pnpm ] && command -v pnpm >/dev/null 2>&1; then mkdir -p /opt/eco-cache/pnpm && ln -sfn "$(command -v pnpm)" /opt/eco-cache/pnpm/pnpm || true; fi
exit 0
