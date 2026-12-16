# Repair the failing CI checks in chatwoot/chatwoot

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **frontend-tests** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207508` · **failure** · Full log `/ci_context/logs/117531207508.log`

- **security-scan** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207704` · **success**

- **lint-frontend** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207754` · **success**

- **backend-tests (16, 15)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207800` · **success**

- **backend-tests (16, 3)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207846` · **success**

- **backend-tests (16, 9)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207849` · **success**

- **backend-tests (16, 2)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207858` · **success**

- **backend-tests (16, 12)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207866` · **success**

- **backend-tests (16, 1)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207912` · **success**

- **backend-tests (16, 7)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207958` · **success**

- **backend-tests (16, 0)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207969` · **success**

- **backend-tests (16, 6)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207977` · **success**

- **backend-tests (16, 4)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207989` · **success**

- **backend-tests (16, 5)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207993` · **success**

- **backend-tests (16, 8)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531207994` · **success**

- **backend-tests (16, 10)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531208005` · **success**

- **lint-backend** — `.github/workflows/run_foss_spec.yml` · Job ID `117531208011` · **success**

- **backend-tests (16, 13)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531208037` · **success**

- **backend-tests (16, 14)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531208071` · **success**

- **backend-tests (16, 11)** — `.github/workflows/run_foss_spec.yml` · Job ID `117531208187` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

