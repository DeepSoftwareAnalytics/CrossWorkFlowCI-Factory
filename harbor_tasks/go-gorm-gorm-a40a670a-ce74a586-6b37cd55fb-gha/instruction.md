# Repair the failing CI checks in go-gorm/gorm

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **sqlite (oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739287571` · **cancelled**

- **postgres (postgres:14, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288010` · **success**

- **mariadb (mariadb:latest, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288035` · **success**

- **mariadb (mariadb:latest, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288071` · **success**

- **sqlserver (stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288085` · **success**

- **postgres (postgres:13, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288096` · **success**

- **postgres (postgres:latest, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288121` · **success**

- **sqlite (stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288123` · **failure** · Full log `/ci_context/logs/129739288123.log`

- **mysql (mysql:5.7, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288127` · **success**

- **mysql (mysql:9, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288150` · **success**

- **mysql (mysql:8, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288158` · **success**

- **postgres (postgres:15, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288159` · **success**

- **gaussdb (opengauss/opengauss:7.0.0-RC1.B023, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288160` · **success**

- **tidb (v6.5.0, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288161` · **success**

- **tidb (v6.5.0, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288167` · **success**

- **gaussdb (opengauss/opengauss:7.0.0-RC1.B023, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288208` · **success**

- **mysql (mysql:5.7, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288216` · **success**

- **mysql (mysql:8, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288225` · **success**

- **postgres (postgres:13, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288236` · **success**

- **postgres (postgres:14, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288238` · **success**

- **mysql (mysql:9, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288247` · **success**

- **postgres (postgres:latest, oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288252` · **success**

- **postgres (postgres:15, stable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288263` · **success**

- **sqlserver (oldstable, ubuntu-latest)** — `.github/workflows/tests.yml` · Job ID `129739288405` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

