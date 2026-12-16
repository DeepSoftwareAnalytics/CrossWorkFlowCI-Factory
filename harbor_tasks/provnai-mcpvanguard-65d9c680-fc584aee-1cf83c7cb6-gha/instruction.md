# Repair the failing CI checks in provnai/McpVanguard

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Verify Optional Install Modes** — `.github/workflows/test.yml` · Job ID `152247531733` · **success**

- **Filesystem wheel (windows-latest)** — `.github/workflows/test.yml` · Job ID `152247532103` · **failure** · Full log `/ci_context/logs/152247532103.log`

- **Run Windows Test Suite (3.12)** — `.github/workflows/test.yml` · Job ID `152247532127` · **cancelled**

- **Run Test Suite (3.11)** — `.github/workflows/test.yml` · Job ID `152247532152` · **failure** · Full log `/ci_context/logs/152247532152.log`

- **Filesystem wheel (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `152247532183` · **success**

- **Run Windows Test Suite (3.11)** — `.github/workflows/test.yml` · Job ID `152247532218` · **failure** · Full log `/ci_context/logs/152247532218.log`

- **Run Test Suite (3.12)** — `.github/workflows/test.yml` · Job ID `152247532352` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

