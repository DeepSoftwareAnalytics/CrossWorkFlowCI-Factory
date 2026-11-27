set -eu
export PATH=/inputs/bin:$PATH
export HOME=/tmp/home CI=true npm_config_offline=true npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false
mkdir -p /tmp/src /tmp/home
snapshot=$1
if [ "$snapshot" = candidate ]; then snapshot=bad; fi
tar --strip-components=1 -xzf "/inputs/$snapshot.tar.gz" -C /tmp/src
if [ "$1" = candidate ]; then
  cp /inputs/candidate.json /tmp/src/src/schemas/json/pnpm-workspace.json
fi
cp -R /inputs/npm-cache /tmp/npm-cache
export npm_config_cache=/tmp/npm-cache
cd /tmp/src
for cmd in 'npm clean-install' 'npm run typecheck' 'npm run eslint' 'node ./cli.js check' 'node ./cli.js coverage'; do
 echo "START $cmd"
 if sh -c "$cmd" > /tmp/step.log 2>&1; then
  echo "PASS $cmd"
 else
  rc=$?; tail -17 /tmp/step.log; echo "FAIL $cmd rc=$rc"; exit "$rc"
 fi
done

if [ "$1" = candidate ]; then
  cp /inputs/contract.cjs .benchmark-contract.cjs
  node .benchmark-contract.cjs
fi
