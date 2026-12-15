# Repair the failing CI checks in zellij-org/zellij

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build (ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `114767111528` · **success**

- **Test (No Web)** — `.github/workflows/rust.yml` · Job ID `114767111557` · **success**

- **Test (macos-latest)** — `.github/workflows/rust.yml` · Job ID `114767111660` · **success**

- **Check Bundled Assets** — `.github/workflows/rust.yml` · Job ID `114767111688` · **success**

- **Build (macos-latest)** — `.github/workflows/rust.yml` · Job ID `114767111698` · **success**

- **Build (Windows)** — `.github/workflows/rust.yml` · Job ID `114767111723` · **success**

- **Test (ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `114767111762` · **success**

- **Integration Test (ubuntu-latest)** — `.github/workflows/rust.yml` · Job ID `114767111783` · **failure** · Full log `/ci_context/logs/114767111783.log`

- **Check Formatting** — `.github/workflows/rust.yml` · Job ID `114767111881` · **failure** · Full log `/ci_context/logs/114767111881.log`

- **Test (Windows)** — `.github/workflows/rust.yml` · Job ID `114767111926` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

