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
for jdk in 21 25; do
    set +e
    run_job "$jdk" > "$logs/java-$jdk.log" 2>&1
    result=$?
    set -e
    printf '%s\n' "$result" > "$logs/java-$jdk.exit"
    if [[ "$result" != 0 ]]; then success=0; fi
done
printf '%s\n' "$success" > "$logs/reward.txt"
