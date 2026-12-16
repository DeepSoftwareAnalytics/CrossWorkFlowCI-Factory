# Repair the failing CI checks in hakanaktt/acadrust

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Check WebAssembly** — `.github/workflows/ci.yml` · Job ID `138474435516` · **success**

- **Test (windows-latest)** — `.github/workflows/ci.yml` · Job ID `138474436055` · **failure** · Full log `/ci_context/logs/138474436055.log`

- **Check FreeBSD (aarch64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `138474436092` · **success**

- **Test (macos-latest)** — `.github/workflows/ci.yml` · Job ID `138474436101` · **failure** · Full log `/ci_context/logs/138474436101.log`

- **Check FreeBSD (x86_64-unknown-freebsd)** — `.github/workflows/ci.yml` · Job ID `138474436222` · **success**

- **Test (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `138474436894` · **failure** · Full log `/ci_context/logs/138474436894.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

