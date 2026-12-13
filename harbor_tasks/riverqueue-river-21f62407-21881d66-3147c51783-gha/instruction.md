# Repair the failing CI checks in riverqueue/river

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Port fixture tests** — `.github/workflows/conformance.yaml` · Job ID `113099007835` · **failure** · Full log `/ci_context/logs/113099007835.log`

- **Build** — `.github/workflows/js.yaml` · Job ID `113099007565` · **success**

- **Package archives** — `.github/workflows/js.yaml` · Job ID `113099007659` · **success**

- **Test (integration, PostgreSQL 18)** — `.github/workflows/js.yaml` · Job ID `113099007684` · **success**

- **Test (integration, PostgreSQL 16)** — `.github/workflows/js.yaml` · Job ID `113099007690` · **success**

- **Test (integration, PostgreSQL 17)** — `.github/workflows/js.yaml` · Job ID `113099007716` · **success**

- **Test (Node from .node-version)** — `.github/workflows/js.yaml` · Job ID `113099007729` · **failure** · Full log `/ci_context/logs/113099007729.log`

- **Examples** — `.github/workflows/js.yaml` · Job ID `113099007733` · **success**

- **Test (integration, PostgreSQL 15)** — `.github/workflows/js.yaml` · Job ID `113099007749` · **success**

- **Lint** — `.github/workflows/js.yaml` · Job ID `113099007769` · **success**

- **Test (Node 26.0.0)** — `.github/workflows/js.yaml` · Job ID `113099007813` · **failure** · Full log `/ci_context/logs/113099007813.log`

- **Test (integration, PostgreSQL 14)** — `.github/workflows/js.yaml` · Job ID `113099007841` · **success**

- **rust_versions (1.95)** — `.github/workflows/rust.yaml` · Job ID `113099008666` · **failure** · Full log `/ci_context/logs/113099008666.log`

- **postgres (14)** — `.github/workflows/rust.yaml` · Job ID `113099008742` · **failure** · Full log `/ci_context/logs/113099008742.log`

- **rust_versions (1.97)** — `.github/workflows/rust.yaml` · Job ID `113099008804` · **failure** · Full log `/ci_context/logs/113099008804.log`

- **rust_versions (1.96)** — `.github/workflows/rust.yaml` · Job ID `113099008827` · **failure** · Full log `/ci_context/logs/113099008827.log`

- **postgres (15)** — `.github/workflows/rust.yaml` · Job ID `113099008836` · **failure** · Full log `/ci_context/logs/113099008836.log`

- **postgres (18)** — `.github/workflows/rust.yaml` · Job ID `113099008838` · **failure** · Full log `/ci_context/logs/113099008838.log`

- **quality** — `.github/workflows/rust.yaml` · Job ID `113099008843` · **success**

- **postgres (16)** — `.github/workflows/rust.yaml` · Job ID `113099008869` · **failure** · Full log `/ci_context/logs/113099008869.log`

- **postgres (17)** — `.github/workflows/rust.yaml` · Job ID `113099008918` · **failure** · Full log `/ci_context/logs/113099008918.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

