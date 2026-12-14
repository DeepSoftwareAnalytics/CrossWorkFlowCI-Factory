# Repair the failing CI checks in open-telemetry/opentelemetry-go

The repository is available at `/app`, checked out at the failing commit. The list below gives the outcome of every job in the included historical workflow runs. Each job marked `failure` has its complete original log.

## Historical jobs

- **test-race** — `.github/workflows/ci.yml` · Job ID `106755341681` · **failure** · Full log `/ci_context/logs/106755341681.log`

- **lint** — `.github/workflows/ci.yml` · Job ID `106755341714` · **failure** · Full log `/ci_context/logs/106755341714.log`

- **govulncheck** — `.github/workflows/ci.yml` · Job ID `106755341740` · **failure** · Full log `/ci_context/logs/106755341740.log`

- **test-bench** — `.github/workflows/ci.yml` · Job ID `106755341744` · **failure** · Full log `/ci_context/logs/106755341744.log`

- **test-tools** — `.github/workflows/ci.yml` · Job ID `106755341873` · **success**

- **test-coverage** — `.github/workflows/ci.yml` · Job ID `106755342111` · **failure** · Full log `/ci_context/logs/106755342111.log`

- **compatibility-test (1.27.0, ubuntu-latest, linux, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342168` · **cancelled**

- **test-concurrent-safe** — `.github/workflows/ci.yml` · Job ID `106755342170` · **failure** · Full log `/ci_context/logs/106755342170.log`

- **compatibility-test (1.27.0, macos-latest, darwin, arm64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342204` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, linux, 386, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342228` · **cancelled**

- **compatibility-test (1.27.0, windows-latest, windows, 386, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342259` · **cancelled**

- **compatibility-test (1.27.0, windows-latest, windows, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342264` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, linux, riscv64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342279` · **cancelled**

- **compatibility-test (1.27.0, macos-latest, darwin, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342281` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, js, wasm, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342287` · **failure** · Full log `/ci_context/logs/106755342287.log`

- **compatibility-test (1.27.0, ubuntu-latest, aix, ppc64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342301` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, windows, arm64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342303` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, linux, s390x, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342345` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, linux, arm, 7, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342348` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, 386, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342367` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-22.04-arm, linux, arm64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342376` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, linux, ppc64le, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342383` · **cancelled**

- **compatibility-test (1.27.0, ubuntu-latest, windows, arm64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342385` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, aix, ppc64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342388` · **cancelled**

- **compatibility-test (1.26.0, macos-latest, darwin, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342392` · **cancelled**

- **compatibility-test (1.26.0, macos-latest, darwin, arm64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342410` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, arm, 7, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342442` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-22.04-arm, linux, arm64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342444` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, js, wasm, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342462` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, ppc64le, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342500` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, riscv64, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342511` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342538` · **cancelled**

- **compatibility-test (1.26.0, windows-latest, windows, amd64, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342558` · **cancelled**

- **compatibility-test (1.26.0, windows-latest, windows, 386, test-short)** — `.github/workflows/ci.yml` · Job ID `106755342569` · **cancelled**

- **compatibility-test (1.26.0, ubuntu-latest, linux, s390x, cross-build)** — `.github/workflows/ci.yml` · Job ID `106755342653` · **cancelled**

- **codecov** — `.github/workflows/ci.yml` · Job ID `106755541942` · **skipped**

- **test-compatibility** — `.github/workflows/ci.yml` · Job ID `106755961911` · **failure** · Full log `/ci_context/logs/106755961911.log`

## Requirements

1. Read the logs for every failed job. Use them and the source in `/app` to identify the cause of each observed failure.
2. Diagnose and repair the root cause across the implementation (and update or add tests when legitimately needed to match the fix) so that every originally failing check executes and passes, while preserving all intended behavior and regression coverage.
3. Keep the other required CI checks passing. Do not skip or disable checks, weaken assertions, suppress failures, or modify the benchmark verifier.

