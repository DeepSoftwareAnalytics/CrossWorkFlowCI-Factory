# Repair the failing CI checks in kividbio/kividb

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **detect-changes** — `.github/workflows/ci.yml` · Job ID `141267794946` · **success**

- **build-release** — `.github/workflows/ci.yml` · Job ID `141267837994` · **success**

- **lint** — `.github/workflows/ci.yml` · Job ID `141267838019` · **failure** · Full log `/ci_context/logs/141267838019.log`

- **build-tests** — `.github/workflows/ci.yml` · Job ID `141267838022` · **success**

- **regression-selftest** — `.github/workflows/ci.yml` · Job ID `141267838943` · **skipped**

- **test (1/6)** — `.github/workflows/ci.yml` · Job ID `141268816345` · **success**

- **test (5/6)** — `.github/workflows/ci.yml` · Job ID `141268816352` · **failure** · Full log `/ci_context/logs/141268816352.log`

- **test (2/6)** — `.github/workflows/ci.yml` · Job ID `141268816354` · **success**

- **test (6/6)** — `.github/workflows/ci.yml` · Job ID `141268816368` · **success**

- **test (3/6)** — `.github/workflows/ci.yml` · Job ID `141268816374` · **success**

- **test (4/6)** — `.github/workflows/ci.yml` · Job ID `141268816375` · **success**

- **mixed-version** — `.github/workflows/ci.yml` · Job ID `141268816400` · **success**

- **e2e** — `.github/workflows/ci.yml` · Job ID `141269609423` · **success**

- **redis-compat** — `.github/workflows/ci.yml` · Job ID `141269609506` · **success**

- **rust** — `.github/workflows/ci.yml` · Job ID `141271820149` · **failure** · Full log `/ci_context/logs/141271820149.log`

- **build-tests** — `.github/workflows/linux-verification.yml` · Job ID `141267794926` · **success**

- **cluster-24-node** — `.github/workflows/linux-verification.yml` · Job ID `141267795056` · **success**

- **traffic (tokio)** — `.github/workflows/linux-verification.yml` · Job ID `141267795065` · **success**

- **lint-linux-only** — `.github/workflows/linux-verification.yml` · Job ID `141267795082` · **success**

- **traffic (uring)** — `.github/workflows/linux-verification.yml` · Job ID `141267795112` · **success**

- **test-shard (3/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498287` · **success**

- **test-shard (1/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498290` · **success**

- **test-shard (2/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498301` · **success**

- **test-shard (6/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498302` · **success**

- **test-shard (4/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498337` · **success**

- **test-shard (5/6)** — `.github/workflows/linux-verification.yml` · Job ID `141268498344` · **failure** · Full log `/ci_context/logs/141268498344.log`

- **test-linux** — `.github/workflows/linux-verification.yml` · Job ID `141270879620` · **failure** · Full log `/ci_context/logs/141270879620.log`

- **summary** — `.github/workflows/linux-verification.yml` · Job ID `141271380702` · **failure** · Full log `/ci_context/logs/141271380702.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

