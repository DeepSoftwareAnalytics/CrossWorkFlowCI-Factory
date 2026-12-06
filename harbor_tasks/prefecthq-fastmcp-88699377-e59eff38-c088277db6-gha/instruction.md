# Repair the failing CI checks in PrefectHQ/fastmcp

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Classify test changes** — `.github/workflows/run-tests.yml` · Job ID `112100520031` · **success**

- **Tests with lowest-direct dependencies** — `.github/workflows/run-tests.yml` · Job ID `112100540533` · **failure** · Full log `/ci_context/logs/112100540533.log`

- **MCP conformance tests** — `.github/workflows/run-tests.yml` · Job ID `112100540540` · **success**

- **Tests: Python 3.10 on windows-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540548` · **failure** · Full log `/ci_context/logs/112100540548.log`

- **Package install smoke** — `.github/workflows/run-tests.yml` · Job ID `112100540577` · **success**

- **Integration tests** — `.github/workflows/run-tests.yml` · Job ID `112100540591` · **success**

- **Tests: Python 3.14 on windows-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540660` · **failure** · Full log `/ci_context/logs/112100540660.log`

- **Tests: Python 3.12 on ubuntu-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540669` · **failure** · Full log `/ci_context/logs/112100540669.log`

- **Tests: Python 3.14 on ubuntu-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540702` · **failure** · Full log `/ci_context/logs/112100540702.log`

- **Tests: Python 3.13 on ubuntu-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540722` · **failure** · Full log `/ci_context/logs/112100540722.log`

- **Tests: Python 3.10 on ubuntu-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540732` · **failure** · Full log `/ci_context/logs/112100540732.log`

- **Tests: Python 3.11 on ubuntu-latest** — `.github/workflows/run-tests.yml` · Job ID `112100540736` · **failure** · Full log `/ci_context/logs/112100540736.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

