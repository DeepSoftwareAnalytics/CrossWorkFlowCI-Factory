# Repair the failing CI checks in Lokathor/wide

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **avx512_emulated_test (x86_64-unknown-linux-gnu, stable, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290424` · **cancelled**

- **avx512_emulated_test (x86_64-unknown-linux-gnu, nightly, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290504` · **failure** · Full log `/ci_context/logs/111155290504.log`

- **avx512_emulated_test (x86_64-unknown-linux-gnu, 1.89, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290554` · **cancelled**

- **build_check_only (x86_64-unknown-linux-gnu, stable, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290568` · **success**

- **build_test (i686-pc-windows-msvc, nightly, windows-latest)** — `.github/workflows/rust.yml` · Job ID `111155290569` · **cancelled**

- **avx512_emulated_test (x86_64-unknown-linux-gnu, beta, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290597` · **cancelled**

- **build_test (i686-pc-windows-msvc, 1.89, windows-latest)** — `.github/workflows/rust.yml` · Job ID `111155290633` · **cancelled**

- **build_test (aarch64-apple-darwin, stable, macos-latest)** — `.github/workflows/rust.yml` · Job ID `111155290652` · **cancelled**

- **build_test (x86_64-unknown-linux-gnu, 1.89, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290658` · **cancelled**

- **build_test (wasm32-wasip1, nightly, ubuntu-latest, v39.0.1)** — `.github/workflows/rust.yml` · Job ID `111155290660` · **cancelled**

- **build_test (x86_64-unknown-linux-gnu, beta, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290666` · **cancelled**

- **build_test (i686-pc-windows-msvc, stable, windows-latest)** — `.github/workflows/rust.yml` · Job ID `111155290677` · **cancelled**

- **build_test (aarch64-apple-darwin, beta, macos-latest)** — `.github/workflows/rust.yml` · Job ID `111155290683` · **cancelled**

- **build_test (x86_64-unknown-linux-gnu, nightly, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290689` · **cancelled**

- **build_test (i686-pc-windows-msvc, beta, windows-latest)** — `.github/workflows/rust.yml` · Job ID `111155290694` · **cancelled**

- **build_test (aarch64-apple-darwin, 1.89, macos-latest)** — `.github/workflows/rust.yml` · Job ID `111155290712` · **cancelled**

- **build_test (wasm32-wasip1, stable, ubuntu-latest, v39.0.1)** — `.github/workflows/rust.yml` · Job ID `111155290721` · **cancelled**

- **build_test (wasm32-wasip1, beta, ubuntu-latest, v39.0.1)** — `.github/workflows/rust.yml` · Job ID `111155290732` · **cancelled**

- **build_test (x86_64-unknown-linux-gnu, stable, ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `111155290770` · **failure** · Full log `/ci_context/logs/111155290770.log`

- **build_test (wasm32-wasip1, 1.89, ubuntu-latest, v39.0.1)** — `.github/workflows/rust.yml` · Job ID `111155290789` · **cancelled**

- **build_test (aarch64-apple-darwin, nightly, macos-latest)** — `.github/workflows/rust.yml` · Job ID `111155290833` · **cancelled**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

