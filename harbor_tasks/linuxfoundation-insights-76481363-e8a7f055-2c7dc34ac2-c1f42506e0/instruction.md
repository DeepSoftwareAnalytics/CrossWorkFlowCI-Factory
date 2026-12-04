# Repair the failing CI checks in linuxfoundation/insights

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **tests** — `.github/workflows/tests.yml` · Job ID `142625398934` · **failure** · Full log `/ci_context/logs/142625398934.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Repair the repository so that every originally failing check executes and passes. Preserve the behavior covered by its tests and assertions.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

## Behavioral Requirements
- Oversized chart row payloads must be rejected cleanly and boolean column values must be preserved during chart data validation.
- Expected exported identifier: `MAX_CHART_ROW_BYTES`
