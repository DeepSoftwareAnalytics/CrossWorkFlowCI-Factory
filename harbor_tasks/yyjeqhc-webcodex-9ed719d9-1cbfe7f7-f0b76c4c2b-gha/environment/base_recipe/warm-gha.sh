#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Go modules...'
if [ -f ./go.mod ]; then (cd . && timeout 300 go mod download all || timeout 300 go mod download || true); fi
echo '[cwci-gha-warm] Warming Cargo crates...'
for _ctoml in $(find . -maxdepth 4 -name Cargo.toml -not -path '*/target/*' -not -path '*/node_modules/*' -not -path '*/.git/*' 2>/dev/null | sort); do _cdir=$(dirname "$_ctoml"); if [ "$_cdir" = "." ] || [ -f "$_cdir/Cargo.lock" ] || grep -q '^\[workspace\]' "$_ctoml" 2>/dev/null; then (cd "$_cdir" && (timeout 420 cargo fetch --locked || timeout 420 cargo fetch || true)); fi; done
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
if [ -f package-lock.json ]; then (timeout 300 npm ci --ignore-scripts || timeout 300 npm install --ignore-scripts || true); fi
exit 0
