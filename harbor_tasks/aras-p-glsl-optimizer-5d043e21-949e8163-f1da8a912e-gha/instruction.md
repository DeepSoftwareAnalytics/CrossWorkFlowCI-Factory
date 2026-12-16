# Repair the failing CI checks in aras-p/glsl-optimizer

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **windows (Release)** — `.github/workflows/build.yml` · Job ID `127300604043` · **failure** · Full log `/ci_context/logs/127300604043.log`

- **linux (Release)** — `.github/workflows/build.yml` · Job ID `127300604183` · **failure** · Full log `/ci_context/logs/127300604183.log`

- **windows (Debug)** — `.github/workflows/build.yml` · Job ID `127300604212` · **failure** · Full log `/ci_context/logs/127300604212.log`

- **mac (Release)** — `.github/workflows/build.yml` · Job ID `127300604295` · **failure** · Full log `/ci_context/logs/127300604295.log`

- **linux (Debug)** — `.github/workflows/build.yml` · Job ID `127300604567` · **failure** · Full log `/ci_context/logs/127300604567.log`

- **mac (Debug)** — `.github/workflows/build.yml` · Job ID `127300604571` · **failure** · Full log `/ci_context/logs/127300604571.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

