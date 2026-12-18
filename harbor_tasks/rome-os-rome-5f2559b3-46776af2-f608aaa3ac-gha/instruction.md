# Repair the failing CI checks in rome-os/rome

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **layout-invariants** — `.github/workflows/ci.yml` · Job ID `152069318029` · **success**

- **unit-tests-rest** — `.github/workflows/ci.yml` · Job ID `152069318425` · **success**

- **db-schema** — `.github/workflows/ci.yml` · Job ID `152069318576` · **success**

- **unit-tests-web** — `.github/workflows/ci.yml` · Job ID `152069318635` · **failure** · Full log `/ci_context/logs/152069318635.log`

- **integration-tests** — `.github/workflows/ci.yml` · Job ID `152069318676` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `152069318685` · **success**

- **unit-tests-core** — `.github/workflows/ci.yml` · Job ID `152069319418` · **success**

- **e2e-tests** — `.github/workflows/ci.yml` · Job ID `152074128237` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

