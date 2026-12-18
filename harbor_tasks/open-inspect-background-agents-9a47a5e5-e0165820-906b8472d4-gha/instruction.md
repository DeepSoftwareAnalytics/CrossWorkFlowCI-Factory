# Repair the failing CI checks in open-inspect/background-agents

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Test (docs)** — `.github/workflows/ci.yml` · Job ID `122654882420` · **success**

- **Test (control-plane unit)** — `.github/workflows/ci.yml` · Job ID `122654882720` · **failure** · Full log `/ci_context/logs/122654882720.log`

- **TypeCheck (TypeScript)** — `.github/workflows/ci.yml` · Job ID `122654882724` · **success**

- **Lint & Format (TypeScript)** — `.github/workflows/ci.yml` · Job ID `122654882749` · **success**

- **Build (Web)** — `.github/workflows/ci.yml` · Job ID `122654882777` · **success**

- **Test (bots)** — `.github/workflows/ci.yml` · Job ID `122654882804` · **success**

- **Test (control-plane integration 3/3)** — `.github/workflows/ci.yml` · Job ID `122654882832` · **success**

- **Test (web)** — `.github/workflows/ci.yml` · Job ID `122654882845` · **success**

- **Build (Docs)** — `.github/workflows/ci.yml` · Job ID `122654882854` · **success**

- **Test (control-plane integration 2/3)** — `.github/workflows/ci.yml` · Job ID `122654882860` · **success**

- **Test (control-plane integration 1/3)** — `.github/workflows/ci.yml` · Job ID `122654882901` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

