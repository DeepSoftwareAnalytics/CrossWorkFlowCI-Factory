# Repair the failing CI checks in microsoft/fabric-cicd

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Unit Test (Python 3.11)** — `.github/workflows/test.yml` · Job ID `122709758007` · **failure** · Full log `/ci_context/logs/122709758007.log`

- **Unit Test (Python 3.12)** — `.github/workflows/test.yml` · Job ID `122709758429` · **failure** · Full log `/ci_context/logs/122709758429.log`

- **Unit Test (Python 3.9)** — `.github/workflows/test.yml` · Job ID `122709758484` · **failure** · Full log `/ci_context/logs/122709758484.log`

- **Unit Test (Python 3.14)** — `.github/workflows/test.yml` · Job ID `122709758495` · **failure** · Full log `/ci_context/logs/122709758495.log`

- **Unit Test (Python 3.10)** — `.github/workflows/test.yml` · Job ID `122709758599` · **failure** · Full log `/ci_context/logs/122709758599.log`

- **Unit Test (Python 3.13)** — `.github/workflows/test.yml` · Job ID `122709758793` · **failure** · Full log `/ci_context/logs/122709758793.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

