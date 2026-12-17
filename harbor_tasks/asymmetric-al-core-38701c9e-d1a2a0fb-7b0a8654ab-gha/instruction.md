# Repair the failing CI checks in Asymmetric-al/core

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **typecheck** — `.github/workflows/ci.yml` · Job ID `107085172047` · **success**

- **build** — `.github/workflows/ci.yml` · Job ID `107085172156` · **success**

- **test-unit** — `.github/workflows/ci.yml` · Job ID `107085172254` · **failure** · Full log `/ci_context/logs/107085172254.log`

- **lint** — `.github/workflows/ci.yml` · Job ID `107085172286` · **success**

- **format** — `.github/workflows/ci.yml` · Job ID `107085172289` · **failure** · Full log `/ci_context/logs/107085172289.log`

- **ci-gate** — `.github/workflows/ci.yml` · Job ID `107086085275` · **failure** · Full log `/ci_context/logs/107086085275.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

