# Repair the failing CI checks in Moeary/IwaraTool

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test (macos-15)** — `.github/workflows/test.yml` · Job ID `139973401889` · **failure** · Full log `/ci_context/logs/139973401889.log`

- **test-flet (macos-15)** — `.github/workflows/test.yml` · Job ID `139973402176` · **success**

- **test (macos-15-intel)** — `.github/workflows/test.yml` · Job ID `139973402250` · **failure** · Full log `/ci_context/logs/139973402250.log`

- **test (windows-latest)** — `.github/workflows/test.yml` · Job ID `139973402432` · **failure** · Full log `/ci_context/logs/139973402432.log`

- **test-flet (windows-latest)** — `.github/workflows/test.yml` · Job ID `139973402472` · **success**

- **test (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `139973402498` · **failure** · Full log `/ci_context/logs/139973402498.log`

- **test-flet (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `139973402500` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

