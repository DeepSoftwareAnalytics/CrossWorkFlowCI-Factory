# Repair the failing CI checks in AlexRosbach/LanLens

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **windows-agent** — `.github/workflows/pr-validation.yml` · Job ID `141783603683` · **success**

- **backend** — `.github/workflows/pr-validation.yml` · Job ID `141783604257` · **failure** · Full log `/ci_context/logs/141783604257.log`

- **Docker publication policy** — `.github/workflows/pr-validation.yml` · Job ID `141783604384` · **success**

- **security / secrets** — `.github/workflows/pr-validation.yml` · Job ID `141783604623` · **success**

- **security / static-analysis** — `.github/workflows/pr-validation.yml` · Job ID `141783604703` · **success**

- **frontend-and-mcp** — `.github/workflows/pr-validation.yml` · Job ID `141783604805` · **success**

- **security / image-scan** — `.github/workflows/pr-validation.yml` · Job ID `141783606447` · **skipped**

- **Docker build, smoke test and scan** — `.github/workflows/pr-validation.yml` · Job ID `141784067854` · **skipped**

- **Publish verified Docker images** — `.github/workflows/pr-validation.yml` · Job ID `141784068353` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

