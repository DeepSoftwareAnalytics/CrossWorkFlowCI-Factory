# Repair the failing CI checks in langbot-app/LangBot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Box Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `107947749818` · **success**

- **Unit Tests (3.11)** — `.github/workflows/run-tests.yml` · Job ID `107947749847` · **success**

- **Unit Tests (3.12)** — `.github/workflows/run-tests.yml` · Job ID `107947749885` · **success**

- **E2E Startup Tests** — `.github/workflows/run-tests.yml` · Job ID `107947749891` · **success**

- **Fast Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `107947749972` · **failure** · Full log `/ci_context/logs/107947749972.log`

- **Unit Tests (3.13)** — `.github/workflows/run-tests.yml` · Job ID `107947749977` · **success**

- **Coverage Gate** — `.github/workflows/run-tests.yml` · Job ID `107948457793` · **skipped**

- **Migrations (SQLite)** — `.github/workflows/test-migrations.yml` · Job ID `107947748107` · **failure** · Full log `/ci_context/logs/107947748107.log`

- **Migrations (PostgreSQL)** — `.github/workflows/test-migrations.yml` · Job ID `107947748369` · **failure** · Full log `/ci_context/logs/107947748369.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

