# Repair the failing CI checks in longbridge/gpui-kit

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **GPUI Shell Core** — `.github/workflows/ci.yml` · Job ID `105636859867` · **success**

- **Checks** — `.github/workflows/ci.yml` · Job ID `105636860264` · **success**

- **No default features** — `.github/workflows/ci.yml` · Job ID `105636860313` · **success**

- **Test (x86_64-windows-msvc, windows-latest)** — `.github/workflows/ci.yml` · Job ID `105636860327` · **failure** · Full log `/ci_context/logs/105636860327.log`

- **GPUI Shell Standard Runtime (x86_64-windows-msvc)** — `.github/workflows/ci.yml` · Job ID `105636860341` · **success**

- **GPUI Shell Standard Runtime (x86_64-linux-gnu)** — `.github/workflows/ci.yml` · Job ID `105636860381` · **success**

- **Lint** — `.github/workflows/ci.yml` · Job ID `105636860411` · **success**

- **GPUI Component Shell** — `.github/workflows/ci.yml` · Job ID `105636860453` · **failure** · Full log `/ci_context/logs/105636860453.log`

- **Test (aarch64-apple-darwin, macos-latest)** — `.github/workflows/ci.yml` · Job ID `105636860487` · **failure** · Full log `/ci_context/logs/105636860487.log`

- **Test (x86_64-linux-gnu, ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `105636860515` · **failure** · Full log `/ci_context/logs/105636860515.log`

- **GPUI Shell Standard Runtime (aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `105636860576` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

