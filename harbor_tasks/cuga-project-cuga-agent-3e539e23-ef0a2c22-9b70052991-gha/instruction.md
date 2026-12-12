# Repair the failing CI checks in cuga-project/cuga-agent

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint** — `.github/workflows/tests.yml` · Job ID `123026863004` · **success**

- **pgvector Integration** — `.github/workflows/tests.yml` · Job ID `123026863345` · **success**

- **SDK integration** — `.github/workflows/tests.yml` · Job ID `123026863425` · **success**

- **Policy (e2e)** — `.github/workflows/tests.yml` · Job ID `123026863441` · **success**

- **Unit (tests/)** — `.github/workflows/tests.yml` · Job ID `123026863472` · **success**

- **Unit (graph)** — `.github/workflows/tests.yml` · Job ID `123026863486` · **success**

- **Events (offline)** — `.github/workflows/tests.yml` · Job ID `123026863610` · **success**

- **Policy (unit)** — `.github/workflows/tests.yml` · Job ID `123026863718` · **success**

- **Manager and load units** — `.github/workflows/tests.yml` · Job ID `123026863741` · **success**

- **Mocked load** — `.github/workflows/tests.yml` · Job ID `123026863935` · **failure** · Full log `/ci_context/logs/123026863935.log`

- **Unit Tests** — `.github/workflows/tests.yml` · Job ID `123028644375` · **failure** · Full log `/ci_context/logs/123028644375.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

