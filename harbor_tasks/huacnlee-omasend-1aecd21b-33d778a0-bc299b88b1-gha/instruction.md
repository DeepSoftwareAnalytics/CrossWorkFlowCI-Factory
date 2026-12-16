# Repair the failing CI checks in huacnlee/omasend

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Tests (Linux)** — `.github/workflows/ci.yml` · Job ID `137726511013` · **failure** · Full log `/ci_context/logs/137726511013.log`

- **NSH Rust (macos-26)** — `.github/workflows/ci.yml` · Job ID `137726511387` · **failure** · Full log `/ci_context/logs/137726511387.log`

- **Website build** — `.github/workflows/ci.yml` · Job ID `137726511462` · **success**

- **NSH Rust (windows-2022)** — `.github/workflows/ci.yml` · Job ID `137726511578` · **failure** · Full log `/ci_context/logs/137726511578.log`

- **Formatting and Clippy** — `.github/workflows/ci.yml` · Job ID `137726511677` · **failure** · Full log `/ci_context/logs/137726511677.log`

- **NSH Rust (ubuntu-24.04)** — `.github/workflows/ci.yml` · Job ID `137726512044` · **failure** · Full log `/ci_context/logs/137726512044.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

