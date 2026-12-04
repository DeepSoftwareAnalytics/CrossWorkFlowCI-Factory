#!/bin/bash
set -euo pipefail
logs=/logs/verifier
mkdir -p "$logs"
printf '0\n' > "$logs/reward.txt"
run_job() (
    set -euo pipefail
    major=$1
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    export HOME="$work/home" JAVA_HOME="/jdks/$major" LANG=C.UTF-8 LC_ALL=C.UTF-8 CI=true
    export PATH="$JAVA_HOME/bin:/usr/local/bin:/usr/bin:/bin"
    export MAVEN_OPTS="-Duser.home=$HOME -XX:ActiveProcessorCount=3"
    mkdir -p "$work/src" "$HOME/.m2" "$work/repository"
    cp -a /app/. "$work/src/"
    cp -R /frozen/. "$work/repository/"
    printf '<toolchains><toolchain><type>jdk</type><provides><version>%s</version><vendor>temurin</vendor></provides><configuration><jdkHome>%s</jdkHome></configuration></toolchain></toolchains>\n' "$major" "$JAVA_HOME" > "$HOME/.m2/toolchains.xml"
    cd "$work/src"
    java -version
    /maven/bin/mvn --version
    args=(-o -B -s /settings.xml "-Dmaven.repo.local=$work/repository")
    if [[ -f /frozen-pmd.xml ]]; then args+=(-Dpmd.url=file:///frozen-pmd.xml); fi
    /maven/bin/mvn "${args[@]}" install --file pom.xml
)
success=1
_cwci_clean_runtime_artifacts() {
  # Remove untracked runtime test debris (.db/.sqlite*/.wal/.shm/.pid) left by agent self-tests
  # without touching Git-tracked files, baseline fixtures, or pre-warmed caches.
  while IFS= read -r -d '' _art; do
    _rel="${_art#./}"
    if [[ -f /opt/.cwci-initial-artifacts.txt ]] && grep -Fxq -- "$_rel" /opt/.cwci-initial-artifacts.txt 2>/dev/null; then
      continue
    fi
    if [[ -d .git ]] && command -v git >/dev/null 2>&1 && git ls-files --error-unmatch -- "$_rel" >/dev/null 2>&1; then
      continue
    fi
    rm -f -- "$_art"
  done < <(find . \( -name node_modules -o -name target -o -name .venv -o -name venv -o -name .nuxt -o -name .next -o -name vendor -o -name .git -o -name .cargo -o -name .gradle -o -name .m2 \) -prune -o -type f \( -name '*.db' -o -name '*.db-wal' -o -name '*.db-shm' -o -name '*.db-journal' -o -name '*.sqlite' -o -name '*.sqlite3' -o -name '*.sqlite-wal' -o -name '*.sqlite-shm' -o -name '*.sqlite3-wal' -o -name '*.sqlite3-shm' -o -name '*.wal' -o -name '*.shm' -o -name '*.pid' \) -print0 2>/dev/null)
}
for jdk in 21 25; do
    set +e
    run_job "$jdk" > "$logs/java-$jdk.log" 2>&1
    result=$?
    set -e
    printf '%s\n' "$result" > "$logs/java-$jdk.exit"
    if [[ "$result" != 0 ]]; then success=0; fi
done
printf '%s\n' "$success" > "$logs/reward.txt"
