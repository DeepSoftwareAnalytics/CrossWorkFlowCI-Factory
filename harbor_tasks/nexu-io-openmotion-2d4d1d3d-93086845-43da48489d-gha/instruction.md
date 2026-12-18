# Repair the failing CI checks in nexu-io/openmotion

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Distribution regression** — `.github/workflows/ci.yml` · Job ID `134575350329` · **success**

- **Workspace reliability (macos-15)** — `.github/workflows/ci.yml` · Job ID `134575350499` · **success**

- **Source checks** — `.github/workflows/ci.yml` · Job ID `134575350539` · **success**

- **Template library policy** — `.github/workflows/ci.yml` · Job ID `134575350614` · **success**

- **Studio regression (1/2)** — `.github/workflows/ci.yml` · Job ID `134575350725` · **failure** · Full log `/ci_context/logs/134575350725.log`

- **Studio regression (2/2)** — `.github/workflows/ci.yml` · Job ID `134575350796` · **success**

- **Maintainability report** — `.github/workflows/ci.yml` · Job ID `134575350819` · **success**

- **Workspace reliability (windows-2025)** — `.github/workflows/ci.yml` · Job ID `134575350824` · **success**

- **standalone** — `.github/workflows/ci.yml` · Job ID `134577958736` · **failure** · Full log `/ci_context/logs/134577958736.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

