# Repair the failing CI checks in LeslieLeung/glean

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint & Type Check** — `.github/workflows/ci-backend.yml` · Job ID `143333357150` · **success**

- **Vector schema (milvus_upgrade_on_plain_postgres)** — `.github/workflows/ci-backend.yml` · Job ID `143333357383` · **success**

- **Tests** — `.github/workflows/ci-backend.yml` · Job ID `143333357585` · **failure** · Full log `/ci_context/logs/143333357585.log`

- **Vector schema (cross_backend_downgrade_and_reupgrade)** — `.github/workflows/ci-backend.yml` · Job ID `143333357592` · **success**

- **Vector schema (fresh_pgvector)** — `.github/workflows/ci-backend.yml` · Job ID `143333357594` · **success**

- **Compose config (production-pgvector)** — `.github/workflows/ci-backend.yml` · Job ID `143333357633` · **success**

- **Compose config (development-milvus)** — `.github/workflows/ci-backend.yml` · Job ID `143333357650` · **success**

- **Compose config (development-pgvector)** — `.github/workflows/ci-backend.yml` · Job ID `143333357677` · **success**

- **Vector schema (runtime_provision_after_milvus)** — `.github/workflows/ci-backend.yml` · Job ID `143333357708` · **success**

- **Compose config (production-milvus)** — `.github/workflows/ci-backend.yml` · Job ID `143333357790` · **success**

- **Compose config (production-pgvector-article-renderer)** — `.github/workflows/ci-backend.yml` · Job ID `143333357823` · **success**

- **Compose config (test-database)** — `.github/workflows/ci-backend.yml` · Job ID `143333357827` · **success**

- **Compose config (production-milvus-article-renderer)** — `.github/workflows/ci-backend.yml` · Job ID `143333357867` · **success**

- **Compose config (local-override)** — `.github/workflows/ci-backend.yml` · Job ID `143333357926` · **success**

- **Vector schema (pgvector_crud)** — `.github/workflows/ci-backend.yml` · Job ID `143333358035` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

