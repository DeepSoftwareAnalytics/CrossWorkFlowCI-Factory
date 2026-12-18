#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://mirrors.aliyun.com/goproxy/,https://proxy.golang.org,direct
export GOSUMDB=sum.golang.google.cn GOTOOLCHAIN=auto
export npm_config_registry=https://registry.npmjs.org NPM_CONFIG_REGISTRY=https://registry.npmjs.org
export PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/
export UV_DEFAULT_INDEX=https://mirrors.aliyun.com/pypi/simple/
export PIP_EXTRA_INDEX_URL=https://pypi.org/simple
export UV_EXTRA_INDEX_URL=https://pypi.org/simple
export YARN_NPM_REGISTRY_SERVER=https://registry.npmjs.org
mkdir -p /root/.cargo
cat <<'CARGO_CFG' > /root/.cargo/config.toml
[source.crates-io]
replace-with = 'mirror'
[source.mirror]
registry = "sparse+https://rsproxy.cn/index/"
[net]
git-fetch-with-cli = true
CARGO_CFG
export PIP_PREFER_BINARY=1 PIP_RETRIES=2 PIP_DEFAULT_TIMEOUT=15 UV_HTTP_TIMEOUT=30 UV_HTTP_RETRIES=2 PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 CARGO_NET_RETRY=2 CARGO_HTTP_TIMEOUT=30 NPM_CONFIG_FETCH_RETRIES=2 NPM_CONFIG_FETCH_RETRY_MINTIMEOUT=2000 NPM_CONFIG_FETCH_RETRY_MAXTIMEOUT=10000 NPM_CONFIG_FETCH_TIMEOUT=20000
echo '[cwci-gha-warm] Warming Go modules...'
if [ -n "${GOTMPDIR:-}" ] && ! { mkdir -p -- "$GOTMPDIR" && [ -w "$GOTMPDIR" ]; }; then unset GOTMPDIR; fi
export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache
if [ "${CWCI_GO_ALREADY_WARMED:-0}" != "1" ] || [ "${CWCI_WARM_DELTA:-0}" = "1" ]; then for _gm in $(find . -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/testdata/*' 2>/dev/null | sort | head -n 16); do _gd=$(dirname "$_gm"); (cd "$_gd" && { timeout 240 go mod download || GOPROXY=https://proxy.golang.org,direct timeout 240 go mod download || true; if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then timeout 90 go list -e -deps -test ./... >/dev/null 2>&1 || true; fi; }); done; fi
if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && [ -f go.mod ]; then echo "[cwci-gha-warm] Pre-compiling Go build cache (compile-only, no test execution)..."; (timeout 120 go test -run=^$ ./... >/dev/null 2>&1 || true); fi
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
mkdir -p /opt/npm-cache /opt/npm-cache/pnpm-store /opt/npm-cache/yarn && rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm
_npm_pmv=$(sed -n 's/.*"packageManager"[[:space:]]*:[[:space:]]*"npm@\([0-9][0-9.]*\).*/\1/p' package.json 2>/dev/null | head -n1 || true); if [ -n "$_npm_pmv" ] && [ "$(npm --version 2>/dev/null || true)" != "$_npm_pmv" ]; then timeout 60 npm install -g "npm@${_npm_pmv}" --cache /opt/npm-cache --registry=https://registry.npmjs.org || timeout 60 npm install -g "npm@${_npm_pmv}" --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi
export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_store_dir=/opt/npm-cache/pnpm-store PNPM_CONFIG_STORE_DIR=/opt/npm-cache/pnpm-store PNPM_STORE_DIR=/opt/npm-cache/pnpm-store pnpm_config_minimum_release_age=0
if [ "${CWCI_NPM_ALREADY_WARMED:-0}" != "1" ] || [ "${CWCI_WARM_DELTA:-0}" = "1" ]; then export npm_config_registry=https://registry.npmjs.org NPM_CONFIG_REGISTRY=https://registry.npmjs.org; _npm_warmed_dirs=''; for _nl in $(find . -maxdepth 5 -name package-lock.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 16); do _ndir=$(dirname "$_nl"); _npm_warmed_dirs="$_npm_warmed_dirs $_ndir "; (cd "$_ndir" && { timeout 240 npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmjs.org; _nrc=$?; if [ "$_nrc" -ne 0 ] && [ "$_nrc" -ne 124 ]; then timeout 240 npm install --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi; if [ "https://registry.npmjs.org" != "https://registry.npmjs.org" ] && grep -ql 'registry.npmjs.org' package-lock.json 2>/dev/null; then timeout 180 npm ci --ignore-scripts --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi; }); done; for _pj in $(find . -maxdepth 4 -name package.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' -not -path '*/docs/*' -not -path '*/examples/*' 2>/dev/null | sort | head -n 6); do _pjd=$(dirname "$_pj"); case "$_npm_warmed_dirs" in *" $_pjd "*) continue ;; esac; [ -f "$_pjd/pnpm-lock.yaml" ] || [ -f "$_pjd/yarn.lock" ] || [ -f "$_pjd/bun.lock" ] || [ -f "$_pjd/bun.lockb" ] && continue; [ -f pnpm-lock.yaml ] || [ -f yarn.lock ] || [ -f bun.lock ] || [ -f bun.lockb ] && continue; (cd "$_pjd" && timeout 240 npm install --ignore-scripts --no-audit --no-fund --cache /opt/npm-cache --registry=https://registry.npmjs.org || true); done; if grep -rql 'node-gyp' .github/workflows package.json 2>/dev/null; then timeout 60 npm cache add node-gyp --cache /opt/npm-cache --registry=https://registry.npmjs.org || true; fi; fi
echo '[cwci-gha-warm] Installing Bun and warming bun cache...'
mkdir -p /opt/npm-cache/bun /opt/eco-cache/bun && export BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun
if [ ! -x /opt/eco-cache/bun/bun ]; then (timeout 90 npm install -g --prefix /opt/eco-cache/bun-global --registry=https://registry.npmjs.org bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || (timeout 90 npm install -g --prefix /opt/eco-cache/bun-global bun && ln -sfn /opt/eco-cache/bun-global/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || (curl -fsSL https://bun.sh/install | BUN_INSTALL=/opt/eco-cache/bun-root bash && ln -sfn /opt/eco-cache/bun-root/bin/bun /opt/eco-cache/bun/bun && ln -sfn /opt/eco-cache/bun/bun /usr/local/bin/bun) || true; fi
export PATH="/opt/eco-cache/bun:$PATH"
if command -v bun >/dev/null 2>&1; then for _bl in $(find . -maxdepth 3 \( -name bun.lock -o -name bun.lockb \) -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do _bdir=$(dirname "$_bl"); (cd "$_bdir" && (timeout 150 bun install --frozen-lockfile || timeout 150 bun install || true)); done; fi
for _z3s in ./tools/get-z3.sh ./scripts/get-z3.sh; do if [ -f "$_z3s" ]; then (timeout 120 bash "$_z3s" || true); for _zb in ./z3 ./source/z3 ./tools/z3; do if [ -x "$_zb" ]; then cp -f "$_zb" /usr/local/bin/z3 && chmod +x /usr/local/bin/z3; fi; done; fi; done
if [ -f Makefile ] && grep -qE '^bin/[A-Za-z0-9_.-]+:' Makefile 2>/dev/null; then mkdir -p /opt/cwci-make-bin; for _mt in $(grep -oE '^bin/[A-Za-z0-9_.-]+:' Makefile | cut -d: -f1 | head -n 5); do (timeout 120 make "$_mt" || true); [ -f "$_mt" ] && cp -f "$_mt" /opt/cwci-make-bin/ && chmod +x "/opt/cwci-make-bin/$(basename "$_mt")" || true; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then echo '[cwci-gha-warm] Executing extracted workflow setup/install steps...'; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'cd agent && npm ci' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'cd cli && npm ci' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'cd web && bun install --frozen-lockfile' || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'cd backend && go mod download' || true); fi
if [ ! -x /opt/eco-cache/bun/bun ] && [ -x /root/.bun/bin/bun ]; then mkdir -p /opt/eco-cache/bun && cp -fL /root/.bun/bin/bun /opt/eco-cache/bun/bun && chmod +x /opt/eco-cache/bun/bun; fi
if [ ! -x /opt/eco-cache/pnpm/pnpm ] && command -v pnpm >/dev/null 2>&1; then mkdir -p /opt/eco-cache/pnpm && ln -sfn "$(command -v pnpm)" /opt/eco-cache/pnpm/pnpm || true; fi
exit 0
