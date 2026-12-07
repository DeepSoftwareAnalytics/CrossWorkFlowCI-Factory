# Repair the failing CI checks in seaql/sea-orm

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Unit Test** — `.github/workflows/rust.yml` · Job ID `132893475250` · **success**

- **Examples (loco_seaography jsonrpsee_example parquet_example proxy_gluesql_example)** — `.github/workflows/rust.yml` · Job ID `132893475443` · **success**

- **Init** — `.github/workflows/rust.yml` · Job ID `132893475455` · **success**

- **Rustfmt & Taplo** — `.github/workflows/rust.yml` · Job ID `132893475472` · **failure** · Full log `/ci_context/logs/132893475472.log`

- **Examples (rocket_example salvo_example tonic_example quickstart)** — `.github/workflows/rust.yml` · Job ID `132893475476` · **success**

- **CLI Test** — `.github/workflows/rust.yml` · Job ID `132893475499` · **success**

- **Examples (loco_example seaography_example axum_example)** — `.github/workflows/rust.yml` · Job ID `132893475514` · **success**

- **Clippy** — `.github/workflows/rust.yml` · Job ID `132893475538` · **success**

- **Build Script Whitelist** — `.github/workflows/rust.yml` · Job ID `132893475563` · **success**

- **Examples (react_admin loco_starter poem_example)** — `.github/workflows/rust.yml` · Job ID `132893475571` · **success**

- **Examples (rocket_okapi_example actix_example graphql_example basic)** — `.github/workflows/rust.yml` · Job ID `132893475581` · **success**

- **rusqlite** — `.github/workflows/rust.yml` · Job ID `132893522604` · **success**

- **SQLite (tokio)** — `.github/workflows/rust.yml` · Job ID `132893522658` · **failure** · Full log `/ci_context/logs/132893522658.log`

- **Compile (build)** — `.github/workflows/rust.yml` · Job ID `132893522660` · **success**

- **Build Postgres tests (tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132893522680` · **success**

- **Build MySQL tests (tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132893522703` · **success**

- **Compile (tokio rustls postgres)** — `.github/workflows/rust.yml` · Job ID `132893522710` · **success**

- **Compile (tokio rustls mysql)** — `.github/workflows/rust.yml` · Job ID `132893522719` · **success**

- **CLI** — `.github/workflows/rust.yml` · Job ID `132893523728` · **skipped**

- **Issues Matrix** — `.github/workflows/rust.yml` · Job ID `132893524198` · **skipped**

- **Issues** — `.github/workflows/rust.yml` · Job ID `132893525031` · **skipped**

- **Postgres (16, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132894506309` · **success**

- **Postgres (14, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132894506345` · **success**

- **MySQL (5.7, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132894578714` · **success**

- **MariaDB (lts, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132894578718` · **success**

- **MySQL (lts, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `132894578760` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

