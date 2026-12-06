#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Go modules...'
if [ -f ./go.mod ]; then (cd . && timeout 300 go mod download all || timeout 300 go mod download || true); fi
if [ -f tests/go.mod ]; then (cd tests && timeout 300 go mod download all || timeout 300 go mod download || true); fi
exit 0
