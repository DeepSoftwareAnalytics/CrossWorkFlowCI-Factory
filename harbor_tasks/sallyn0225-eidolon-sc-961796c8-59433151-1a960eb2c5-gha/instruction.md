# Repair the failing CI checks in Sallyn0225/eidolon-sc

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **image (frontend)** — `.github/workflows/ci.yml` · Job ID `121670354690` · **success**

- **backend** — `.github/workflows/ci.yml` · Job ID `121670355102` · **failure** · Full log `/ci_context/logs/121670355102.log`

- **shellcheck** — `.github/workflows/ci.yml` · Job ID `121670355103` · **success**

- **image (backend)** — `.github/workflows/ci.yml` · Job ID `121670355290` · **success**

- **frontend** — `.github/workflows/ci.yml` · Job ID `121670355314` · **success**

- **publish** — `.github/workflows/ci.yml` · Job ID `121671999608` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

