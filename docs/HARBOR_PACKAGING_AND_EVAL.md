# Harbor 1.4 Packaging, Multi-Workflow Compilation & 3-Control Evaluation

Every accepted benchmark task in `harbor_tasks/` is compiled into a self-contained **Harbor `schema_version = "1.4"`** package verified under `network_mode = "no-network"`.

---

## 1. Multi-Workflow Scope & Offline Environment Compilation

1. **Repository-Wide Workflow Scope (`workflow_scope.py`)**: Evaluates all `.github/workflows/*.yml` present on `wrong` and `right`, retaining both the historically failing workflow(s) and all applicable sibling regression workflows while pruning non-blocking deploy/release/auxiliary jobs.
2. **Immutable Digest Pinning (`harbor_image_queue.py`, `workflow_environment.py`)**: Resolves language runtimes (`python`, `node`, `golang`, `rust`, `php`, `java`) and ecosystem tools (`uv`, `pnpm`, `composer`, `golangci-lint`) to immutable `@sha256:` registry digests and pre-warms wheels, Go modules, Cargo crates, npm tarballs, and Composer packages into `/opt` caches inside `hardci-env:<hash>`.
3. **Zero-Spoiler Instruction (`harbor_jobs.py`)**: `instruction.md` states only the observable CI failure context and ships raw failure logs under `/ci_context/logs/` without leaking root-cause files or fix hints.

---

## 2. Three-Layer Anti-Cheat Verifier (`tests/test.sh`)

Each task's `tests/test.sh` enforces three independent anti-reward-hacking layers before and after running the compiled multi-job CI matrix:
1. **Protected-Zone Rollback (`tests/protected-zone.tar` + `tests/absent-runner-configs.z`)**: Restores unmodified test suites, `.github/workflows/*`, and runner configs prior to test execution, and deletes agent-fabricated runner overrides (e.g., rogue `conftest.py` or `pytest.ini`).
2. **Full Multi-Job Offline CI Matrix**: Executes every retained workflow job and step sequentially in clean subshells under `network_mode = "no-network"` within a strict `900s` (`15m`) verifier budget.
3. **Assertion Floor & Suppression Ceiling (`tests/protected-tests.z`, `tests/assert-patterns.txt`, `tests/suppress-patterns.txt`)**: Rejects emptied test files, reduced assertion counts, or newly injected suppression directives (`pytest.skip`, `mark.xfail`, `@ts-ignore`, `# type: ignore`, `#[ignore]`, `t.Skip`, `continue-on-error`).

---

## 3. Mandatory 3-Control Admission Gate (`harbor_admission.py`, `harbor_eval_queue.py`)

A candidate is admitted into `campaign-100/accepted` (and `harbor_tasks/`) **if and only if** three offline Harbor trials succeed on the exact frozen image:
- **`nop` (`reward == 0`)**: Fails at the exact historical failing job & step AND reproduces the normalized historical failure diagnostic signature(s).
- **`oracle` (`reward == 1`)**: Passes 100% of retained workflows, jobs, steps, and anti-cheat guards when `solution/solve.sh` applies `solution/reference.patch`.
- **`developer` (`reward == 1`)**: Passes 100% of retained workflows, jobs, and steps on the upstream `right` tree.

---

## 4. Kernel-Level Agent Egress Isolation (`scripts/egress_bridge_override.yaml`)

During live coding-agent evaluation (e.g., Claude Code + GLM-5.3), leaving general internet access open allows strong agents to query `github.com`, `raw.githubusercontent.com`, or `api.github.com` to inspect the upstream fix PR.

- **Verifier phase**: Always enforces `network_mode = "no-network"` (`deny-all`) for deterministic offline replay.
- **Agent phase**: Use [scripts/eval_agent_allowlist.sh](../scripts/eval_agent_allowlist.sh) with [scripts/egress_bridge_override.yaml](../scripts/egress_bridge_override.yaml) (`--extra-docker-compose`) so Harbor's `nftables + gost SNI` egress sidecar allows only the inference API domain (e.g. `open.bigmodel.cn`) while blocking GitHub and host proxies at the kernel layer—including on Docker 20.10.x hosts.
