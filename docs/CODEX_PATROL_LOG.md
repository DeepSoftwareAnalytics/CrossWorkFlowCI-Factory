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

## 2026-12-09 双机巡检：第 26 题、稳定性闸门与候选供给

### MHSanaei/3x-ui 的发布、镜像与评测

- 本地 12:39 的验收已得到 nop=0、oracle=1。第 10 个 publish 窗口每 30 秒扫描一次，发布代码复查源码改动时漏传了 hard_funnel_v2，回退到常规的 4 文件、150 行门槛，且静默跳过。该题为 4 个非测试源码文件、90 行有效改动，通过当前漏斗的 3 文件、60 行门槛。第 11 个 img-sync 窗口扫描已发布目录，所以上游跳过时也没有同步对象。
- f73f73c 让发布和入库读取同一个漏斗配置，并记录拒绝原因。原发布器正常生成第 26 题、目录和索引，提交 cf0a44f 已推送并同步。镜像从保留的归档恢复到远端 eval-dind，镜像 ID 为 sha256:0a8bb196add5619ef4ee5800e88f7e42228050f1cf94eceef0ff6638a3347f7b。
- 远端评测预检随后在 go list 的 go:embed 步骤失败。核对故障提交后发现，历史 go-test 与 race 两个 job 都会先创建 internal/web/dist/.gitkeep。远端独立部署的 auto_eval_new_gha.py 已在该题、该故障 SHA 及对应历史步骤匹配时，在一次性预检容器内重放相同步骤。原镜像在 --network=none 下复检通过，基线为 1 个提交、工作树干净。14:14:05 远端 watcher 记录 START NOLOG GLM-5.3 EVAL，运行目录为 runs_nolog/mhsanaei-3x-ui-da5d923c-d24945e6-acde7d19f6-gha/2026-12-09__14-14-08。该预检调整位于远端评测部署目录，发布仓库中保存的是任务本身。

### Gate A/B/C 上线后首个固定观测窗（13:44:00–14:12:26，CST）

| 观测项 | 本地 | 远端 |
| --- | ---: | ---: |
| 新建构建日志数（不同候选对） | 12（12） | 17（16） |
| 窗内更新的构建状态：building / image_ready / build_failed / filtered_out | 1 / 2 / 7 / 9 | 5 / 7 / 2 / 15 |
| 可归因 Gate A / Gate B 的拦截 | 7 / 0 | 0 / 3 |
| 验收回执：nop_offline_env_error / oracle_unexpected_reward / nop_zero_jobs_executed / accepted | 9 / 3 / 2 / 0 | 9 / 3 / 0 / 0 |

- 启动量按留存构建日志的文件创建时间统计。构建状态按窗内更新的候选回执统计，包含窗前启动的构建。验收则逐份统计 admission.json，可包含旧镜像与薄层重试。3x-ui 在本窗内发布，验收归属 12:39。
- Gate A 签名分别为 cargo 4、pnpm 2、Go 1。Gate B 在建图前拦截 switch、nanobot 的 Playwright 下载以及 FastGPT 的 GitHub PR API。远端另有两份仅记录 docker exec 失败的回执，暂不能归因 Gate A。
- 26 份验收中 18 份（69.2%）仍为离线环境错误。按镜像指纹回溯有明确的上线后漏检：open-connector 的 14:00 完整构建通过自检，但缺 @electric-sql/pglite@0.5.9 的锁定 tarball；mempalace 的 13:57 构建缺 Python 隔离构建所需 hatchling；datamodel-code-generator 的 13:53 构建缺工作流要求的 Python 3.13。另有 GT 的 pnpm store 缺 ansi-regex（对应 13:39 镜像）、workerd 安装脚本二次下载、Rust 在线解析 stable 等独立路径。
- npm 的缓存目录非空和离线 dry-run 都不能证明所需 tarball 齐全。b62ce59、0421eb1 让 Gate A 依据锁文件 SRI 检查平台适用的缓存对象，缺失时触发已有的一次补暖，兼容 v1 及新版锁文件和字符串/列表形式的平台约束。双机各自运行全量 unittest，均为 290/290 通过。pnpm 的逐包覆盖、Python 构建依赖及工作流矩阵版本仍有缺口；本窗数据早于本次 npm 修复。

### 构建槽位与候选供给

- 原始 build_ready 为本地 229、远端 273。其中尚无构建回执的为 101、150；对应 sources_ready 分别为 24、72，source_error 为 77、78。进一步按当前调度分片、已验收和大小等条件筛选，14:17 本地实际可首建的已备源码为 0，另有 70 份源码失败；远端有 49 份可首建、86 份源码失败。两端 pending_causal_review 均为 0，固定窗内没有更新的候选审查包；源码准备回执本地为成功 0、失败 77，远端成功 16、失败 51。可派发范围内无等待首次规划的 model-build，远端另有 5 份已有当前指纹修复方案。
- 在同一公开 GitHub 仓库测试，原代理握手失败，两机直连均返回相同 HEAD。源码拉取失败后默认冷却 900 秒。已为两台 review-packets 启动脚本设置仅适用于 github.com 的 Git 路由，并在失败候选已有的裸仓库中应用；每台仅提前重试 12 个已通过原硬漏斗的不同仓库。两端既有 Clash 配置已热加载已测通的公共依赖域名规则，Gate C 仍经实际构建代理探测。修复后远端 npm/GitHub 分别为 0.64/0.79 秒，本地为 1.42/1.13 秒，均 HTTP 200。远端 proxy.golang.org 在此轮两种路径测试中均超时。
- 两台 review-packets 均已完成平滑重载。14:31 优先重试的 12 份中，本地 3 份、远端 11 份已取得 sources_ready；本地 webstudio、agent-orchestrator、agent-teams-ai 已进入实际构建。远端一度达到 12/12，14:31 快照为本地 6/24、远端 8/12，两端当时的有效派发上限均为 4，Gate C 均未暂停，本地 iowait 为 64.3%。已有任务继续运行，槽位随资源水位与候选准备进度变化。
- 进一步复现本地 GitHub 直连偶发 DNS 解析失败，备用代理虽可查询 HEAD，下载同仓库历史提交对的测试仍在 80 秒超时。另在当前 source_error 候选的本地 Git 镜像发现 39 个 shallow.lock；取得对应镜像的排他锁、检查进程/打开文件和时间戳后，将 34 个闲置超过两小时的旧锁改名留存。远端同范围未检出旧锁。对两端具有相同提交对的候选，已从远端已有源码回填 SparkyFitness 的两个 SHA，后续仍由本地原有流水线生成验收材料。14:31 时 3x-ui 远端 nolog 仍在运行，尚无最终评分。
