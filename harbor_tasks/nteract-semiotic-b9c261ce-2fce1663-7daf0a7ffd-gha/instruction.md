# Repair the failing CI checks in nteract/semiotic

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Build, type, and API contracts (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103875363421` · **success**

- **Docs and production package checks (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103875363546` · **success**

- **Preflight gates (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103875363564` · **failure** · Full log `/ci_context/logs/103875363564.log`

- **Coverage shard 1/2 (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103875363616` · **success**

- **Smoke (Node 26.x)** — `.github/workflows/node.js.yml` · Job ID `103875363621` · **failure** · Full log `/ci_context/logs/103875363621.log`

- **Performance regression** — `.github/workflows/node.js.yml` · Job ID `103875363631` · **success**

- **Coverage shard 2/2 (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103875363677` · **failure** · Full log `/ci_context/logs/103875363677.log`

- **Smoke (Node 24.x)** — `.github/workflows/node.js.yml` · Job ID `103875363931` · **failure** · Full log `/ci_context/logs/103875363931.log`

- **Docs examples (Chromium)** — `.github/workflows/node.js.yml` · Job ID `103875614782` · **skipped**

- **e2e** — `.github/workflows/node.js.yml` · Job ID `103875615001` · **skipped**

- **Merged coverage gate (Node 22)** — `.github/workflows/node.js.yml` · Job ID `103876607777` · **skipped**

- **testing** — `.github/workflows/node.js.yml` · Job ID `103877214208` · **failure** · Full log `/ci_context/logs/103877214208.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

