# Repair the failing CI checks in anvia-hq/anvia

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build packages** — `.github/workflows/ci.yml` · Job ID `151005777396` · **success**

- **Bun compatibility (1.3.14)** — `.github/workflows/ci.yml` · Job ID `151005777628` · **success**

- **Test durable (sqlite)** — `.github/workflows/ci.yml` · Job ID `151005777630` · **success**

- **Static checks** — `.github/workflows/ci.yml` · Job ID `151005777635` · **success**

- **Test durable (adapters)** — `.github/workflows/ci.yml` · Job ID `151005777644` · **success**

- **Bun compatibility (1.x)** — `.github/workflows/ci.yml` · Job ID `151005777708` · **success**

- **Memory adapters (PostgreSQL)** — `.github/workflows/ci.yml` · Job ID `151005777720` · **success**

- **Test packages** — `.github/workflows/ci.yml` · Job ID `151005777747` · **failure** · Full log `/ci_context/logs/151005777747.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

