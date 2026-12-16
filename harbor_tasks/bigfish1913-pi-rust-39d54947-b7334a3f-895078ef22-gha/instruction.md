# Repair the failing CI checks in bigfish1913/pi-rust

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Cargo test** — `.github/workflows/ci.yml` · Job ID `125796886881` · **failure** · Full log `/ci_context/logs/125796886881.log`

- **Offline resource regression** — `.github/workflows/ci.yml` · Job ID `125796886959` · **success**

- **Windows installer (pwsh)** — `.github/workflows/ci.yml` · Job ID `125796887029` · **success**

- **Cargo check (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `125796887087` · **success**

- **Rust 1.88 (windows-latest)** — `.github/workflows/ci.yml` · Job ID `125796887124` · **success**

- **Windows installer (powershell)** — `.github/workflows/ci.yml` · Job ID `125796887167` · **success**

- **Rust 1.88 (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `125796887179` · **success**

- **Windows plugin ABI and DLL lifecycle** — `.github/workflows/ci.yml` · Job ID `125796887213` · **success**

- **Cargo check (windows-latest)** — `.github/workflows/ci.yml` · Job ID `125796887245` · **success**

- **Build preview binaries** — `.github/workflows/ci.yml` · Job ID `125798562895` · **skipped**

- **Release automation** — `.github/workflows/ci.yml` · Job ID `125798562951` · **skipped**

- **Prepare preview release** — `.github/workflows/ci.yml` · Job ID `125798563321` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

