# Repair the failing CI checks in sandbox-quantum/switch

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Detect changed trees** — `.github/workflows/pr-ci.yml` · Job ID `132642092673` · **success**

- **Secret scan (gitleaks)** — `.github/workflows/pr-ci.yml` · Job ID `132642093062` · **success**

- **Backend (core) tests (2/3)** — `.github/workflows/pr-ci.yml` · Job ID `132642141620` · **success**

- **Backend (core)** — `.github/workflows/pr-ci.yml` · Job ID `132642141626` · **success**

- **Backend (core) tests (3/3)** — `.github/workflows/pr-ci.yml` · Job ID `132642141627` · **success**

- **Switch Console** — `.github/workflows/pr-ci.yml` · Job ID `132642141637` · **success**

- **Switch Console (Windows)** — `.github/workflows/pr-ci.yml` · Job ID `132642141653` · **success**

- **Backend (core) tests (1/3)** — `.github/workflows/pr-ci.yml` · Job ID `132642141740` · **success**

- **Gateway UI** — `.github/workflows/pr-ci.yml` · Job ID `132642141741` · **failure** · Full log `/ci_context/logs/132642141741.log`

- **E2E fast lane / fast lane** — `.github/workflows/pr-ci.yml` · Job ID `132642141794` · **success**

- **E2E browser lane (v2 layout) / browser lane (new layout)** — `.github/workflows/pr-ci.yml` · Job ID `132642141949` · **success**

- **E2E browser lane (current layout) / browser lane** — `.github/workflows/pr-ci.yml` · Job ID `132642142004` · **success**

- **Helm chart** — `.github/workflows/pr-ci.yml` · Job ID `132642142797` · **skipped**

- **Artifact registry** — `.github/workflows/pr-ci.yml` · Job ID `132642143453` · **skipped**

- **Morning report** — `.github/workflows/pr-ci.yml` · Job ID `132642143539` · **skipped**

- **Migration heads on merge** — `.github/workflows/pr-ci.yml` · Job ID `132642143634` · **skipped**

- **Decision service** — `.github/workflows/pr-ci.yml` · Job ID `132642143697` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

