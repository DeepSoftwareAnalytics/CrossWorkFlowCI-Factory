# Repair the failing CI checks in eurusik/ratingo

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `137174409967` · **success**

- **api-e2e** — `.github/workflows/ci.yml` · Job ID `137174441428` · **success**

- **api** — `.github/workflows/ci.yml` · Job ID `137174441490` · **success**

- **web-audit** — `.github/workflows/ci.yml` · Job ID `137174441493` · **success**

- **api-test (1/2)** — `.github/workflows/ci.yml` · Job ID `137174441572` · **success**

- **api-dead-code** — `.github/workflows/ci.yml` · Job ID `137174441603` · **success**

- **api-test (2/2)** — `.github/workflows/ci.yml` · Job ID `137174441604` · **success**

- **web** — `.github/workflows/ci.yml` · Job ID `137174441625` · **success**

- **contracts** — `.github/workflows/ci.yml` · Job ID `137174441640` · **success**

- **storefront-image** — `.github/workflows/ci.yml` · Job ID `137174441642` · **success**

- **api-prod-install** — `.github/workflows/ci.yml` · Job ID `137174441648` · **success**

- **pg-backup** — `.github/workflows/ci.yml` · Job ID `137174441664` · **success**

- **veronica** — `.github/workflows/ci.yml` · Job ID `137174441677` · **success**

- **web-dead-code** — `.github/workflows/ci.yml` · Job ID `137174441686` · **success**

- **ai-core** — `.github/workflows/ci.yml` · Job ID `137174441698` · **success**

- **api-audit** — `.github/workflows/ci.yml` · Job ID `137174441709` · **success**

- **web-smoke** — `.github/workflows/ci.yml` · Job ID `137174441710` · **success**

- **storefront** — `.github/workflows/ci.yml` · Job ID `137174441773` · **success**

- **happy** — `.github/workflows/ci.yml` · Job ID `137174441782` · **failure** · Full log `/ci_context/logs/137174441782.log`

- **migrations** — `.github/workflows/ci.yml` · Job ID `137174441784` · **success**

- **ci** — `.github/workflows/ci.yml` · Job ID `137175271057` · **failure** · Full log `/ci_context/logs/137175271057.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

