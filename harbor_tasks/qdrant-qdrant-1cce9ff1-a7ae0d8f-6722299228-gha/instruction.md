# Repair the failing CI checks in qdrant/qdrant

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-consensus-compose** — `.github/workflows/integration-tests.yml` · Job ID `106700492867` · **success**

- **test-shard-snapshot-api-s3-minio** — `.github/workflows/integration-tests.yml` · Job ID `106700492964` · **success**

- **integration-tests** — `.github/workflows/integration-tests.yml` · Job ID `106700492997` · **success**

- **test-consistency** — `.github/workflows/integration-tests.yml` · Job ID `106700493065` · **success**

- **e2e-tests** — `.github/workflows/integration-tests.yml` · Job ID `106700493100` · **success**

- **integration-tests-consensus** — `.github/workflows/integration-tests.yml` · Job ID `106700493131` · **failure** · Full log `/ci_context/logs/106700493131.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

