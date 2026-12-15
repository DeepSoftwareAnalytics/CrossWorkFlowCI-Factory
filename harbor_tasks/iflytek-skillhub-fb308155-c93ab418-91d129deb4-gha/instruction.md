# Repair the failing CI checks in iflytek/skillhub

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Docs Build** — `.github/workflows/pr-tests.yml` · Job ID `143491725696` · **success**

- **Web Build And Test (Node 22)** — `.github/workflows/pr-tests.yml` · Job ID `143491726022` · **failure** · Full log `/ci_context/logs/143491726022.log`

- **Server Unit Tests** — `.github/workflows/pr-tests.yml` · Job ID `143491726114` · **failure** · Full log `/ci_context/logs/143491726114.log`

- **Web Build And Test (Node 24)** — `.github/workflows/pr-tests.yml` · Job ID `143491726814` · **failure** · Full log `/ci_context/logs/143491726814.log`

- **Web Build And Test** — `.github/workflows/pr-tests.yml` · Job ID `143493708090` · **failure** · Full log `/ci_context/logs/143493708090.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

