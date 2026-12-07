#!/usr/bin/env bash
set -uo pipefail
export DEBIAN_FRONTEND=noninteractive
export GOPROXY=https://goproxy.cn,https://proxy.golang.org,direct
export GOSUMDB=off
export npm_config_registry=https://registry.npmmirror.com
export YARN_NPM_REGISTRY_SERVER=https://registry.npmmirror.com
echo '[cwci-gha-warm] Warming Go modules...'
if [ -f ./go.mod ]; then (cd . && (timeout 150 go mod download all || timeout 150 go mod download || true)); fi
if [ -f tools/apipublish/go.mod ]; then (cd tools/apipublish && (timeout 150 go mod download all || timeout 150 go mod download || true)); fi
if [ -f tools/apiref/go.mod ]; then (cd tools/apiref && (timeout 150 go mod download all || timeout 150 go mod download || true)); fi
if [ "${CWCI_GHA_PRECOMPILE_DEPS:-1}" = "1" ] && [ -f go.mod ]; then echo "[cwci-gha-warm] Pre-compiling Go build cache (compile-only, no test execution)..."; (timeout 120 go test -run=^$ ./... >/dev/null 2>&1 || true); fi
for _z3s in ./tools/get-z3.sh ./scripts/get-z3.sh; do if [ -f "$_z3s" ]; then (timeout 120 bash "$_z3s" || true); for _zb in ./z3 ./source/z3 ./tools/z3; do if [ -x "$_zb" ]; then cp -f "$_zb" /usr/local/bin/z3 && chmod +x /usr/local/bin/z3; fi; done; fi; done
if [ -f Makefile ] && grep -qE '^bin/[A-Za-z0-9_.-]+:' Makefile 2>/dev/null; then mkdir -p /opt/cwci-make-bin; for _mt in $(grep -oE '^bin/[A-Za-z0-9_.-]+:' Makefile | cut -d: -f1 | head -n 5); do (timeout 120 make "$_mt" || true); [ -f "$_mt" ] && cp -f "$_mt" /opt/cwci-make-bin/ && chmod +x "/opt/cwci-make-bin/$(basename "$_mt")" || true; done; fi
exit 0
