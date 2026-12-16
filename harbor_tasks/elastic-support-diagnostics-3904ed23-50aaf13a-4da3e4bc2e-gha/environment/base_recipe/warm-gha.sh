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
if [ ! -x /opt/eco-cache/bun/bun ] && [ -x /root/.bun/bin/bun ]; then mkdir -p /opt/eco-cache/bun && cp -fL /root/.bun/bin/bun /opt/eco-cache/bun/bun && chmod +x /opt/eco-cache/bun/bun; fi
if [ ! -x /opt/eco-cache/pnpm/pnpm ] && command -v pnpm >/dev/null 2>&1; then mkdir -p /opt/eco-cache/pnpm && ln -sfn "$(command -v pnpm)" /opt/eco-cache/pnpm/pnpm || true; fi
exit 0
