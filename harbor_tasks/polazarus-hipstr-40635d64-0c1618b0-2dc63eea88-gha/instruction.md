# Repair the failing CI checks in polazarus/hipstr

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint** — `.github/workflows/basic.yml` · Job ID `143858516849` · **success**

- **build (windows-latest, stable)** — `.github/workflows/basic.yml` · Job ID `143858517015` · **success**

- **build (ubuntu-latest, nightly)** — `.github/workflows/basic.yml` · Job ID `143858517178` · **success**

- **build (ubuntu-latest, stable)** — `.github/workflows/basic.yml` · Job ID `143858517228` · **failure** · Full log `/ci_context/logs/143858517228.log`

- **msrv** — `.github/workflows/basic.yml` · Job ID `143858517231` · **failure** · Full log `/ci_context/logs/143858517231.log`

- **build (macos-latest, stable)** — `.github/workflows/basic.yml` · Job ID `143858517310` · **success**

- **semver-check** — `.github/workflows/basic.yml` · Job ID `143858517518` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

