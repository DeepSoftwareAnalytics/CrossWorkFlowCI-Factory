# Repair the failing CI checks in nats-io/nats-server

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Lint** — `.github/workflows/tests.yaml` · Job ID `146256105439` · **success**

- **Build (Minimum Go, windows-2025)** — `.github/workflows/tests.yaml` · Job ID `146256665077` · **success**

- **Build (Latest Go)** — `.github/workflows/tests.yaml` · Job ID `146256665103` · **success**

- **Build (Minimum Go, windows-2022)** — `.github/workflows/tests.yaml` · Job ID `146256665106` · **success**

- **Build (Minimum Go)** — `.github/workflows/tests.yaml` · Job ID `146256665183` · **success**

- **Test JetStream Cluster 3** — `.github/workflows/tests.yaml` · Job ID `146256938140` · **success**

- **Test JetStream Cluster 2** — `.github/workflows/tests.yaml` · Job ID `146256938170` · **success**

- **Test No-Race 2** — `.github/workflows/tests.yaml` · Job ID `146256938174` · **success**

- **Test JetStream** — `.github/workflows/tests.yaml` · Job ID `146256938175` · **success**

- **Test Raft** — `.github/workflows/tests.yaml` · Job ID `146256938186` · **success**

- **Test JetStream Consumers** — `.github/workflows/tests.yaml` · Job ID `146256938193` · **success**

- **Test MQTT** — `.github/workflows/tests.yaml` · Job ID `146256938206` · **success**

- **Test No-Race 1** — `.github/workflows/tests.yaml` · Job ID `146256938227` · **success**

- **Test Other Packages** — `.github/workflows/tests.yaml` · Job ID `146256938229` · **success**

- **Test Stores** — `.github/workflows/tests.yaml` · Job ID `146256938238` · **success**

- **Test Message Tracing** — `.github/workflows/tests.yaml` · Job ID `146256938240` · **success**

- **Test JetStream Cluster 1** — `.github/workflows/tests.yaml` · Job ID `146256938260` · **success**

- **Test JWT** — `.github/workflows/tests.yaml` · Job ID `146256938262` · **success**

- **Test JetStream Cluster 4** — `.github/workflows/tests.yaml` · Job ID `146256938282` · **failure** · Full log `/ci_context/logs/146256938282.log`

- **Test Remaining Server Tests** — `.github/workflows/tests.yaml` · Job ID `146256938305` · **failure** · Full log `/ci_context/logs/146256938305.log`

- **Test JetStream Supercluster** — `.github/workflows/tests.yaml` · Job ID `146256938315` · **success**

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

