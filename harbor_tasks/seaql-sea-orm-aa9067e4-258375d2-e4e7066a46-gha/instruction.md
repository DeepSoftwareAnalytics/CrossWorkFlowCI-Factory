# Repair the failing CI checks in SeaQL/sea-orm

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Clippy** — `.github/workflows/rust.yml` · Job ID `108982739279` · **success**

- **Examples (loco_seaography jsonrpsee_example parquet_example proxy_gluesql_example)** — `.github/workflows/rust.yml` · Job ID `108982739560` · **success**

- **Examples (rocket_example salvo_example tonic_example quickstart)** — `.github/workflows/rust.yml` · Job ID `108982739580` · **success**

- **Init** — `.github/workflows/rust.yml` · Job ID `108982739640` · **success**

- **Unit Test** — `.github/workflows/rust.yml` · Job ID `108982739657` · **success**

- **Examples (rocket_okapi_example actix_example graphql_example basic)** — `.github/workflows/rust.yml` · Job ID `108982739689` · **success**

- **Rustfmt & Taplo** — `.github/workflows/rust.yml` · Job ID `108982739693` · **success**

- **Examples (loco_example seaography_example axum_example)** — `.github/workflows/rust.yml` · Job ID `108982739766` · **success**

- **Examples (react_admin loco_starter poem_example)** — `.github/workflows/rust.yml` · Job ID `108982739793` · **success**

- **CLI Test** — `.github/workflows/rust.yml` · Job ID `108982740393` · **success**

- **SQLite (tokio)** — `.github/workflows/rust.yml` · Job ID `108982809965` · **failure** · Full log `/ci_context/logs/108982809965.log`

- **MariaDB (lts, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `108982809971` · **success**

- **Postgres (14, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `108982810132` · **success**

- **Compile (build)** — `.github/workflows/rust.yml` · Job ID `108982810160` · **success**

- **rusqlite** — `.github/workflows/rust.yml` · Job ID `108982810168` · **failure** · Full log `/ci_context/logs/108982810168.log`

- **Compile (tokio rustls postgres)** — `.github/workflows/rust.yml` · Job ID `108982810194` · **success**

- **Compile (tokio rustls mysql)** — `.github/workflows/rust.yml` · Job ID `108982810227` · **success**

- **Postgres (16, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `108982810257` · **success**

- **MySQL (5.7, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `108982810318` · **success**

- **MySQL (lts, tokio, native-tls)** — `.github/workflows/rust.yml` · Job ID `108982810643` · **success**

- **CLI** — `.github/workflows/rust.yml` · Job ID `108982812032` · **skipped**

- **Issues Matrix** — `.github/workflows/rust.yml` · Job ID `108982812486` · **skipped**

- **Issues** — `.github/workflows/rust.yml` · Job ID `108982814315` · **skipped**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

