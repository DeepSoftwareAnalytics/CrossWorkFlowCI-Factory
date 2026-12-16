# Repair the failing CI checks in yyjeqhc/webcodex

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **changes** — `.github/workflows/ci.yml` · Job ID `106825841935` · **success**

- **test-linux-rust (runner, -p webcodex-runner -p webcodex-lsp --features runner-real-process-tests)** — `.github/workflows/ci.yml` · Job ID `106825842471` · **success**

- **test-linux-rust (workspace-crates, --workspace --exclude webcodex --exclude webcodex-runner --exc...** — `.github/workflows/ci.yml` · Job ID `106825842562` · **success**

- **test-linux-tooling** — `.github/workflows/ci.yml` · Job ID `106825842611` · **success**

- **test-linux-rust (server, -p webcodex)** — `.github/workflows/ci.yml` · Job ID `106825842723` · **failure** · Full log `/ci_context/logs/106825842723.log`

- **test-windows-package** — `.github/workflows/ci.yml` · Job ID `106825930824` · **success**

- **test-macos-core (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `106825930844` · **success**

- **test-docker-server** — `.github/workflows/ci.yml` · Job ID `106825930887` · **success**

- **contract** — `.github/workflows/ci.yml` · Job ID `106825930937` · **failure** · Full log `/ci_context/logs/106825930937.log`

- **test-macos-desktop (darwin-arm64, macos-15, arm64, aarch64-apple-darwin)** — `.github/workflows/ci.yml` · Job ID `106825930961` · **success**

- **test-windows-runner** — `.github/workflows/ci.yml` · Job ID `106825930981` · **failure** · Full log `/ci_context/logs/106825930981.log`

- **test-windows-desktop** — `.github/workflows/ci.yml` · Job ID `106825931230` · **success**

- **test-windows-core** — `.github/workflows/ci.yml` · Job ID `106825931956` · **success**

- **mcp-conformance** — `.github/workflows/ci.yml` · Job ID `106826439834` · **skipped**

- **test** — `.github/workflows/ci.yml` · Job ID `106828043584` · **failure** · Full log `/ci_context/logs/106828043584.log`

- **test-macos** — `.github/workflows/ci.yml` · Job ID `106832085485` · **failure** · Full log `/ci_context/logs/106832085485.log`

- **test-windows** — `.github/workflows/ci.yml` · Job ID `106834057319` · **failure** · Full log `/ci_context/logs/106834057319.log`

- **test-native** — `.github/workflows/ci.yml` · Job ID `106834093939` · **failure** · Full log `/ci_context/logs/106834093939.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

