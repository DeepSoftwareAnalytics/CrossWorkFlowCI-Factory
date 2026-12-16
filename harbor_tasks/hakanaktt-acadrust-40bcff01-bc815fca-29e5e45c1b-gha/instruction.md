# Repair the failing CI checks in hakanaktt/acadrust

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Check WebAssembly** — `.github/workflows/ci.yml` · Job ID `137431671873` · **success**

- **Check FreeBSD (x86_64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `137431672064` · **success**

- **Check FreeBSD (aarch64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `137431672069` · **success**

- **Test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `137431672081` · **failure** · Full log `/ci_context/logs/137431672081.log`

- **Test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `137431672111` · **failure** · Full log `/ci_context/logs/137431672111.log`

- **Test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `137431672134` · **failure** · Full log `/ci_context/logs/137431672134.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

