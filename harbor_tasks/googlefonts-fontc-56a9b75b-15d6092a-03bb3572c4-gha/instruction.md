# Repair the failing CI checks in googlefonts/fontc

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **cargo check no std** — `.github/workflows/rust.yml` · Job ID `107583536821` · **success**

- **resources/scripts/ots_test.sh** — `.github/workflows/rust.yml` · Job ID `107583536996` · **success**

- **fontc tests** — `.github/workflows/rust.yml` · Job ID `107583537009` · **success**

- **cargo check wasm** — `.github/workflows/rust.yml` · Job ID `107583537022` · **success**

- **Rustfmt** — `.github/workflows/rust.yml` · Job ID `107583537041` · **success**

- **fontbe tests** — `.github/workflows/rust.yml` · Job ID `107583537103` · **failure** · Full log `/ci_context/logs/107583537103.log`

- **cargo test fea-rs** — `.github/workflows/rust.yml` · Job ID `107583537104` · **success**

- **Build GS and check the result** — `.github/workflows/rust.yml` · Job ID `107583537112` · **success**

- **tests other than fontbe,fontc** — `.github/workflows/rust.yml` · Job ID `107583537140` · **failure** · Full log `/ci_context/logs/107583537140.log`

- **check python vs rust unicode properties** — `.github/workflows/rust.yml` · Job ID `107583537154` · **failure** · Full log `/ci_context/logs/107583537154.log`

- **Clippy lints** — `.github/workflows/rust.yml` · Job ID `107583537189` · **success**

- **Check if .glyphs files have unnecessary elements** — `.github/workflows/rust.yml` · Job ID `107583537243` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

