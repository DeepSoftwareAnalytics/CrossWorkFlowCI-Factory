#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Node/pnpm/yarn caches...'
mkdir -p /opt/npm-cache /opt/npm-cache/pnpm-store /opt/npm-cache/yarn && rm -rf /root/.npm && ln -sfn /opt/npm-cache /root/.npm
export pnpm_config_manage_package_manager_versions=false PNPM_CONFIG_MANAGE_PACKAGE_MANAGER_VERSIONS=false pnpm_config_store_dir=/opt/npm-cache/pnpm-store PNPM_CONFIG_STORE_DIR=/opt/npm-cache/pnpm-store pnpm_config_minimum_release_age=0
for _nl in $(find . -maxdepth 3 -name package-lock.json -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do _ndir=$(dirname "$_nl"); (cd "$_ndir" && (timeout 150 npm ci --ignore-scripts --cache /opt/npm-cache || timeout 150 npm install --ignore-scripts --cache /opt/npm-cache || true)); done
echo '[cwci-gha-warm] Installing Bun and warming bun cache...'
mkdir -p /opt/npm-cache/bun && export BUN_INSTALL_CACHE_DIR=/opt/npm-cache/bun
if ! command -v bun >/dev/null 2>&1; then (timeout 90 npm install -g bun || true); fi
if command -v bun >/dev/null 2>&1; then for _bl in $(find . -maxdepth 3 \( -name bun.lock -o -name bun.lockb \) -not -path '*/node_modules/*' -not -path '*/.git/*' -not -path '*/target/*' 2>/dev/null | sort); do _bdir=$(dirname "$_bl"); (cd "$_bdir" && (timeout 150 bun install --frozen-lockfile || timeout 150 bun install || true)); done; fi
exit 0
