#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://proxy.golang.org,https://mirrors.aliyun.com/goproxy/,direct
export GOSUMDB=sum.golang.google.cn GOTOOLCHAIN=auto
export npm_config_registry=https://registry.npmjs.org NPM_CONFIG_REGISTRY=https://registry.npmjs.org
export PIP_INDEX_URL=https://mirrors.nju.edu.cn/pypi/web/simple
export UV_DEFAULT_INDEX=https://mirrors.nju.edu.cn/pypi/web/simple
export PIP_EXTRA_INDEX_URL=https://pypi.org/simple
export UV_EXTRA_INDEX_URL=https://pypi.org/simple
export YARN_NPM_REGISTRY_SERVER=https://registry.npmjs.org
mkdir -p /root/.cargo
cat <<'CARGO_CFG' > /root/.cargo/config.toml
[source.crates-io]
replace-with = 'mirror'
[source.mirror]
registry = "sparse+https://mirror.nju.edu.cn/crates.io-index/"
[net]
git-fetch-with-cli = true
CARGO_CFG
export PIP_PREFER_BINARY=1 PIP_RETRIES=2 PIP_DEFAULT_TIMEOUT=15 UV_HTTP_TIMEOUT=30 UV_HTTP_RETRIES=2 PYO3_USE_ABI3_FORWARD_COMPATIBILITY=1 CARGO_NET_RETRY=2 CARGO_HTTP_TIMEOUT=30 NPM_CONFIG_FETCH_RETRIES=2 NPM_CONFIG_FETCH_RETRY_MINTIMEOUT=2000 NPM_CONFIG_FETCH_RETRY_MAXTIMEOUT=10000 NPM_CONFIG_FETCH_TIMEOUT=20000
echo '[cwci-gha-warm] Warming Go modules...'
if [ -n "${GOTMPDIR:-}" ] && ! { mkdir -p -- "$GOTMPDIR" && [ -w "$GOTMPDIR" ]; }; then unset GOTMPDIR; fi
export GOPATH=/go GOMODCACHE=/go/pkg/mod GOCACHE=/opt/go-build-cache
if [ "${CWCI_GO_ALREADY_WARMED:-0}" != "1" ] || [ "${CWCI_WARM_DELTA:-0}" = "1" ]; then for _gm in $(find . -maxdepth 4 -name go.mod -not -path '*/vendor/*' -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/testdata/*' 2>/dev/null | sort | head -n 16); do _gd=$(dirname "$_gm"); (cd "$_gd" && { timeout 240 go mod download || GOPROXY=https://proxy.golang.org,direct timeout 240 go mod download || true; if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then timeout 90 go list -e -deps -test ./... >/dev/null 2>&1 || true; fi; }); done; fi
if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && [ -f go.mod ]; then echo "[cwci-gha-warm] Pre-compiling Go build cache (compile-only, no test execution)..."; (timeout 120 go test -run=^$ ./... >/dev/null 2>&1 || true); fi
echo '[cwci-gha-warm] Warming Cargo crates...'
export RUSTUP_DIST_SERVER=https://mirrors.nju.edu.cn/rustup RUSTUP_UPDATE_ROOT=https://mirrors.nju.edu.cn/rustup/rustup
if [ -d /usr/local/rustup ] && [ ! -e /root/.rustup ]; then ln -s /usr/local/rustup /root/.rustup || true; fi
export RUSTUP_HOME="${RUSTUP_HOME:-/usr/local/rustup}"
_r_tc=$(ls -d /usr/local/rustup/toolchains/*-x86_64-unknown-linux-gnu 2>/dev/null | grep -v '/stable-' | head -n 1); if [ -n "$_r_tc" ] && [ ! -e /usr/local/rustup/toolchains/stable ]; then (rustup toolchain link stable "$_r_tc" 2>/dev/null || ln -sfn "$_r_tc" /usr/local/rustup/toolchains/stable-x86_64-unknown-linux-gnu); fi
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && command -v rustup >/dev/null 2>&1; then (timeout 120 rustup component add rustfmt clippy || true); for _wtgt in wasm32-unknown-unknown wasm32-wasip1 wasm32-wasip2 wasm32-wasi; do if grep -rq "$_wtgt" Makefile .github Cargo.toml 2>/dev/null; then (timeout 120 rustup target add "$_wtgt" || true); fi; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ] && grep -rqE 'llvm-cov|grcov|tarpaulin' .github/workflows 2>/dev/null; then (timeout 120 rustup component add llvm-tools-preview || true); fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ] && command -v rustup >/dev/null 2>&1; then for _rtf in $(find . -maxdepth 3 \( -name rust-toolchain.toml -o -name rust-toolchain \) -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort | head -n 6); do _rtc=$(sed -n 's/^[[:space:]]*channel[[:space:]]*=[[:space:]]*["\x27]\([^"\x27]*\)["\x27].*/\1/p' "$_rtf" 2>/dev/null | head -n1 || true); if [ -z "$_rtc" ] && [ "$(basename "$_rtf")" = "rust-toolchain" ]; then _rtc=$(grep -vE '^[[:space:]]*(#|$)' "$_rtf" 2>/dev/null | head -n1 | tr -d '[:space:]' || true); fi; if [ -n "$_rtc" ] && [ "$_rtc" != "stable" ]; then (RUSTUP_DIST_SERVER=https://rsproxy.cn RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup timeout 180 rustup toolchain install "$_rtc" --profile minimal --component rustfmt clippy || RUSTUP_DIST_SERVER= RUSTUP_UPDATE_ROOT= timeout 180 rustup toolchain install "$_rtc" --profile minimal --component rustfmt clippy || true); fi; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ] && (grep -rqE 'toolchain:[[:space:]]*.?nightly|\+nightly|rust-toolchain@nightly' .github/workflows Makefile justfile 2>/dev/null || grep -qE 'unstable_features|format_code_in_doc_comments|^ignore[[:space:]]*=' rustfmt.toml .rustfmt.toml 2>/dev/null); then (RUSTUP_DIST_SERVER=https://rsproxy.cn RUSTUP_UPDATE_ROOT=https://rsproxy.cn/rustup timeout 180 rustup toolchain install nightly --profile minimal --component rustfmt || RUSTUP_DIST_SERVER= RUSTUP_UPDATE_ROOT= timeout 180 rustup toolchain install nightly --profile minimal --component rustfmt || true); fi
for _ctoml in $(find . -maxdepth 4 -name Cargo.toml -not -path '*/target/*' -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | sort | head -n 8); do _cdir=$(dirname "$_ctoml"); if [ "$_cdir" = "." ] || [ -f "$_cdir/Cargo.lock" ] || grep -q '^\[workspace\]' "$_ctoml" 2>/dev/null; then (cd "$_cdir" && { timeout 300 cargo fetch --locked; _crc=$?; [ "$_crc" -eq 0 ] || [ "$_crc" -eq 124 ] || timeout 240 cargo fetch || true; if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then timeout 90 cargo metadata --format-version=1 >/dev/null 2>&1 || true; fi; }); fi; done
if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ "${CWCI_WARM_DELTA:-0}" != "1" ] && [ -f Cargo.toml ]; then echo "[cwci-gha-warm] Pre-compiling Cargo dependency cache into /opt/cargo-target (compile-only, no test execution)..."; mkdir -p /opt/cargo-target && { CARGO_TARGET_DIR=/opt/cargo-target timeout 120 cargo check --tests --workspace >/dev/null 2>&1; _ccrc=$?; [ "$_ccrc" -eq 0 ] || [ "$_ccrc" -eq 124 ] || CARGO_TARGET_DIR=/opt/cargo-target timeout 120 cargo check --tests >/dev/null 2>&1 || true; }; fi
if ! command -v cargo-deny >/dev/null 2>&1; then mkdir -p /root/.cargo/bin; (curl -fsSL https://github.com/EmbarkStudios/cargo-deny/releases/download/0.16.2/cargo-deny-0.16.2-x86_64-unknown-linux-musl.tar.gz | tar -xz -C /tmp && cp -f /tmp/cargo-deny-*/cargo-deny /root/.cargo/bin/cargo-deny && chmod +x /root/.cargo/bin/cargo-deny && ln -sf /root/.cargo/bin/cargo-deny /usr/local/bin/cargo-deny && rm -rf /tmp/cargo-deny-*) || (timeout 180 cargo install --locked cargo-deny || true); fi
for _z3s in ./tools/get-z3.sh ./scripts/get-z3.sh; do if [ -f "$_z3s" ]; then (timeout 120 bash "$_z3s" || true); for _zb in ./z3 ./source/z3 ./tools/z3; do if [ -x "$_zb" ]; then cp -f "$_zb" /usr/local/bin/z3 && chmod +x /usr/local/bin/z3; fi; done; fi; done
if [ -f Makefile ] && grep -qE '^bin/[A-Za-z0-9_.-]+:' Makefile 2>/dev/null; then mkdir -p /opt/cwci-make-bin; for _mt in $(grep -oE '^bin/[A-Za-z0-9_.-]+:' Makefile | cut -d: -f1 | head -n 5); do (timeout 120 make "$_mt" || true); [ -f "$_mt" ] && cp -f "$_mt" /opt/cwci-make-bin/ && chmod +x "/opt/cwci-make-bin/$(basename "$_mt")" || true; done; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then echo '[cwci-gha-warm] Executing extracted workflow setup/install steps...'; fi
if [ "${CWCI_WARM_DELTA:-0}" != "1" ]; then (npm_config_registry=https://registry.npmjs.org UV_PYTHON_DOWNLOADS=automatic timeout 180 bash -c 'go install github.com/rhysd/actionlint/cmd/actionlint@v1.7.7' || true); fi
if [ ! -x /opt/eco-cache/bun/bun ] && [ -x /root/.bun/bin/bun ]; then mkdir -p /opt/eco-cache/bun && cp -fL /root/.bun/bin/bun /opt/eco-cache/bun/bun && chmod +x /opt/eco-cache/bun/bun; fi
if [ ! -x /opt/eco-cache/pnpm/pnpm ] && command -v pnpm >/dev/null 2>&1; then mkdir -p /opt/eco-cache/pnpm && ln -sfn "$(command -v pnpm)" /opt/eco-cache/pnpm/pnpm || true; fi
exit 0
