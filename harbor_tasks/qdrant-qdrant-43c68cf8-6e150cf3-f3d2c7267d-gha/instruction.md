# Repair the failing CI checks in qdrant/qdrant

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-consensus-compose** — `.github/workflows/integration-tests.yml` · Job ID `140650500540` · **success**

- **test-shard-snapshot-api-s3-minio** — `.github/workflows/integration-tests.yml` · Job ID `140650500867` · **success**

- **build-qdrant** — `.github/workflows/integration-tests.yml` · Job ID `140650500868` · **success**

- **build-e2e-image** — `.github/workflows/integration-tests.yml` · Job ID `140650500940` · **success**

- **test-consistency** — `.github/workflows/integration-tests.yml` · Job ID `140650501002` · **success**

- **integration-tests (single)** — `.github/workflows/integration-tests.yml` · Job ID `140651729980` · **success**

- **integration-tests-consensus (2)** — `.github/workflows/integration-tests.yml` · Job ID `140651730053` · **failure** · Full log `/ci_context/logs/140651730053.log`

- **integration-tests (distributed)** — `.github/workflows/integration-tests.yml` · Job ID `140651730059` · **success**

- **integration-tests-consensus (3)** — `.github/workflows/integration-tests.yml` · Job ID `140651730325` · **success**

- **integration-tests-consensus (1)** — `.github/workflows/integration-tests.yml` · Job ID `140651730391` · **success**

- **e2e-tests (compatibility-1)** — `.github/workflows/integration-tests.yml` · Job ID `140652326489` · **success**

- **e2e-tests (other)** — `.github/workflows/integration-tests.yml` · Job ID `140652326501` · **success**

- **e2e-tests (compatibility-3)** — `.github/workflows/integration-tests.yml` · Job ID `140652326508` · **success**

- **e2e-tests (compatibility-2)** — `.github/workflows/integration-tests.yml` · Job ID `140652326521` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

