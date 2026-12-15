# Repair the failing CI checks in debpalash/OpenGTM

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Go vet and tests (PostgreSQL + Redis)** — `.github/workflows/ci.yml` · Job ID `122219685334` · **failure** · Full log `/ci_context/logs/122219685334.log`

- **Frontend lint, tests and build** — `.github/workflows/ci.yml` · Job ID `122219685778` · **success**

- **PostgreSQL integrity and tenancy** — `.github/workflows/ci.yml` · Job ID `122220049850` · **skipped**

- **Backend tests (SQLite)** — `.github/workflows/ci.yml` · Job ID `122220098164` · **skipped**

- **Frontend browser regressions** — `.github/workflows/ci.yml` · Job ID `122220763588` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

