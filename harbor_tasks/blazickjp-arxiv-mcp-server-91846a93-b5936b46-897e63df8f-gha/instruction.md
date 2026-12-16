# Repair the failing CI checks in blazickjp/arxiv-mcp-server

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **docker-smoke** — `.github/workflows/tests.yml` · Job ID `111030691848` · **success**

- **test (3.13, windows-latest)** — `.github/workflows/tests.yml` · Job ID `111030692095` · **failure** · Full log `/ci_context/logs/111030692095.log`

- **test (3.12, windows-latest)** — `.github/workflows/tests.yml` · Job ID `111030692144` · **failure** · Full log `/ci_context/logs/111030692144.log`

- **test (3.11, macos-latest)** — `.github/workflows/tests.yml` · Job ID `111030692151` · **failure** · Full log `/ci_context/logs/111030692151.log`

- **test (3.11, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `111030692154` · **failure** · Full log `/ci_context/logs/111030692154.log`

- **test (3.13, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `111030692182` · **failure** · Full log `/ci_context/logs/111030692182.log`

- **test (3.13, macos-latest)** — `.github/workflows/tests.yml` · Job ID `111030692184` · **failure** · Full log `/ci_context/logs/111030692184.log`

- **test (3.12, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `111030692239` · **failure** · Full log `/ci_context/logs/111030692239.log`

- **test (3.12, macos-latest)** — `.github/workflows/tests.yml` · Job ID `111030692297` · **failure** · Full log `/ci_context/logs/111030692297.log`

- **test (3.11, windows-latest)** — `.github/workflows/tests.yml` · Job ID `111030692404` · **failure** · Full log `/ci_context/logs/111030692404.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

