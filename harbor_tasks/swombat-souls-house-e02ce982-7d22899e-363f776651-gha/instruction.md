# Repair the failing CI checks in swombat/souls-house

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Plan CI suites** — `.github/workflows/ci.yml` · Job ID `144124300031` · **success**

- **CI v1 #1251 5e60176bd08475f82b53b916d3ff7a87932dc6b5 c697c0e4fd0c6bdb1ca7d8449becdfaf06a59757** — `.github/workflows/ci.yml` · Job ID `144124399553` · **success**

- **Frontend unit tests** — `.github/workflows/ci.yml` · Job ID `144124399597` · **failure** · Full log `/ci_context/logs/144124399597.log`

- **e2e (5/10)** — `.github/workflows/ci.yml` · Job ID `144124399824` · **success**

- **rails (3/4)** — `.github/workflows/ci.yml` · Job ID `144124399851` · **failure** · Full log `/ci_context/logs/144124399851.log`

- **rails (2/4)** — `.github/workflows/ci.yml` · Job ID `144124399870` · **failure** · Full log `/ci_context/logs/144124399870.log`

- **rails (1/4)** — `.github/workflows/ci.yml` · Job ID `144124399877` · **failure** · Full log `/ci_context/logs/144124399877.log`

- **e2e (8/10)** — `.github/workflows/ci.yml` · Job ID `144124399890` · **success**

- **e2e (6/10)** — `.github/workflows/ci.yml` · Job ID `144124399894` · **success**

- **rails (4/4)** — `.github/workflows/ci.yml` · Job ID `144124399897` · **failure** · Full log `/ci_context/logs/144124399897.log`

- **e2e (1/10)** — `.github/workflows/ci.yml` · Job ID `144124399898` · **failure** · Full log `/ci_context/logs/144124399898.log`

- **e2e (9/10)** — `.github/workflows/ci.yml` · Job ID `144124399916` · **success**

- **e2e (3/10)** — `.github/workflows/ci.yml` · Job ID `144124399957` · **success**

- **e2e (10/10)** — `.github/workflows/ci.yml` · Job ID `144124399959` · **success**

- **e2e (4/10)** — `.github/workflows/ci.yml` · Job ID `144124399962` · **success**

- **components (1/1)** — `.github/workflows/ci.yml` · Job ID `144124399967` · **success**

- **e2e (2/10)** — `.github/workflows/ci.yml` · Job ID `144124399979` · **success**

- **e2e (7/10)** — `.github/workflows/ci.yml` · Job ID `144124400039` · **success**

- **Python runtime tests** — `.github/workflows/ci.yml` · Job ID `144124402676` · **skipped**

- **CI result** — `.github/workflows/ci.yml` · Job ID `144129636442` · **failure** · Full log `/ci_context/logs/144129636442.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

