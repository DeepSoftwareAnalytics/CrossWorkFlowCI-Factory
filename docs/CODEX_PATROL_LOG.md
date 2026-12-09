# Codex Layer-2 Patrol & Chief-Architect Handoff Log

> **Architecture**:
> - **Layer 1 (`scripts/zero_token_patrol.py`)**: Runs every 15 min (0 LLM tokens), handles safe cleanup, stale-state healing, and generates `docs/RUNTIME_STATUS_DIGEST.md`.
> - **Layer 2 (Local `codex`, managing BOTH `108.205` & `jiangty9-156-15`)**: Handles routine Build-Doctor fixes, thin-layer image salvage, daemon reloads, and GLM-5.3 `0.0` forensic audits. Appends every run below.
> - **Layer 3 (Chief Architect — Antigravity / on-demand)**: Reviews this log periodically to steer difficulty calibration (`60–70%` pass rate / `30–40%` genuine `0/0/0` & `0/0/1`), `RUBRIC`, `gha_engine/` architecture, and escalations.

---

## Baseline Handoff Snapshot — 2026-12-07 15:25 CST (from Chief Architect)
- **Published `harbor_tasks/`**: **24** (latest: #23 `MontFerret/ferret@55e1a47a`, #24 `seaql/sea-orm@c0b55455`).
- **In-Flight GLM-5.3 Evals (`hardci-eval-dind`)**:
  - Task #23 `MontFerret/ferret@55e1a47a`: all 3 settings (`nolog` entering verifier, `wfonly` & `offline_log` at ~45m) -> **FIRST PRIORITY for Codex to forensically audit once complete!**
  - Task #24 `seaql/sea-orm@c0b55455`: all 3 settings running (~10m in).
  - **Pending safe reload**: Once `eval-dind` has `0` running containers between tasks, reload `hardci300-eval-nolog` and `hardci300-eval-wfonly` via `tmux respawn-pane -k` so `40 min (2400s) / 140 steps` is live in memory (`eval_offline_log_gha.py` already runs fresh subprocesses with `40m/140 steps`).
- **Background Workers Model**: Both local and remote `semantic` / `difficulty` switched to **`HARDCI_REVIEW_MODEL=gemini-4-carbon-low`** (`cwci/auditor.py` also supports `HARDCI_MODEL_CLI=codex`).
- **Ready Starter Build-Doctor Fixes for Codex**:
  1. `openrocket/openrocket@1e852975` (`oracle_unexpected_reward`): `Plugin [id: 'com.gradleup.shadow', version: '9.2.2'] was not found` -> add `right_sha` Gradle dependency/plugin warm in `cwci/gha_packager.py` + regression unit test.
  2. `mautic/mautic@5100441c` (`nop_offline_env_error`): `composer` tried to reach `repo.packagist.org` offline -> verify composer cache warm/offline flags in `cwci/gha_packager.py`.
  3. Reload remote `image-build-boost` (`window 9`) and `image-build-v2` (`window 0`) onto updated `HARDCI_SHARD_TOTAL=1` scripts once their current active builds finish (`active == []`).
- **Escalations for Chief Architect**: None yet.

## 2026-12-07 15:46 CST 双机接管

- 两端已发布 24 题。23 ferret 的历史三路 reward 为 1/1/1，后两路附异常。24 sea-orm nolog=1（34m25s），wfonly=0（21m07s），offline_log 等待回执。
- AUDIT runs_wfonly/seaql-sea-orm-c0b55455-96cfd0b6__PmF3qVp — GENUINE_MODEL_FAIL。result 无异常，verifier 未超时。仅 sea-orm-sync/Cargo.toml 发生变化。Init 和 Rustfmt & Taplo 通过，SQLite (tokio) 在 tests/time_crate_tests.rs:73 值比较失败。agent/codex.txt 和 ci_evaluation.log 均未检出认证或网络故障。
- openrocket 修复侧本已有 Gradle 预热，在线日志实录插件仓 TLS 握手中断且脚本吞错。mautic 访问 Packagist summary；frame 缺 Rust 1.95.0；synara 缺 Bun 锁定依赖（含 @effect/vitest）。后续重验需分别记录 nop/oracle。

- 2026-12-07 15:48:40 UTC+08:00 | published L/R 24/24 | builds 9/3 | unbuilt 8/11 | local free 49.0 GiB | eval containers 3 | alerts local_admission_failures(9), unscored_trial:runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx, unscored_trial:runs_wfonly/kividbio-kividb-57787119-9773d21__4ZhnqGL, remote_admission_failures(3)

### 2026-12-09 13:29 CST · 构建稳定性闸门

- 实现及规格提交 `6091ac3`，离线依赖检查修正提交 `01d0c19`。两机在 `01d0c19` 执行完整 unittest，各 290 项通过，0 失败、0 错误。远端用 SSH bundle 快进同步。
- Gate A 的隔离 Docker 实测发现普通 `go list ./...` 会漏过缺失的导入依赖。改用 `go list -deps ./...` 后，在无网络的 Go 容器中观测到一次 `[cwci-warm-smoke] repairing: go`，复检输出 `[cwci-warm-smoke] FAILED: go offline check after repair`，标记内容为 `go`，进程返回 1。npm 新增了带远端 tarball 的锁文件和空内容缓存用例。
- Gate B 生产回执：13:18:57 本地 Basekick-Labs/arc 的 `ci.yml/test` 命中 `docker-compose`，13:25:30 远端 lance-format/lance 的 `java.yml/build-and-test-java` 命中 `docker compose`。两者均在构建前写入 `filtered_out`。
- 首轮上线发现双机构建桥访问 npm/GitHub 间歇超时。本地 Clash 已热切至系统 7897 上游，远端采集选择器切至既有 `CWCI build relay`。备用上游实测既有 HTTP 200 也出现过 5 秒超时。
- 截至 13:28，逐份核对 `accepted`、`nop.json`、`oracle.json`，本地 10 份、远端 19 份符合 nop=0、oracle=1，按仓库和前后提交去重为 26 对，发布目录为 25 题。12:05 的 dagucloud/dagu 已发布，12:39 的 MHSanaei/3x-ui 有验收回执，尚未在发布目录出现。两机各另有 2 份旧回执缺少可直接复核的对照文件。

- Gate A 生产回执：13:37:46，本地 converge-ai-labs/agent-foundation（`4eb55829..4cad5b55`）的 pnpm、uv、cargo 各补暖一次。复检仍然失败，BuildKit 日志打印各生态的 FAILED，回执为 `build_failed`，首因 `warm_offline_smoke_failed: pnpm`。13:39:40 远端 kividbio/kividb 也写入 `warm_offline_smoke_failed: cargo`。
- 仅向旧派发器主进程发送 SIGINT，线程池等待所有在途构建子进程结束后释放锁。最终版本的本地派发器 13:38:43 启动（PID 2243660，24 路），远端 13:40:05 启动（PID 670092，12 路）。两个新进程均已刷新 `image-build-status.json`。eval 和 GLM-5.3 继续独立运行。
- Gate C 隔离联调使用独立的回环代理和真实 curl。13:29:36 连续第二次失败后打印 `[cwci-proxy] dispatch paused`；13:30:06 代理返回 HTTP 200，打印 `[cwci-proxy] dispatch resumed`。生产代理未参与这次故障注入。
- Gate C 首次生产熔断已核实。13:41:26 本地状态为 `proxy_paused=true`，仍有 16 个在途构建；13:41:35 远端也已暂停新派发。双机日志均记录 npm 和 GitHub 超时（curl 28）。熔断期间调度器继续维护在途任务，每 30 秒重新探测代理。
