# Repair the failing CI checks in open-inspect/background-agents

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint & Format (TypeScript)** — `.github/workflows/ci.yml` · Job ID `142853205247` · **success**

- **Test (web)** — `.github/workflows/ci.yml` · Job ID `142853205770` · **success**

- **Test (bots)** — `.github/workflows/ci.yml` · Job ID `142853205826` · **success**

- **Test (control-plane integration 2/3)** — `.github/workflows/ci.yml` · Job ID `142853205847` · **failure** · Full log `/ci_context/logs/142853205847.log`

- **TypeCheck (TypeScript)** — `.github/workflows/ci.yml` · Job ID `142853205893` · **success**

- **Test (control-plane integration 3/3)** — `.github/workflows/ci.yml` · Job ID `142853205918` · **success**

- **Test (docs)** — `.github/workflows/ci.yml` · Job ID `142853205984` · **success**

- **Test (control-plane unit)** — `.github/workflows/ci.yml` · Job ID `142853206052` · **success**

- **Build (Web)** — `.github/workflows/ci.yml` · Job ID `142853206084` · **success**

- **Build (Docs)** — `.github/workflows/ci.yml` · Job ID `142853206107` · **success**

- **Test (MCP server)** — `.github/workflows/ci.yml` · Job ID `142853206162` · **success**

- **Test (control-plane integration 1/3)** — `.github/workflows/ci.yml` · Job ID `142853206280` · **failure** · Full log `/ci_context/logs/142853206280.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

