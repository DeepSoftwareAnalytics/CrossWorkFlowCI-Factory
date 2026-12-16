# Repair the failing CI checks in varops/actp

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **macos-app** — `.github/workflows/ci.yml` · Job ID `133718775505` · **success**

- **test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `133718775833` · **success**

- **test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `133718775862` · **success**

- **test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `133718775887` · **success**

- **rust (windows-latest)** — `.github/workflows/ci.yml` · Job ID `133718775943` · **failure** · Full log `/ci_context/logs/133718775943.log`

- **rust (macos-latest)** — `.github/workflows/ci.yml` · Job ID `133718775955` · **success**

- **rust (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `133718775985` · **failure** · Full log `/ci_context/logs/133718775985.log`

- **generated** — `.github/workflows/ci.yml` · Job ID `133718776024` · **success**

- **build** — `.github/workflows/ci.yml` · Job ID `133718776138` · **success**

- **docker** — `.github/workflows/ci.yml` · Job ID `133718776253` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

