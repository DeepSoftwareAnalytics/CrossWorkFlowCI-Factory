# Repair the failing CI checks in openUrain/Zibblu

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Online Docker runtime** — `.github/workflows/ci.yml` · Job ID `138539579420` · **success**

- **Tauri Rust (Windows)** — `.github/workflows/ci.yml` · Job ID `138539579857` · **success**

- **React + TypeScript** — `.github/workflows/ci.yml` · Job ID `138539580201` · **success**

- **Rust + PostgreSQL** — `.github/workflows/ci.yml` · Job ID `138539580371` · **failure** · Full log `/ci_context/logs/138539580371.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

