# Repair the failing CI checks in openstory-so/openstory

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **build-e2e** — `.github/workflows/test.yml` · Job ID `139651130392` · **success**

- **unit (2/4)** — `.github/workflows/test.yml` · Job ID `139651130669` · **success**

- **unit (1/4)** — `.github/workflows/test.yml` · Job ID `139651130702` · **success**

- **unit (3/4)** — `.github/workflows/test.yml` · Job ID `139651130703` · **success**

- **checks** — `.github/workflows/test.yml` · Job ID `139651130758` · **failure** · Full log `/ci_context/logs/139651130758.log`

- **unit (4/4)** — `.github/workflows/test.yml` · Job ID `139651130875` · **success**

- **e2e (4/4)** — `.github/workflows/test.yml` · Job ID `139651444013` · **success**

- **e2e-full-pipeline (2/2)** — `.github/workflows/test.yml` · Job ID `139651444025` · **success**

- **e2e-full-pipeline (1/2)** — `.github/workflows/test.yml` · Job ID `139651444080` · **success**

- **e2e (3/4)** — `.github/workflows/test.yml` · Job ID `139651444141` · **success**

- **e2e (2/4)** — `.github/workflows/test.yml` · Job ID `139651444222` · **success**

- **e2e (1/4)** — `.github/workflows/test.yml` · Job ID `139651444487` · **success**

- **test** — `.github/workflows/test.yml` · Job ID `139651627295` · **failure** · Full log `/ci_context/logs/139651627295.log`

- **e2e** — `.github/workflows/test.yml` · Job ID `139652126397` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

