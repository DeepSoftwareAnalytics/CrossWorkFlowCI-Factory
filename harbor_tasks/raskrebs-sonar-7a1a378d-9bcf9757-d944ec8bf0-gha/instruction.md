# Repair the failing CI checks in raskrebs/sonar

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Daemon integration (ubuntu-latest)** — `.github/workflows/ci.yml` · Job ID `146573474849` · **failure** · Full log `/ci_context/logs/146573474849.log`

- **Build & vet (linux/amd64)** — `.github/workflows/ci.yml` · Job ID `146573476390` · **success**

- **Build & vet (linux/arm64)** — `.github/workflows/ci.yml` · Job ID `146573477386` · **success**

- **Build & vet (windows/arm64)** — `.github/workflows/ci.yml` · Job ID `146573477811` · **success**

- **Build & vet (darwin/amd64)** — `.github/workflows/ci.yml` · Job ID `146573478461` · **success**

- **Build & vet (windows/amd64)** — `.github/workflows/ci.yml` · Job ID `146573478761` · **success**

- **Build & vet (darwin/arm64)** — `.github/workflows/ci.yml` · Job ID `146573479592` · **success**

- **Daemon integration (macos-latest)** — `.github/workflows/ci.yml` · Job ID `146573535055` · **success**

- **Daemon integration (windows-latest)** — `.github/workflows/ci.yml` · Job ID `146573535101` · **success**

- **Protocol schema up to date** — `.github/workflows/ci.yml` · Job ID `146573568514` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

