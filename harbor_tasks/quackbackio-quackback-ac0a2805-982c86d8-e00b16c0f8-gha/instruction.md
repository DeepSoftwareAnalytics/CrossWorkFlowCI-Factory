# Repair the failing CI checks in QuackbackIO/quackback

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **live-api** — `.github/workflows/ci.yml` · Job ID `115058063892` · **success**

- **perf** — `.github/workflows/ci.yml` · Job ID `115058064065` · **failure** · Full log `/ci_context/logs/115058064065.log`

- **e2e-smoke** — `.github/workflows/ci.yml` · Job ID `115058064073` · **success**

- **test (1/4)** — `.github/workflows/ci.yml` · Job ID `115058064140` · **failure** · Full log `/ci_context/logs/115058064140.log`

- **test (4/4)** — `.github/workflows/ci.yml` · Job ID `115058064161` · **failure** · Full log `/ci_context/logs/115058064161.log`

- **test (3/4)** — `.github/workflows/ci.yml` · Job ID `115058064163` · **failure** · Full log `/ci_context/logs/115058064163.log`

- **check** — `.github/workflows/ci.yml` · Job ID `115058064168` · **success**

- **test (2/4)** — `.github/workflows/ci.yml` · Job ID `115058064182` · **failure** · Full log `/ci_context/logs/115058064182.log`

- **e2e-full** — `.github/workflows/ci.yml` · Job ID `115058065322` · **skipped**

- **test** — `.github/workflows/ci.yml` · Job ID `115059478600` · **failure** · Full log `/ci_context/logs/115059478600.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

