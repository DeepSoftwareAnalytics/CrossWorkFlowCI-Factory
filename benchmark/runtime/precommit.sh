set -eu
export PATH=/tmp/venv/bin:/inputs/bin:$PATH HOME=/tmp/home CI=true
export PIP_NO_INDEX=1 PIP_FIND_LINKS=/inputs/tools/wheels PIP_DISABLE_PIP_VERSION_CHECK=1
export npm_config_offline=true npm_config_fund=false npm_config_audit=false npm_config_update_notifier=false
export PRE_COMMIT_NO_CONCURRENCY=1
export PRE_COMMIT_HOME=/tmp/hook-cache npm_config_cache=/tmp/npm-cache
mkdir -p /tmp/src /tmp/home
snapshot=$1
if [ "$snapshot" = candidate ]; then snapshot=bad; fi
tar --strip-components=1 -xzf "/inputs/$snapshot.tar.gz" -C /tmp/src
if [ "$1" = candidate ]; then
  cp /inputs/candidate.json /tmp/src/src/schemas/json/pnpm-workspace.json
fi
cp -R /inputs/npm-cache /tmp/npm-cache
python3 -m venv /tmp/venv
python3 -m pip -q install --upgrade pip
python3 -m pip -q install --upgrade pre-commit
git config --global user.name Replay
git config --global user.email replay@localhost
git config --global protocol.file.allow always
for spec in 'prettier rbubley/mirrors-prettier' 'codespell codespell-project/codespell'; do
 set -- $spec
 git config --global --add safe.directory "/inputs/repos/$1.git"
 git config --global url."file:///inputs/repos/$1.git".insteadOf "https://github.com/$2"
done
cd /tmp/src
git init -q
git add -f --all
git commit -qm "Exact source tree for pre-commit run"
echo "TRACKED $(git ls-files | wc -l)"
python3 --version
pre-commit --version
if pre-commit run --all-files; then echo 'PASS pre-commit run --all-files'; else rc=$?; cat /tmp/hook-cache/pre-commit.log 2>/dev/null || true; exit "$rc"; fi
