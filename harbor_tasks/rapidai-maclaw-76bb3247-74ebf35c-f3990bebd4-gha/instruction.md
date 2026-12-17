# Repair the failing CI checks in RapidAI/MaClaw

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **select** — `.github/workflows/pr-check.yml` · Job ID `133952991345` · **success**

- **go-packages** — `.github/workflows/pr-check.yml` · Job ID `133953383074` · **failure** · Full log `/ci_context/logs/133953383074.log`

- **hub-outcome** — `.github/workflows/pr-check.yml` · Job ID `133953383166` · **success**

- **frontend** — `.github/workflows/pr-check.yml` · Job ID `133953383257` · **success**

- **lifecycle** — `.github/workflows/pr-check.yml` · Job ID `133953383686` · **success**

- **aggregate** — `.github/workflows/pr-check.yml` · Job ID `133958462778` · **failure** · Full log `/ci_context/logs/133958462778.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

