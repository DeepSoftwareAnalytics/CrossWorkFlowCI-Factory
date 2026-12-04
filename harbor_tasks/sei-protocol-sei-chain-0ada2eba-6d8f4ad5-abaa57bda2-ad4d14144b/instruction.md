# Repair the failing CI checks in sei-protocol/sei-chain

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **Compile with Mock Balances** — `.github/workflows/mock_balances_build.yml` · Job ID `134149987886` · **failure** · Full log `/ci_context/logs/134149987886.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.
