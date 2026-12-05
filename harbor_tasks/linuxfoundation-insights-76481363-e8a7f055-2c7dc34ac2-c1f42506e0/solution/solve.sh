#!/bin/bash
set -eu
patch=$(realpath "$(dirname "$0")/reference.patch")
cd /app
git apply --check "$patch"
git apply "$patch"
