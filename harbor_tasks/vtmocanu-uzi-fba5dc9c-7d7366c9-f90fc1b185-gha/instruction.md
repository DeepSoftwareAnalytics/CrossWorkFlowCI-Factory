# Repair the failing CI checks in vtmocanu/uzi

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **lint-controller** — `.github/workflows/ci.yml` · Job ID `110383635778` · **success**

- **helm-chart** — `.github/workflows/ci.yml` · Job ID `110383635973` · **success**

- **lint-repo** — `.github/workflows/ci.yml` · Job ID `110383636008` · **success**

- **test-agent-shard (2/2)** — `.github/workflows/ci.yml` · Job ID `110383636040` · **success**

- **validate-web** — `.github/workflows/ci.yml` · Job ID `110383636088` · **success**

- **lint-api** — `.github/workflows/ci.yml` · Job ID `110383636173` · **success**

- **changes** — `.github/workflows/ci.yml` · Job ID `110383636203` · **success**

- **validate-api** — `.github/workflows/ci.yml` · Job ID `110383636219` · **success**

- **validate-agent** — `.github/workflows/ci.yml` · Job ID `110383636233` · **success**

- **test-api-store-it** — `.github/workflows/ci.yml` · Job ID `110383636255` · **failure** · Full log `/ci_context/logs/110383636255.log`

- **test-web** — `.github/workflows/ci.yml` · Job ID `110383636284` · **success**

- **test-api** — `.github/workflows/ci.yml` · Job ID `110383636302` · **success**

- **test-web-browser** — `.github/workflows/ci.yml` · Job ID `110383636654` · **success**

- **validate-controller** — `.github/workflows/ci.yml` · Job ID `110383636667` · **success**

- **test-agent-shard (1/2)** — `.github/workflows/ci.yml` · Job ID `110383636779` · **success**

- **test-controller** — `.github/workflows/ci.yml` · Job ID `110383637329` · **success**

- **build-agent** — `.github/workflows/ci.yml` · Job ID `110384059418` · **skipped**

- **build-controller** — `.github/workflows/ci.yml` · Job ID `110384583499` · **success**

- **build-api** — `.github/workflows/ci.yml` · Job ID `110385516497` · **success**

- **build-web-mock** — `.github/workflows/ci.yml` · Job ID `110385614259` · **success**

- **build-web** — `.github/workflows/ci.yml` · Job ID `110385614318` · **success**

- **test-agent** — `.github/workflows/ci.yml` · Job ID `110385892859` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

