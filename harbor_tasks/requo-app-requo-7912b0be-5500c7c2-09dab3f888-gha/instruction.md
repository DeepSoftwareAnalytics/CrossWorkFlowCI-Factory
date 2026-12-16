# Repair the failing CI checks in Requo-App/requo

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **integration (real Postgres)** — `.github/workflows/ci.yml` · Job ID `151736293469` · **success**

- **check (lint + typecheck + audits + catalog)** — `.github/workflows/ci.yml` · Job ID `151736293883` · **failure** · Full log `/ci_context/logs/151736293883.log`

- **build (next build)** — `.github/workflows/ci.yml` · Job ID `151736293931` · **success**

- **build (self-hosted, custom identity, no AI/billing keys)** — `.github/workflows/ci.yml` · Job ID `151736294282` · **success**

- **test (unit + components)** — `.github/workflows/ci.yml` · Job ID `151736294292` · **failure** · Full log `/ci_context/logs/151736294292.log`

- **e2e (Playwright smoke)** — `.github/workflows/ci.yml` · Job ID `151736294523` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

