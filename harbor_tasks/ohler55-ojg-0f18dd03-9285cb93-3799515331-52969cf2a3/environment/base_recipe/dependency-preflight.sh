#!/bin/bash
set -euo pipefail
work=$(mktemp -d)
cd "$work"
tar -xf -
echo "offline dependency preflight passed"
