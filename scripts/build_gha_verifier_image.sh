#!/usr/bin/env bash
# Build the shared Harbor 1.4 Separate-Verifier image `cwci/gha-verifier:v1` inside the collection DinD.
# Uses /mnt/sda for staging (never writes large temp directories to /tmp).
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RT="${CWCI_GHA_ROOT:-/mnt/sda/home/jiangty9/CrossWorkflowCIBench/gha-runtime}"
WORK="${CWCI_GHA_WORK_ROOT:-/mnt/sda/home/jiangty9/CrossWorkflowCIBench/gha-work}"
IMG_BACKUP_DIR="${HARDCI_IMAGE_ARCHIVE_DIR:-/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images}"
DOCKER_HOST_TARGET="${DOCKER_HOST:-unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock}"
IMAGE_TAG="${1:-cwci/gha-verifier:v1}"

export DOCKER_HOST="$DOCKER_HOST_TARGET"
mkdir -p "$WORK" "$IMG_BACKUP_DIR"

# Prefer static Docker CLI extracted from DinD if available, else host /usr/bin/docker
DOCKER_CLI="$RT/bin/docker"
if [[ ! -x "$DOCKER_CLI" ]]; then
  if docker --host unix:///var/run/docker.sock inspect hardci-dind-jiangty9 >/dev/null 2>&1; then
    docker --host unix:///var/run/docker.sock cp hardci-dind-jiangty9:/usr/local/bin/docker "$DOCKER_CLI"
    chmod +x "$DOCKER_CLI"
  else
    cp /usr/bin/docker "$DOCKER_CLI"
    chmod +x "$DOCKER_CLI"
  fi
fi

for req in "$RT/bin/runner_server/Runner.Client" "$RT/bin/node20/bin/node" "$RT/mirrors/tarballs" "$RT/mirrors/actions" "$DOCKER_CLI"; do
  if [[ ! -e "$req" ]]; then
    echo "ERROR: missing required runtime asset: $req" >&2
    exit 1
  fi
done

STAGE="$(mktemp -d "$WORK/.build_verifier_XXXXXX")"
trap 'rm -rf "$STAGE"' EXIT

mkdir -p "$STAGE/opt_gha/bin" "$STAGE/opt_gha/mirrors" "$STAGE/pkg"
cp -a "$DOCKER_CLI" "$STAGE/docker_cli"
cp -a "$RT/bin/runner_server" "$STAGE/opt_gha/bin/runner_server"
cp -a "$RT/bin/fast_innodb.cnf" "$STAGE/opt_gha/bin/fast_innodb.cnf"
cp -a "$RT/mirrors/tarballs" "$STAGE/opt_gha/mirrors/tarballs"
cp -a "$RT/mirrors/actions" "$STAGE/opt_gha/mirrors/actions"
cp -a "$RT/bin/node20" "$STAGE/node20"
cp -a "$ROOT/cwci/gha_engine" "$STAGE/pkg/gha_engine"

cat > "$STAGE/Dockerfile" <<'DOCKER'
FROM python:3.12-bookworm
ENV DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 \
    CWCI_GHA_ROOT=/opt/cwci_gha \
    CI_BENCH_GHA_ROOT=/opt/cwci_gha \
    CWCI_GHA_WORK_ROOT=/tmp/cwci_gha_work \
    CI_BENCH_GHA_WORK_ROOT=/tmp/cwci_gha_work \
    PYTHONPATH=/opt/cwci_pkg \
    PYTHONDONTWRITEBYTECODE=1
RUN pip install --no-cache-dir -i https://mirrors.aliyun.com/pypi/simple/ pyyaml || pip install --no-cache-dir pyyaml
COPY docker_cli /usr/bin/docker
RUN chmod +x /usr/bin/docker
COPY opt_gha /opt/cwci_gha
COPY node20 /root/.local/share/runner.server/node20
RUN ln -sfn node20 /root/.local/share/runner.server/node24
COPY pkg/gha_engine /opt/cwci_pkg/cwci/gha_engine
RUN touch /opt/cwci_pkg/cwci/__init__.py && mkdir -p /tmp/cwci_gha_work /opt/cwci_gha/bin/airgap_docker_shim
WORKDIR /opt/cwci_pkg
DOCKER

echo "[build] Building $IMAGE_TAG against $DOCKER_HOST..."
DOCKER_BUILDKIT=1 docker build --pull=false --progress=plain -t "$IMAGE_TAG" "$STAGE"
echo "[build] Built $IMAGE_TAG successfully!"

BACKUP="$IMG_BACKUP_DIR/cwci-gha-verifier-v1.tar.gz"
echo "[build] Archiving backup to $BACKUP..."
docker save "$IMAGE_TAG" | gzip -1 > "${BACKUP}.tmp"
mv -f "${BACKUP}.tmp" "$BACKUP"
ls -lh "$BACKUP"
