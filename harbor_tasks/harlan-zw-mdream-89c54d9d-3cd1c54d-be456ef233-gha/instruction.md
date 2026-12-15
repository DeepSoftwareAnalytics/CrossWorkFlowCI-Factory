# Repair the failing CI checks in harlan-zw/mdream

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Rust Tests (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `124099008404` · **failure** · Full log `/ci_context/logs/124099008404.log`

- **WASM Browser Tests** — `.github/workflows/test.yml` · Job ID `124099008683` · **success**

- **Node Tests (ubuntu-latest)** — `.github/workflows/test.yml` · Job ID `124099008708` · **success**

- **Rust MSRV** — `.github/workflows/test.yml` · Job ID `124099008719` · **success**

- **Node Tests (windows-latest)** — `.github/workflows/test.yml` · Job ID `124099008787` · **success**

- **Rust Lint** — `.github/workflows/test.yml` · Job ID `124099008794` · **success**

- **Release Channel** — `.github/workflows/test.yml` · Job ID `124099008858` · **success**

- **NAPI wasi Build** — `.github/workflows/test.yml` · Job ID `124099008890` · **success**

- **WASM Compile Check** — `.github/workflows/test.yml` · Job ID `124099008907` · **success**

- **Cloudflare Workers Test** — `.github/workflows/test.yml` · Job ID `124101890496` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

