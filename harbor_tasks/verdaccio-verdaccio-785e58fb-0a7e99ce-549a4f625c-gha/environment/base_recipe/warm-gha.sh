#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] && [ -f pnpm-lock.yaml ]; then (command -v pnpm >/dev/null 2>&1 || corepack enable || npm install -g pnpm || true); (timeout 150 pnpm fetch --frozen-lockfile || timeout 150 pnpm fetch || true); (timeout 150 pnpm install --frozen-lockfile --ignore-scripts || timeout 150 pnpm install --ignore-scripts || true); fi
if [ "${CWCI_IN_RECORD_ONCE:-0}" != "1" ] && [ -f package-lock.json ]; then (timeout 150 npm ci --ignore-scripts || timeout 150 npm install --ignore-scripts || true); fi
exit 0
