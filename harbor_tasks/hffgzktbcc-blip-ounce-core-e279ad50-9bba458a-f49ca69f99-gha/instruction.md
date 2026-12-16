# Repair the failing CI checks in hffgzktbcc-blip/ounce-core

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **GPU presentation feature (windows-latest)** — `.github/workflows/ci.yml` · Job ID `123341140677` · **failure** · Full log `/ci_context/logs/123341140677.log`

- **Tier-4 native code (macos-latest)** — `.github/workflows/ci.yml` · Job ID `123341140921` · **failure** · Full log `/ci_context/logs/123341140921.log`

- **GPU presentation feature (macos-latest)** — `.github/workflows/ci.yml` · Job ID `123341140947` · **failure** · Full log `/ci_context/logs/123341140947.log`

- **GPU presentation feature (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `123341140963` · **failure** · Full log `/ci_context/logs/123341140963.log`

- **Tier-4 native code (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `123341140968` · **failure** · Full log `/ci_context/logs/123341140968.log`

- **Test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `123341140986` · **failure** · Full log `/ci_context/logs/123341140986.log`

- **Test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `123341141049` · **failure** · Full log `/ci_context/logs/123341141049.log`

- **Tier-4 native code (windows-latest)** — `.github/workflows/ci.yml` · Job ID `123341141079` · **failure** · Full log `/ci_context/logs/123341141079.log`

- **Test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `123341141173` · **failure** · Full log `/ci_context/logs/123341141173.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

