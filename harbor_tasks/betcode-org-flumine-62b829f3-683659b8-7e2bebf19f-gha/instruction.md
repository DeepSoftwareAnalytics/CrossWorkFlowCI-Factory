# Repair the failing CI checks in betcode-org/flumine

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-speed** — `.github/workflows/test.yml` · Job ID `147399332803` · **failure** · Full log `/ci_context/logs/147399332803.log`

- **test (3.14)** — `.github/workflows/test.yml` · Job ID `147399333159` · **failure** · Full log `/ci_context/logs/147399333159.log`

- **test (3.10)** — `.github/workflows/test.yml` · Job ID `147399333176` · **failure** · Full log `/ci_context/logs/147399333176.log`

- **test (3.11)** — `.github/workflows/test.yml` · Job ID `147399333278` · **failure** · Full log `/ci_context/logs/147399333278.log`

- **test (3.12)** — `.github/workflows/test.yml` · Job ID `147399333343` · **failure** · Full log `/ci_context/logs/147399333343.log`

- **test (3.13)** — `.github/workflows/test.yml` · Job ID `147399333626` · **failure** · Full log `/ci_context/logs/147399333626.log`

- **deploy** — `.github/workflows/test.yml` · Job ID `147399755355` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

