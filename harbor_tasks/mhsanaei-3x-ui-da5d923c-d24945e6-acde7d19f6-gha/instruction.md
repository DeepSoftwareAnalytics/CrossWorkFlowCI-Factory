# Repair the failing CI checks in MHSanaei/3x-ui

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **govulncheck** — `.github/workflows/ci.yml` · Job ID `145565416715` · **success**

- **golangci** — `.github/workflows/ci.yml` · Job ID `145565416870` · **success**

- **postgres-durable-first** — `.github/workflows/ci.yml` · Job ID `145565416890` · **success**

- **frontend** — `.github/workflows/ci.yml` · Job ID `145565416897` · **success**

- **xray-e2e** — `.github/workflows/ci.yml` · Job ID `145565416922` · **success**

- **node-e2e** — `.github/workflows/ci.yml` · Job ID `145565416936` · **success**

- **go-test** — `.github/workflows/ci.yml` · Job ID `145565416942` · **failure** · Full log `/ci_context/logs/145565416942.log`

- **shell-lint** — `.github/workflows/ci.yml` · Job ID `145565416955` · **success**

- **postgres-migration** — `.github/workflows/ci.yml` · Job ID `145565416975` · **success**

- **codegen** — `.github/workflows/ci.yml` · Job ID `145565416981` · **success**

- **race** — `.github/workflows/ci.yml` · Job ID `145565416990` · **failure** · Full log `/ci_context/logs/145565416990.log`

- **fuzz-smoke** — `.github/workflows/ci.yml` · Job ID `145565417005` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

