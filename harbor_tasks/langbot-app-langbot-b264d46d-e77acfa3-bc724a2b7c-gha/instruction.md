# Repair the failing CI checks in langbot-app/LangBot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Box Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `105258791737` · **failure** · Full log `/ci_context/logs/105258791737.log`

- **Fast Integration Tests** — `.github/workflows/run-tests.yml` · Job ID `105258791784` · **success**

- **E2E Startup Tests** — `.github/workflows/run-tests.yml` · Job ID `105258791887` · **success**

- **Unit Tests (3.12)** — `.github/workflows/run-tests.yml` · Job ID `105258791954` · **failure** · Full log `/ci_context/logs/105258791954.log`

- **Unit Tests (3.13)** — `.github/workflows/run-tests.yml` · Job ID `105258792111` · **failure** · Full log `/ci_context/logs/105258792111.log`

- **Unit Tests (3.11)** — `.github/workflows/run-tests.yml` · Job ID `105258792210` · **failure** · Full log `/ci_context/logs/105258792210.log`

- **Coverage Gate** — `.github/workflows/run-tests.yml` · Job ID `105260854824` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

