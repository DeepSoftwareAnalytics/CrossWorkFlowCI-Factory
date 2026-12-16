# Repair the failing CI checks in wlcrs/huawei-solar-lib

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Python 3.13** — `.github/workflows/tests.yml` · Job ID `137159822518` · **cancelled**

- **Python 3.12** — `.github/workflows/tests.yml` · Job ID `137159822699` · **cancelled**

- **Python 3.14** — `.github/workflows/tests.yml` · Job ID `137159822908` · **failure** · Full log `/ci_context/logs/137159822908.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

