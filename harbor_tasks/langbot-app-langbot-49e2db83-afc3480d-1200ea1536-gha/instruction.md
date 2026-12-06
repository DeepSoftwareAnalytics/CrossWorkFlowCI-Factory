# Repair the failing CI checks in langbot-app/LangBot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Fast Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `114361062826` · **failure** · Full log `/ci_context/logs/114361062826.log`

- **Unit Tests (3.11)** — `.github/workflows/run-tests.yml` · Job ID `114361062991` · **failure** · Full log `/ci_context/logs/114361062991.log`

- **E2E Startup Tests** — `.github/workflows/run-tests.yml` · Job ID `114361063005` · **success**

- **Box Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `114361063009` · **success**

- **Unit Tests (3.12)** — `.github/workflows/run-tests.yml` · Job ID `114361063015` · **failure** · Full log `/ci_context/logs/114361063015.log`

- **Unit Tests (3.13)** — `.github/workflows/run-tests.yml` · Job ID `114361063024` · **failure** · Full log `/ci_context/logs/114361063024.log`

- **Coverage Gate** — `.github/workflows/run-tests.yml` · Job ID `114361828222` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

