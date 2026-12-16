# Repair the failing CI checks in asachs01/beacon

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **docs** — `.github/workflows/ci.yml` · Job ID `137860874885` · **success**

- **Add-on image (linux/arm64)** — `.github/workflows/ci.yml` · Job ID `137860875454` · **success**

- **Add-on image (linux/amd64)** — `.github/workflows/ci.yml` · Job ID `137860875580` · **success**

- **test** — `.github/workflows/ci.yml` · Job ID `137860875592` · **failure** · Full log `/ci_context/logs/137860875592.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

