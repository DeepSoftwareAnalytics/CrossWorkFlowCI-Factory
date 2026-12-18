# Repair the failing CI checks in Lawyer-ray/FachuanHybridSystem

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **backend (3.12)** — `.github/workflows/backend-ci.yml` · Job ID `122766040915` · **success**

- **backend-integration-smoke (3.12)** — `.github/workflows/backend-ci.yml` · Job ID `122766041207` · **failure** · Full log `/ci_context/logs/122766041207.log`

- **privacy-review** — `.github/workflows/backend-ci.yml` · Job ID `122766041272` · **success**

- **backend-unit-coverage (3.12)** — `.github/workflows/backend-ci.yml` · Job ID `122766041275` · **success**

- **backend-security-guard** — `.github/workflows/backend-ci.yml` · Job ID `122766041413` · **success**

- **backend-property-smoke (3.12)** — `.github/workflows/backend-ci.yml` · Job ID `122766041420` · **success**

- **backend-e2e-nightly** — `.github/workflows/backend-ci.yml` · Job ID `122766042630` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

