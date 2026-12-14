# Repair the failing CI checks in tensorly/tensorly

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **build (numpy, 3.12)** — `.github/workflows/test.yml` · Job ID `146198111282` · **success**

- **build (jax, 3.13, einsum, true)** — `.github/workflows/test.yml` · Job ID `146198111475` · **success**

- **build (paddle, 3.12)** — `.github/workflows/test.yml` · Job ID `146198111539` · **success**

- **build (numpy, 3.11, einsum)** — `.github/workflows/test.yml` · Job ID `146198111568` · **success**

- **build (pytorch, 3.12)** — `.github/workflows/test.yml` · Job ID `146198111577` · **failure** · Full log `/ci_context/logs/146198111577.log`

- **build (tensorflow, 3.12, einsum, true)** — `.github/workflows/test.yml` · Job ID `146198111688` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

