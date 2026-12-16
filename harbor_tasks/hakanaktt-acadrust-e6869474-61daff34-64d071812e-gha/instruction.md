# Repair the failing CI checks in hakanaktt/acadrust

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Check FreeBSD (x86_64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `122227172405` · **success**

- **Check WebAssembly** — `.github/workflows/ci.yml` · Job ID `122227172733` · **success**

- **Test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `122227172795` · **failure** · Full log `/ci_context/logs/122227172795.log`

- **Check FreeBSD (aarch64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `122227172888` · **success**

- **Test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `122227172891` · **failure** · Full log `/ci_context/logs/122227172891.log`

- **Test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `122227173207` · **failure** · Full log `/ci_context/logs/122227173207.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

