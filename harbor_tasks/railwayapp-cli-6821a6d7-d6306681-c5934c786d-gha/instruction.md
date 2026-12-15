# Repair the failing CI checks in railwayapp/cli

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lints** — `.github/workflows/ci.yml` · Job ID `142027277763` · **failure** · Full log `/ci_context/logs/142027277763.log`

- **Check** — `.github/workflows/ci.yml` · Job ID `142027278244` · **success**

- **Installer (POSIX sh)** — `.github/workflows/ci.yml` · Job ID `142027278282` · **success**

- **Release build (i686-pc-windows-gnu)** — `.github/workflows/ci.yml` · Job ID `142027278298` · **success**

- **Tests (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `142027278352` · **failure** · Full log `/ci_context/logs/142027278352.log`

- **Tests (windows-latest)** — `.github/workflows/ci.yml` · Job ID `142027278424` · **cancelled**

- **Tests (macos-latest)** — `.github/workflows/ci.yml` · Job ID `142027278466` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

