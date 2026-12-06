# Repair the failing CI checks in longbridge/gpui-kit

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Checks** — `.github/workflows/ci.yml` · Job ID `105842672903` · **success**

- **Lint** — `.github/workflows/ci.yml` · Job ID `105842672984` · **success**

- **Test (x86_64-windows-msvc, windows-latest)** — `.github/workflows/ci.yml` · Job ID `105842672998` · **failure** · Full log `/ci_context/logs/105842672998.log`

- **Test (x86_64-linux-gnu, ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `105842673001` · **failure** · Full log `/ci_context/logs/105842673001.log`

- **GPUI Component Shell** — `.github/workflows/ci.yml` · Job ID `105842673024` · **failure** · Full log `/ci_context/logs/105842673024.log`

- **Test (aarch64-apple-darwin, macos-latest)** — `.github/workflows/ci.yml` · Job ID `105842673029` · **failure** · Full log `/ci_context/logs/105842673029.log`

- **GPUI Shell Standard Runtime (aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `105842673037` · **success**

- **No default features** — `.github/workflows/ci.yml` · Job ID `105842673065` · **success**

- **GPUI Shell Standard Runtime (x86_64-windows-msvc)** — `.github/workflows/ci.yml` · Job ID `105842673082` · **success**

- **GPUI Shell Standard Runtime (x86_64-linux-gnu)** — `.github/workflows/ci.yml` · Job ID `105842673088` · **success**

- **GPUI Shell Core** — `.github/workflows/ci.yml` · Job ID `105842673402` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

