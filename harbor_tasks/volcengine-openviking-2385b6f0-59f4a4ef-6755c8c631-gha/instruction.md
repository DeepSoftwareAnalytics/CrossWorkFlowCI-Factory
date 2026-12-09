# Repair the failing CI checks in volcengine/OpenViking

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test Rust CLI** — `.github/workflows/rust-cli.yml` · Job ID `145058812458` · **failure** · Full log `/ci_context/logs/145058812458.log`

- **Build aarch64-unknown-linux-musl** — `.github/workflows/rust-cli.yml` · Job ID `145058812815` · **success**

- **Build aarch64-apple-darwin** — `.github/workflows/rust-cli.yml` · Job ID `145058812858` · **success**

- **Build x86_64-apple-darwin** — `.github/workflows/rust-cli.yml` · Job ID `145058812923` · **success**

- **Build x86_64-pc-windows-msvc** — `.github/workflows/rust-cli.yml` · Job ID `145058812928` · **success**

- **Build x86_64-unknown-linux-musl** — `.github/workflows/rust-cli.yml` · Job ID `145058812977` · **success**

- **Publish to npm** — `.github/workflows/rust-cli.yml` · Job ID `145063151527` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

