# Repair the failing CI checks in open-inspect/background-agents

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **TypeCheck (TypeScript)** — `.github/workflows/ci.yml` · Job ID `122691950210` · **success**

- **Build (Docs)** — `.github/workflows/ci.yml` · Job ID `122691950557` · **success**

- **Test (bots)** — `.github/workflows/ci.yml` · Job ID `122691950566` · **success**

- **Test (web)** — `.github/workflows/ci.yml` · Job ID `122691950584` · **success**

- **Build (Web)** — `.github/workflows/ci.yml` · Job ID `122691950630` · **success**

- **Test (control-plane unit)** — `.github/workflows/ci.yml` · Job ID `122691950669` · **failure** · Full log `/ci_context/logs/122691950669.log`

- **Lint & Format (TypeScript)** — `.github/workflows/ci.yml` · Job ID `122691950748` · **success**

- **Test (control-plane integration 1/3)** — `.github/workflows/ci.yml` · Job ID `122691950760` · **success**

- **Test (docs)** — `.github/workflows/ci.yml` · Job ID `122691950809` · **success**

- **Test (control-plane integration 3/3)** — `.github/workflows/ci.yml` · Job ID `122691950872` · **success**

- **Test (control-plane integration 2/3)** — `.github/workflows/ci.yml` · Job ID `122691950875` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

