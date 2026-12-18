# Repair the failing CI checks in DevvveQ/WeQ

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test** — `.github/workflows/ci.yml` · Job ID `119008245056` · **failure** · Full log `/ci_context/logs/119008245056.log`

- **lint** — `.github/workflows/ci.yml` · Job ID `119008245386` · **success**

- **daemon** — `.github/workflows/ci.yml` · Job ID `119008245405` · **success**

- **build-web** — `.github/workflows/ci.yml` · Job ID `119008245412` · **success**

- **typecheck** — `.github/workflows/ci.yml` · Job ID `119008245421` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

