# Repair the failing CI checks in Marker-Inc-Korea/AutoRAG

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **sbom** — `.github/workflows/supply-chain.yml` · Job ID `140322491587` · **success**

- **dependency-review** — `.github/workflows/supply-chain.yml` · Job ID `140322491821` · **success**

- **osv-pr / osv-scan** — `.github/workflows/supply-chain.yml` · Job ID `140322491899` · **success**

- **license-notice-gate** — `.github/workflows/supply-chain.yml` · Job ID `140322491907` · **failure** · Full log `/ci_context/logs/140322491907.log`

- **osv-full** — `.github/workflows/supply-chain.yml` · Job ID `140322493063` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

