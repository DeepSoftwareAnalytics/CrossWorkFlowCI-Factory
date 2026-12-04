#!/usr/bin/env bash
# Populate offline Runner.Client runtime + Node 20 + official GitHub Actions mirrors on /mnt/sda.
set -euo pipefail

RT="${CWCI_GHA_ROOT:-/mnt/sda/home/jiangty9/CrossWorkflowCIBench/gha-runtime}"
WORK="${CWCI_GHA_WORK_ROOT:-/mnt/sda/home/jiangty9/CrossWorkflowCIBench/gha-work}"
RUNNER_SERVER_VERSION="${RUNNER_SERVER_VERSION:-v3.14.0}"
NODE20_VERSION="${NODE20_VERSION:-v20.19.0}"

mkdir -p "$RT/bin/runner_server" "$RT/bin/node20" "$RT/bin/airgap_docker_shim" \
         "$RT/mirrors/tarballs" "$RT/mirrors/actions" "$WORK"

# 1. fast_innodb.cnf for MariaDB/MySQL service containers
cat > "$RT/bin/fast_innodb.cnf" <<'EOF'
[mysqld]
innodb_flush_log_at_trx_commit = 0
innodb_doublewrite = 0
sync_binlog = 0
EOF
cp -f "$RT/bin/fast_innodb.cnf" "$WORK/fast_innodb.cnf"
chmod 644 "$RT/bin/fast_innodb.cnf" "$WORK/fast_innodb.cnf"

# 2. Official ChristopherHX/runner.server (self-contained Linux x64)
if [[ ! -x "$RT/bin/runner_server/Runner.Client" ]]; then
  echo "[setup] Downloading runner.server ${RUNNER_SERVER_VERSION}..."
  TMP_RS="$WORK/.dl_runner_server.tar.gz"
  curl -fsSL "https://github.com/ChristopherHX/runner.server/releases/download/${RUNNER_SERVER_VERSION}/runner.server-linux-x64.tar.gz" -o "$TMP_RS"
  tar -xzf "$TMP_RS" -C "$RT/bin/runner_server"
  rm -f "$TMP_RS"
  chmod +x "$RT/bin/runner_server/Runner.Client" "$RT/bin/runner_server/Runner.Server" 2>/dev/null || true
fi
echo "[setup] Runner.Client ready: $RT/bin/runner_server/Runner.Client"

# 3. Official Node 20 Linux x64 runtime (mounted into child job containers as /__e/node20)
if [[ ! -x "$RT/bin/node20/bin/node" ]]; then
  echo "[setup] Downloading Node ${NODE20_VERSION} Linux x64..."
  TMP_N="$WORK/.dl_node20.tar.xz"
  curl -fsSL "https://nodejs.org/dist/${NODE20_VERSION}/node-${NODE20_VERSION}-linux-x64.tar.xz" -o "$TMP_N"
  tar -xJf "$TMP_N" --strip-components=1 -C "$RT/bin/node20"
  rm -f "$TMP_N"
fi
echo "[setup] Node 20 ready: $("$RT/bin/node20/bin/node" -v)"

# 4. Pre-mirror core official GitHub Actions tarballs (+ zipballs) and unpacked repos
mirror_action() {
  local owner="$1" repo="$2" ref="$3" unpack="${4:-0}"
  shift 4 || true
  local aliases=("$@")
  local dst_dir="$RT/mirrors/tarballs/$owner/$repo"
  mkdir -p "$dst_dir"
  local tgz="$dst_dir/${ref}.tar.gz"
  if [[ ! -s "$tgz" ]]; then
    echo "[setup] Mirroring ${owner}/${repo}@${ref}..."
    curl -fsSL "https://github.com/${owner}/${repo}/archive/refs/tags/${ref}.tar.gz" -o "$tgz" \
      || curl -fsSL "https://github.com/${owner}/${repo}/archive/refs/heads/${ref}.tar.gz" -o "$tgz"
  fi
  for al in "${aliases[@]}"; do
    if [[ ! -e "$dst_dir/${al}.tar.gz" ]]; then
      ln -sf "${ref}.tar.gz" "$dst_dir/${al}.tar.gz"
    fi
  done
  if [[ "$unpack" == "1" ]]; then
    local act_dir="$RT/mirrors/actions/${owner}__${repo}__${ref}"
    if [[ ! -f "$act_dir/action.yml" && ! -f "$act_dir/action.yaml" ]]; then
      rm -rf "$act_dir"
      mkdir -p "$act_dir"
      tar -xzf "$tgz" --strip-components=1 -C "$act_dir"
    fi
  fi
}

mirror_action actions checkout v4 1 v2 v3 v5 v6 main
mirror_action actions upload-artifact v4 1 v3 v5 v6 main
mirror_action actions download-artifact v4 1 v3 v5 v6 main
mirror_action actions cache v4 1 v2 v3 v5 main
mirror_action actions setup-node v4 0 v3 v5 main
mirror_action actions setup-go v5 0 v3 v4 v6 main
mirror_action actions setup-python v5 0 v3 v4 v6 main
mirror_action actions setup-java v4 0 v3 v5 main
mirror_action dtolnay rust-toolchain master 0 stable nightly beta v1
mirror_action Swatinem rust-cache v2 0 v1 main
mirror_action dorny paths-filter v3 0 v2 main
mirror_action actions github-script v7 0 v6 main

echo "[setup] Offline GHA runtime ready at $RT"
ls -la "$RT/bin/runner_server/Runner.Client" "$RT/bin/node20/bin/node" "$RT/mirrors/actions"
