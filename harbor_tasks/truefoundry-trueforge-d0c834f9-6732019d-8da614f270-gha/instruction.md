# Repair the failing CI checks in truefoundry/trueforge

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Migration Order** — `.github/workflows/ci.yml` · Job ID `133872428323` · **success**

- **Detect Changes** — `.github/workflows/ci.yml` · Job ID `133872428600` · **success**

- **Test (Windows)** — `.github/workflows/ci.yml` · Job ID `133872428646` · **failure** · Full log `/ci_context/logs/133872428646.log`

- **Format, Typecheck, Lint and Build** — `.github/workflows/ci.yml` · Job ID `133872428751` · **success**

- **Package (trueforge-ui)** — `.github/workflows/ci.yml` · Job ID `133872502482` · **failure** · Full log `/ci_context/logs/133872502482.log`

- **Helm Chart** — `.github/workflows/ci.yml` · Job ID `133872504133` · **skipped**

- **Store Tests** — `.github/workflows/ci.yml` · Job ID `133872504816` · **skipped**

- **check** — `.github/workflows/ci.yml` · Job ID `133874705804` · **failure** · Full log `/ci_context/logs/133874705804.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

