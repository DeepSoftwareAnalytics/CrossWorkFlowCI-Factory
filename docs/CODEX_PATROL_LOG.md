# Codex Layer-2 Patrol & Chief-Architect Handoff Log

> **Architecture**:
> - **Layer 1 (`scripts/zero_token_patrol.py`)**: Runs every 15 min (0 LLM tokens), handles safe cleanup, stale-state healing, and generates `docs/RUNTIME_STATUS_DIGEST.md`.
> - **Layer 2 (Local `codex`, managing BOTH `108.205` & `jiangty9-156-15`)**: Handles routine Build-Doctor fixes, thin-layer image salvage, daemon reloads, and GLM-5.3 `0.0` forensic audits. Appends every run below.
> - **Layer 3 (Codex architecture review / on-demand)**: Reviews this log periodically to steer difficulty calibration (`60–70%` pass rate / `30–40%` genuine `0/0/0` & `0/0/1`), `RUBRIC`, `gha_engine/` architecture, and escalations.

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
- **Codex architecture review**: None yet.

## 2026-12-07 15:46 CST 双机接管

- 两端已发布 24 题。23 ferret 的历史三路 reward 为 1/1/1，后两路附异常。24 sea-orm nolog=1（34m25s），wfonly=0（21m07s），offline_log 等待回执。
- AUDIT runs_wfonly/seaql-sea-orm-c0b55455-96cfd0b6__PmF3qVp — GENUINE_MODEL_FAIL。result 无异常，verifier 未超时。仅 sea-orm-sync/Cargo.toml 发生变化。Init 和 Rustfmt & Taplo 通过，SQLite (tokio) 在 tests/time_crate_tests.rs:73 值比较失败。agent/codex.txt 和 ci_evaluation.log 均未检出认证或网络故障。
- openrocket 修复侧本已有 Gradle 预热，在线日志实录插件仓 TLS 握手中断且脚本吞错。mautic 访问 Packagist summary；frame 缺 Rust 1.95.0；synara 缺 Bun 锁定依赖（含 @effect/vitest）。后续重验需分别记录 nop/oracle。

- 2026-12-07 15:48:40 UTC+08:00 | published L/R 24/24 | builds 9/3 | unbuilt 8/11 | local free 49.0 GiB | eval containers 3 | alerts local_admission_failures(9), unscored_trial:runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx, unscored_trial:runs_wfonly/kividbio-kividb-57787119-9773d21__4ZhnqGL, remote_admission_failures(3)

- 15:51 CST 难度对照。按双机主/boost 构建状态的 active 键去重，以 developer.patch 重算有效非测源码，本地 7/7、远端 1/4 过新门禁。远端 gh-aw 6 文件/113 行、nanobot 4/132、optiland 2/145 未达普通仓 4 文件/150 行。历史 graphile/crystal 7/1174（0/0/0），opentofu@088ccd28 7/197、CubeSandbox 6/82、gno 5/46（均 0/1/0）。本批只能确认结构特征，三路分数有待实测。修正后的正则及整套 263 项测试通过，双机运行策略 hard_source_gate=true、max_accepted_per_repo=2，本地已推送 e68a747，远端已用相同 Git 对象快进核验。

- #23 ferret 1/1/1 轨迹复核。历史修复 28 文件、+394/-229，模型三路均在 loop_collect_agg.go 移除少于 3 个聚合选择器时退出的条件。offline_log 仅改此生产文件便通过 Race Tests。核心编辑距 agent 开始约 4m37s / 19m53s / 33m35s（offline_log / wfonly / nolog）。后两路 50 分钟 agent 超时指 wfonly 和 offline_log，verifier 各给 1；不能用 trial 总耗时推算 40 分钟三零。用新门禁重放原参考补丁，未通过。#24 sea-orm 最终 1/0/1。

- 2026-12-07 15:57:01 UTC+08:00 | published L/R 24/24 | builds 6/3 | unbuilt 8/9 | local free 52.0 GiB | eval containers 0 | alerts local_admission_failures(9), unscored_trial:runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx, unscored_trial:runs_wfonly/kividbio-kividb-57787119-9773d21__4ZhnqGL, remote_admission_failures(2)

- kividb@57787119 缺分取证。nolog 和 wfonly 在旧 3000s agent 上限结束后，verifier 均实际启动。两份 verifier/test-stdout.txt 均报 extract_baseline_from_image 找不到 hardci-gha:ddb8bf0da0dcb4bfbc56，git_rc=125；未生成 reward。trial.log 记录 RewardFileNotFoundError，job.log 记录既有 AgentTimeoutError 排除自动重试。保留两项缺分，offline_log 已得 1；现有日志无法确定该镜像缺失的具体原因。

- 16:08 CST kividb 历史补评分。双机 Docker 未找到锁定镜像 0262952e679b；恢复同故障提交的本地重建镜像，双机原始 fault.tar 的 SHA-256 均为 a12f14fd94d02708fa3801594c1805e53ef45684ec900a66a3d2a826405d157d。按原构建日志添加相同版本及 SHA 核验过的 lsof、netcat-openbsd 和 libtirpc 包，远端 eval-dind 重放镜像为 sha256:bfcadc8aeff002496761fba44e8b5577e423d98c5ab237a875d67493565d9228。原 nolog/wfonly 补丁 0/3915 B。首次验证进程使用无网卡模式，导致子 Job 不能访问本地 checkout 服务；该批作废，改用每个 verifier 独享的 Docker internal 网络，原 test.sh 离线自检继续执行。

- 2026-12-07 16:12:02 UTC+08:00 | published L/R 24/24 | builds 3/2 | unbuilt 9/9 | local free 51.0 GiB | eval containers 1 | alerts local_admission_failures(6), unscored_trial:runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx, unscored_trial:runs_wfonly/kividbio-kividb-57787119-9773d21__4ZhnqGL, remote_admission_failures(2)

- 16:19 CST 核验 v7.58 已双机部署，并修复剩余计时盲区。0868042 将 record_once 中共享脚本以外的 npm、Rust 工具链、Python wheel、Gradle 和故障侧附加锁文件循环纳入对应的 900/300 秒预热预算，删除重复且未锁解释器的 uv sync 回退链。264/264 单测通过，另以 0.25s 预算验证嵌套计时器返回 124 且子进程不会继续写文件。已推送 origin/main，用已验证的 Git bundle 在远端快进。快照本地 6 个、远端 4 个 cwci-rec；近 30 分钟两机当前状态回执均有 2 个 image_ready。本地 infinity@0169/84ae 排队；远端 infinity@51fb、rio@36e0、gh-aw@8cff 为 building，启动早于本次补丁，成败以实际准入为准。

- 2026-12-07 16:27:01 UTC+08:00 | published L/R 24/24 | builds 5/3 | unbuilt 12/10 | local free 50.0 GiB | eval containers 4 | alerts local_admission_failures(6), unscored_trial:runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx, unscored_trial:runs_wfonly/kividbio-kividb-57787119-9773d21__4ZhnqGL, remote_admission_failures(2)

- 16:31 CST 采集吞吐复核。16:24 双机 build_ready 31/49，其中 24 个相同提交对。按本机无构建回执抽检 8/7 条，已有准入记录 5/6 条，源码异常各 1 条，剩余可等待首建的源码就绪项为 2/0。近 4 小时按 admission.json 最后修改时间统计，离线环境错误回执本地 24、远端 16（含重试），远端准入 2 个。openrocket 最近一次 oracle 缺 Gradle 离线缓存 js-23.0.3.jar 与 icu4j-78.1.jar，zeppelin 缺 MavenWrapperMain。两机均出现 infinity@51fb 同时构建。
- 已恢复两条 Git 源码链。本地 go-gitea/gitea@51184067 两个 shallow.lock 留存超过 1 小时，在镜像外锁内核实无活跃 Git 进程及文件持有者后改名留证，原 stage 返回 sources_ready，调度器领取为 preparing_image。远端 agent-of-empires@ab1ea3b9 直连获取返回 TLS 错误，在本地从原仓拉取 wrong/right 两个提交，经 SSH 将完整浅仓补入远端缓存，原 stage 返回 sources_ready，已进入 building。巡检提交 1e86219 已双机同步，单测 264/264，新增未发布、未准入且源码就绪的候建计数，并按 trial 读取有 verifier 回执的补评分。
- kividb 独立补评对照。重建 runner 023e7685895d，隔离重放参考补丁 oracle=1，空补丁 nolog=0，原始 Keys stay bytes 失败，其余实际执行的 Linux 作业通过。AUDIT runs_nolog/kividbio-kividb-57787119-9773d21__yEHTNKx。wfonly 截至 16:31 尚在执行。双镜像已在远端 image-archive/kividb-57787119-regrade-023e7685.tar.gz 归档（2.1 GiB，附 SHA-256）。

- 16:37 CST kividb 补评收尾。独立 offline verifier 对原始 wfonly 补丁 68b0c23b7075 给 1，现三设定 nolog/wfonly/offline_log 为 0/1/1；参考补丁为 1。两份历史模型补丁重新执行，未重跑模型。已备份原始 summary，将两个补分连同原/重建镜像 ID、补丁 SHA 和 verifier 回执路径原子写回 runs_nolog、runs_wfonly 并更新 A/B 汇总。证据在远端 eval-auto-glm53/reverify_v2/kividb-57787119-20261207/warmed-results/。24 题三路均已有数值。eval-dind 清空后通过原 tmux 启动命令重载 nolog/wfonly，原 watcher 日志已备份；新 PID 3247568/3247618，agent 与 verifier 各 2400 秒、agent 140 步。16:37:54 快照本地/远端有 4/5 个实际记录容器，5 个复位候选中 4 个回执为 building（本地 @84ae、远端 @51fb/gh-aw/rio），本地 @0169 尚待调度。

- 2026-12-07 16:38:09 UTC+08:00 | published L/R 24/24 | builds 4/5 | unbuilt 10/8 | new unbuilt with source 5/2 | local free 49.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(2)

- 16:40 CST 双机 Docker 实查，本地 4 个记录容器运行，远端 3 个运行、1 个暂停写镜像。已用宿主 docker commit 进程核对，暂停容器对应 infinity@51fb。远端 optiland@0f75 已有 image_ready；本轮 5 个重打候选中本地 infinity@0169 仍候建，其余 4 个尚无 image_ready 回执。独立 eval-dind 空闲。

- 16:41 CST 慢构建复核。本地 infinity@84ae 的 Python 3.12.3 与子项目 >=3.13,<3.16 冲突，随后矩阵继续预热 3.11/3.13；fastmcp@1d87 的 pip 在 PyPI 读超时后重试；openrocket@1e85 的 Gradle 正在配置 core/swing，Java 子进程有实际 CPU 消耗。远端 gh-aw@8cff 记录 npm ECONNRESET，agent-of-empires 的 Cargo 出现 30 秒无传输重试。远端 infinity@51fb、rio@36e0 随后取得 image_ready，按回执 started/finished 分别用时 1602/1631 秒。同一 infinity@51fb 在本地仍有独立构建。

- 16:43 CST 依赖下载路径实测。在双机在线构建容器内，对同一目标交替使用现有代理设置和显式直连，各两轮小范围 GET。本地 PyPI pytest 索引、GitHub CPython 发行包；远端微软源锁定的 ts-api-utils 包、npmjs 同包、crates.io 索引。现有代理的 10 次请求均收到 CONNECT 200，但随后 TLS 报错或在 4 秒握手预算内超时；直连 10/10 成功，0.24–2.11 秒返回数据。构建日志另有 pip 15 秒读超时、uv 两次重试 55.5 秒后 TLS EOF、Cargo 30 秒无进展。证据定位到代理路径；尚未定位具体出口节点。

- 2026-12-07 16:42:01 UTC+08:00 | published L/R 24/24 | builds 4/2 | unbuilt 10/8 | new unbuilt with source 5/2 | local free 52.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(4)

- 16:44 CST 代理路径核实。以在线构建容器的 HTTP(S)_PROXY、Python 网桥转发器及已建立的 TCP 连接交叉核对：108.205 的容器经 10.123.0.1:18896 转给本机 Clash 127.0.0.2:7896；156.15 的容器经 192.168.227.1:18896 转给远端本机 127.0.0.1:17890。两端最终外部出口节点尚未确认。

- 16:46 CST 双机在运行的采集容器绕过显式代理完整 GET，无 Range、无自动重试。7/7 返回 HTTP 200。108.205：PyPI pytest 索引 0.59s、pytest 9.1.1 wheel 0.78s、GitHub CPython 3.13.18 发行包 35,634,173 B / 7.85s。156.15：微软源 ts-api-utils 2.5.0 1.11s、npm 官方同包 0.47s、Cargo 索引配置 1.89s、tokio 1.53.3 crate 3.22s。包文件均通过压缩格式检查，并匹配项目锁文件或上游发布摘要。临时数据已释放，仅测试请求直连。

- 16:50 CST 已直连下载并持久保存前述依赖。本地 /mnt/sdc/home/huangy956/cwci-dependency-cache 保存 CPython 3.13.18、pytest 9.1.1 wheel 和索引；远端 /mnt/sda/home/jiangty9/CrossWorkflowCIBench/dependency-cache 保存微软和 npm 官方两份 ts-api-utils 2.5.0、tokio 1.53.3、Cargo 索引配置。两份 npm 包逐字节摘要相同，双机 SHA256SUMS 回读 7/7 通过。

- 16:55 CST 构建瓶颈核查。16:54 双机 build_ready 为 33/49，分别含 16/37 条 filtered_out；排除已有准入或发布记录后，无构建回执且源码就绪的候选仅本地 2、远端 0。实际记录容器本地 2（1 个 paused）、远端 1。近四小时按准入回执文件修改时间统计，两机共 45 条 nop_offline_env_error（25/20，含重复尝试）。远端 infinity@51fb 已出图，但 nop 离线缺 pilota Git checkout；rio@36e0 的 oracle 离线缺 approx。OpenRocket 的最近 oracle 缺 js-23.0.3.jar、icu4j-78.1.jar。本地 infinity@51fb 在 2107s Record-Once 预算处超时。远端 gh-aw 容器已运行 37 分钟，日志记录微软 npm 源 ECONNRESET。先前直连缓存尚未自动接入构建。

- 2026-12-07 16:57:01 UTC+08:00 | published L/R 24/24 | builds 2/1 | unbuilt 10/8 | new unbuilt with source 5/2 | local free 49.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(5)

- 2026-12-07 17:12:01 UTC+08:00 | published L/R 24/24 | builds 4/0 | unbuilt 7/8 | new unbuilt with source 2/2 | local free 53.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(5)

- 17:16 CST 两条源码恢复，Gitea 51184067 与 agent-of-empires ab1ea3b9 均由构建器领取；后者的离线检查遇到 AppArmor 内核权限限制。16:54 批次固定为本地 105、远端 99 条，按提交对去重为 192。17:16 已落盘的 Codex 回执为本地 47、远端 40，其中 7 条引用未获校验。另有 1 条静态证据不全。远端两仓故障端、修复端共四次 Cargo 锁文件依赖断网读取通过。双机运行提交 ab26118。

- 17:26 CST 双机显式批次优先级已生效（两机审题线程各 12）；原始 192 个不同提交对已有 168 个 Codex 复核记录。修正跨主机归档绝对路径，并让可选源码请求的临时故障保留现有证据。双机同步到 ba0bc07，267 项单测通过。Infisical 已找回原始失败、成功 job 元数据并逐项核对 run、SHA、job 名与结果。OpenRocket 在原始成功提交的 Gradle 9.2 runtimeClasspath 上复现 ICU 缺包；原生缓存的目录键去掉 SHA-1 的前导 0，并且需要配套 metadata-2.107。新薄层在 docker --network none 下解析两个指定 JAR 成功，构建器产出 hardci-gha:c22d59f00ff2b0eddb39。Gitea 源码已就绪，但镜像因下载 cytoscape-fcose 超时，已启动双端 pnpm 锁文件预取验证。

- 2026-12-07 17:27:01 UTC+08:00 | published L/R 24/24 | builds 4/2 | unbuilt 9/6 | new unbuilt with source 1/0 | local free 55.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(4)

- 17:33 CST 完成 16:54 固定批次复核。本地 105、远端 99，按仓库及两端完整 SHA 合并为 192 对，12 对跨机重复的分类一致。143 对超出范围、13 对简单、26 对证据不足、10 对引用校验未通过，新增可构建难题 0。187 条有常规 Codex 审题回执；另 17 条由 Codex 逐项审阅归档 CI 证据，独立记录，未授予构建或准入资格。逐条原因、主机、回执路径及 SHA-256 在双机 harbor-intake/diagnostics/codex-only-both-1654-20261207.json。双机采集 Docker 已预取 Harbor 固定摘要的 Alpine 网络隔离探针，Harbor 原生内核探测在两机都返回 True。OpenRocket 已重新提交 nop/oracle。

- 2026-12-07 17:42:01 UTC+08:00 | published L/R 24/24 | builds 6/0 | unbuilt 6/7 | new unbuilt with source 1/1 | local free 61.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(3)

- 2026-12-07 17:57:01 UTC+08:00 | published L/R 24/24 | builds 3/0 | unbuilt 6/6 | new unbuilt with source 1/0 | local free 59.0 GiB | eval containers 0 | alerts local_admission_failures(6), remote_admission_failures(3)

- 2026-12-07 18:12:01 UTC+08:00 | published L/R 24/24 | builds 6/0 | unbuilt 52/43 | new unbuilt with source 8/0 | local free 63.0 GiB | eval containers 0 | alerts local_admission_failures(11), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(3)

- 2026-12-07 18:27:01 UTC+08:00 | published L/R 24/24 | builds 5/2 | unbuilt 37/43 | new unbuilt with source 14/0 | local free 61.0 GiB | eval containers 0 | alerts local_admission_failures(11), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(3)

- 2026-12-07 18:42:01 UTC+08:00 | published L/R 24/24 | builds 9/2 | unbuilt 28/19 | new unbuilt with source 9/2 | local free 54.0 GiB | eval containers 0 | alerts local_admission_failures(15), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(4)

- 2026-12-07 18:57:01 UTC+08:00 | published L/R 24/24 | builds 6/0 | unbuilt 18/18 | new unbuilt with source 2/1 | local free 55.0 GiB | eval containers 0 | alerts local_admission_failures(11), local_daemon_down:cwci semantic, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_admission_failures(5)

- 2026-12-07 19:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 18/21 | new unbuilt with source 2/4 | local free 54.0 GiB | eval containers 0 | alerts local_admission_failures(7), local_daemon_down:cwci semantic, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_admission_failures(5), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-07 19:27:01 UTC+08:00 | published L/R 24/24 | builds 0/1 | unbuilt 19/18 | new unbuilt with source 5/1 | local free 53.0 GiB | eval containers 0 | alerts local_admission_failures(6), local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_admission_failures(5), local_low_build_concurrency(active=0,source_ready=5)

- 2026-12-07 19:42:01 UTC+08:00 | published L/R 24/24 | builds 0/1 | unbuilt 16/19 | new unbuilt with source 2/2 | local free 45.0 GiB | eval containers 0 | alerts local_admission_failures(6), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(5)

- 2026-12-07 19:57:01 UTC+08:00 | published L/R 24/24 | builds 0/4 | unbuilt 24/17 | new unbuilt with source 10/0 | local free 40.0 GiB | eval containers 0 | alerts local_admission_failures(10), local_daemon_down:cwci semantic, local_sdc_low:40.0G, remote_daemon_down:cwci semantic, remote_admission_failures(5), local_low_build_concurrency(active=0,source_ready=10)

- 2026-12-07 20:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/19 | new unbuilt with source 7/2 | local free 29.0 GiB | eval containers 0 | alerts local_admission_failures(10), local_daemon_down:cwci semantic, local_sdc_low:29.0G, remote_daemon_down:cwci semantic, remote_admission_failures(5), local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-07 20:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/18 | new unbuilt with source 10/1 | local free 21.0 GiB | eval containers 0 | alerts local_admission_failures(12), local_daemon_down:cwci semantic, local_sdc_low:21.0G, remote_daemon_down:cwci semantic, remote_admission_failures(5), local_low_build_concurrency(active=0,source_ready=10)

- 2026-12-07 20:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/22 | new unbuilt with source 11/5 | local free 21.0 GiB | eval containers 0 | alerts local_admission_failures(8), local_daemon_down:cwci semantic, local_sdc_low:21.0G, remote_daemon_down:cwci semantic, remote_admission_failures(7), local_low_build_concurrency(active=0,source_ready=11), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-07 20:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/19 | new unbuilt with source 7/2 | local free 13.0 GiB | eval containers 0 | alerts local_admission_failures(7), local_daemon_down:cwci semantic, local_sdc_low:13.0G, remote_daemon_down:cwci semantic, remote_admission_failures(7), local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-07 21:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/17 | new unbuilt with source 7/0 | local free 4.0 GiB | eval containers 0 | alerts local_admission_failures(5), local_daemon_down:cwci semantic, local_sdc_low:4.0G, remote_daemon_down:cwci semantic, remote_admission_failures(7), local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-07 21:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/23 | new unbuilt with source 10/4 | local free 2.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, local_sdc_low:2.0G, remote_daemon_down:cwci semantic, remote_admission_failures(6), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-07 21:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/19 | new unbuilt with source 8/0 | local free 25.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, local_sdc_low:25.0G, remote_daemon_down:cwci semantic, remote_admission_failures(6), local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-07 21:57:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/20 | new unbuilt with source 7/2 | local free 754.0 GiB | eval containers 0 | alerts local_admission_failures(7), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, remote_admission_failures(6), local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-07 22:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 28/19 | new unbuilt with source 14/0 | local free 767.0 GiB | eval containers 0 | alerts local_admission_failures(7), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, remote_admission_failures(3), local_low_build_concurrency(active=0,source_ready=14)

- 2026-12-07 22:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/18 | new unbuilt with source 8/0 | local free 763.0 GiB | eval containers 0 | alerts local_admission_failures(8), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, remote_admission_failures(2), local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-07 22:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/19 | new unbuilt with source 9/0 | local free 773.0 GiB | eval containers 0 | alerts local_admission_failures(9), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-07 22:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/16 | new unbuilt with source 8/0 | local free 773.0 GiB | eval containers 0 | alerts local_admission_failures(6), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-07 23:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/15 | new unbuilt with source 8/0 | local free 774.0 GiB | eval containers 0 | alerts local_admission_failures(5), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-07 23:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/12 | new unbuilt with source 8/0 | local free 773.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-07 23:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/11 | new unbuilt with source 7/0 | local free 775.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-07 23:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/10 | new unbuilt with source 7/0 | local free 776.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 00:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/9 | new unbuilt with source 7/0 | local free 774.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 00:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/9 | new unbuilt with source 7/0 | local free 773.0 GiB | eval containers 0 | alerts local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 00:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/9 | new unbuilt with source 9/0 | local free 774.0 GiB | eval containers 0 | alerts local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 00:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/10 | new unbuilt with source 8/1 | local free 769.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-08 01:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/8 | new unbuilt with source 8/0 | local free 767.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-08 01:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/8 | new unbuilt with source 7/0 | local free 766.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 01:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/10 | new unbuilt with source 7/1 | local free 759.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 01:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/11 | new unbuilt with source 7/2 | local free 751.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 02:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/12 | new unbuilt with source 7/4 | local free 748.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=7), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 02:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/5 | new unbuilt with source 11/0 | local free 746.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=11)

- 2026-12-08 02:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 26/5 | new unbuilt with source 12/0 | local free 742.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=12)

- 2026-12-08 02:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 28/6 | new unbuilt with source 14/1 | local free 739.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=14)

- 2026-12-08 03:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 29/7 | new unbuilt with source 15/2 | local free 733.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=15)

- 2026-12-08 03:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 30/7 | new unbuilt with source 16/2 | local free 732.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=16)

- 2026-12-08 03:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/7 | new unbuilt with source 17/2 | local free 732.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 03:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/7 | new unbuilt with source 17/2 | local free 732.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 04:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/7 | new unbuilt with source 17/2 | local free 732.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 04:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/7 | new unbuilt with source 17/2 | local free 732.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 04:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/5 | new unbuilt with source 17/0 | local free 731.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 04:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 31/5 | new unbuilt with source 17/0 | local free 731.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=17)

- 2026-12-08 05:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 32/6 | new unbuilt with source 18/1 | local free 728.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=18)

- 2026-12-08 05:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/5 | new unbuilt with source 20/0 | local free 728.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 05:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 727.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 05:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 727.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 06:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 728.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 06:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/8 | new unbuilt with source 20/3 | local free 728.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20), remote_low_build_concurrency(active=0,source_ready=3)

- 2026-12-08 06:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/5 | new unbuilt with source 20/0 | local free 727.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 06:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/5 | new unbuilt with source 20/0 | local free 727.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 07:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 727.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 07:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 726.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 07:42:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/5 | new unbuilt with source 20/0 | local free 726.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 07:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/7 | new unbuilt with source 20/2 | local free 726.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 08:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 726.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 08:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/6 | new unbuilt with source 20/1 | local free 725.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 08:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/7 | new unbuilt with source 20/2 | local free 725.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 08:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/5 | new unbuilt with source 20/0 | local free 724.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, remote_daemon_down:cwci semantic, remote_daemon_down:cwci eval, local_low_build_concurrency(active=0,source_ready=20)

- 2026-12-08 09:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/7 | new unbuilt with source 7/1 | local free 716.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 09:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 21/24 | new unbuilt with source 7/18 | local free 700.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=7), remote_low_build_concurrency(active=0,source_ready=18)

- 2026-12-08 09:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/8 | new unbuilt with source 10/3 | local free 699.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=3)

- 2026-12-08 09:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/13 | new unbuilt with source 8/7 | local free 695.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 10:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/11 | new unbuilt with source 9/6 | local free 694.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=0,source_ready=6)

- 2026-12-08 10:27:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/13 | new unbuilt with source 9/8 | local free 694.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=0,source_ready=8)

- 2026-12-08 10:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/12 | new unbuilt with source 8/7 | local free 694.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 10:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/12 | new unbuilt with source 8/7 | local free 689.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 11:12:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/12 | new unbuilt with source 8/7 | local free 681.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 11:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/10 | new unbuilt with source 9/5 | local free 681.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 11:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 22/9 | new unbuilt with source 8/4 | local free 661.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 11:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/5 | new unbuilt with source 10/0 | local free 664.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=10)

- 2026-12-08 12:12:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 8/0 | local free 667.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=8)

- 2026-12-08 12:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/18 | new unbuilt with source 10/13 | local free 664.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(13), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=13)

- 2026-12-08 12:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/6 | new unbuilt with source 10/1 | local free 659.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(11), local_low_build_concurrency(active=0,source_ready=10)

- 2026-12-08 12:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/11 | new unbuilt with source 10/5 | local free 660.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 13:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 34/13 | new unbuilt with source 20/8 | local free 658.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=20), remote_low_build_concurrency(active=0,source_ready=8)

- 2026-12-08 13:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/12 | new unbuilt with source 10/7 | local free 638.0 GiB | eval containers 0 | alerts local_admission_failures(7), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 13:42:01 UTC+08:00 | published L/R 24/24 | builds 0/1 | unbuilt 31/7 | new unbuilt with source 16/2 | local free 633.0 GiB | eval containers 0 | alerts local_admission_failures(12), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=16)

- 2026-12-08 13:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 28/16 | new unbuilt with source 14/7 | local free 634.0 GiB | eval containers 0 | alerts local_admission_failures(11), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=14), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 14:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/9 | new unbuilt with source 9/4 | local free 625.0 GiB | eval containers 0 | alerts local_admission_failures(11), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 14:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/11 | new unbuilt with source 11/6 | local free 625.0 GiB | eval containers 0 | alerts local_admission_failures(8), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=11), remote_low_build_concurrency(active=0,source_ready=6)

- 2026-12-08 14:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/12 | new unbuilt with source 11/7 | local free 624.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=11), remote_low_build_concurrency(active=0,source_ready=7)

- 2026-12-08 14:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/10 | new unbuilt with source 10/5 | local free 620.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(14), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 15:12:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/9 | new unbuilt with source 10/4 | local free 616.0 GiB | eval containers 0 | alerts local_admission_failures(4), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(13), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 15:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/10 | new unbuilt with source 9/5 | local free 615.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(12), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 15:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/9 | new unbuilt with source 10/4 | local free 610.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci semantic, remote_admission_failures(11), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 15:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/9 | new unbuilt with source 10/4 | local free 602.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(11), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 16:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/10 | new unbuilt with source 10/5 | local free 599.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(10), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 16:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/9 | new unbuilt with source 10/4 | local free 596.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 16:42:01 UTC+08:00 | published L/R 24/24 | builds 0/1 | unbuilt 31/8 | new unbuilt with source 9/3 | local free 591.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=9), remote_low_build_concurrency(active=1,source_ready=3)

- 2026-12-08 16:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 33/10 | new unbuilt with source 8/4 | local free 593.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=8), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 17:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/7 | new unbuilt with source 9/2 | local free 589.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 17:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/10 | new unbuilt with source 10/5 | local free 586.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=5)

- 2026-12-08 17:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 24/9 | new unbuilt with source 10/3 | local free 584.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=3)

- 2026-12-08 17:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 26/9 | new unbuilt with source 12/4 | local free 588.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=12), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 18:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 25/9 | new unbuilt with source 10/4 | local free 586.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci semantic, remote_daemon_down:cwci scan, remote_daemon_down:cwci semantic, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=10), remote_low_build_concurrency(active=0,source_ready=4)

- 2026-12-08 18:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 581.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, remote_admission_failures(9), local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 18:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 577.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, remote_admission_failures(8), local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 18:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 573.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, remote_admission_failures(6), local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 19:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 570.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, remote_admission_failures(1), local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 19:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 566.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 19:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 562.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 19:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 557.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 20:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 553.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 20:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 548.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 20:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 542.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 20:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 537.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 21:12:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 535.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 21:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 535.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 21:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 534.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 21:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 534.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 22:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 534.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 22:27:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 530.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 22:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 533.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 22:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 533.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 23:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 526.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 23:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 517.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 23:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-08 23:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 00:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 00:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 00:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 00:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 01:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 01:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 01:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 511.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 01:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 02:12:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 02:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 02:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 02:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 03:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 03:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 03:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 03:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 04:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 04:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 590.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 04:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 04:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 05:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 591.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 05:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 589.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 05:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 586.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 05:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 581.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 06:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 576.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 06:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 569.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 06:42:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 559.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 06:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 07:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 07:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 07:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 07:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 545.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 08:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 545.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 08:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 545.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 08:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 545.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 08:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 545.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 09:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 09:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 09:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 09:57:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 10:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 10:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 10:42:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 10:57:02 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

- 2026-12-09 11:12:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 23/5 | new unbuilt with source 9/0 | local free 546.0 GiB | eval containers 0 | alerts local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci semantic, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, remote_daemon_down:cwci scan, remote_daemon_down:cwci intake, remote_daemon_down:cwci semantic, remote_daemon_down:cwci image-build, remote_daemon_down:cwci eval, remote_daemon_down:cwci gc, remote_daemon_down:cwci publish-accepted, local_low_build_concurrency(active=0,source_ready=9)

### 2026-12-09 11:25 CST · JTY1 接管

- Step 0。原双机 Clash 请求超时。本地切至香港 A04，127.0.0.2:7896 和实际构建桥 10.123.0.1:18896 均返回 204。远端节点测速无可用结果，已将远端 Clash 选择器接到回环 SSH 转发，使用本地 7897 上游。远端 127.0.0.1:7896 与 192.168.227.1:18896 均返回 204。
- Step 1。双机开启 hard_funnel_v2，候选本地 10、远端 13，全部匹配 build_ready。脚本分别对 5、7 项旧状态执行重置。cpamp 的 4df09d8e 对应两个修复提交，其中一个已有 image_ready。
- Step 2。核验双机在运行的进程参数及环境，本地 image-build/eval/model-build 为 24/16/8，远端为 16/16/8。两端为 dockerfile 模式，semantic/difficulty 窗口休眠。调度优先使用清单，跳过 11 个禁止重跑的仓库。已修复本地 model-build 的失效 review socket。langwatch 生成第一轮 pnpm 补依赖方案，构建中。
- Step 3。远端 wfonly、offlinelog 的 watcher 与单次 batch 入口均已加 nolog 门禁，两个空闲 watcher 已重载。用 45/46 步测试边界，用 24 个真实 summary 回放，4 个符合 easy_skip、20 个放行。按等价任务次数折算，历史样本可少派 8/72 个评测，没有实测 Token 节省率。启动时双机各有 24 个已发布 GHA 任务。
- Step 4。双机 GC 加入 stopped-only 模式，15 分钟巡检去掉对 eval-dind 的清理。30 分钟清理 dry-run 返回双机结构化报告，待回收容器均为 0，本地候选镜像 0、远端 2。已启动 cwci-cleanup-30m，首轮实际回收结果单独核验。

- 2026-12-09 11:27:01 UTC+08:00 | published L/R 24/24 | builds 0/0 | unbuilt 129/5 | new unbuilt with source 17/0 | local free 552.0 GiB | eval containers 0 | alerts remote_admission_failures(2), local_low_build_concurrency(active=0,source_ready=17)
- 2026-12-09 11:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, missing_img:Basekick-Labs/arc@40e34bcf, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, missing_img:temporalio/sdk-go@ba903122, missing_img:go-gitea/gitea@a410568c, missing_img:cordiverse/cordis@cc35d329, missing_img:adorsys/keycloak-config-cli@b27d97d7
- 2026-12-09 11:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 24.5G -> 24.5G)

- 11:33 CST。远端构建高峰时本地系统 7897 出现超时，采集 Clash 的活动上游改为 SSH 转发至本地 127.0.0.2:7896。两端复测 generate_204=204、GitHub robots.txt=200。远端 model-build 原直连返回 401，现使用仓库已有的私有 Unix socket，经 SSH 接入本地 review relay。
- 清理首轮远端成功，本地 BuildKit 缓存清理超时。本地 Docker 存储还有 548 GiB，已按磁盘水位跳过这项缓存清理，并重载 1800 秒守护。11:28 实跑完成，双机回收容器 0、镜像 0。远端采集盘随后触发容量保护，依次限制新派发至 4/1，余量回到 32 GiB 后自动恢复 16。另已按容器引用和活跃 Dockerfile 筛选，移除 8 个闲置的旧版工具链标签。
- superdb/super 和 HelixDB/helix-db 的 source-status 标注 ready，但源码树及 source.git 已被回收，导致 static_zero_executable_jobs。已从 git 对象重新生成，核对两端 tree 与补丁 SHA-256 后重新排入构建。修复 image-build 仍按旧阈值拒绝 golden 两文件候选的问题。langwatch 新薄层已 image_ready 并进入对照评测。双机部署 6d8fa1b，279 项测试通过。

### 2026-12-09 11:40 CST · 156-15 采集盘在线扩容

用户确认扩容。已核对 /dev/loop5、backing file inode、挂载点和 ext4 UUID。将 /dev/shm/jiangty9-hardci-docker.ext4 从 95 GiB 扩到 128 GiB，更新 loop 容量后在线执行 resize2fs。文件系统从 93.5 GiB 增至 125.9 GiB。首次读取主超级块时出现校验和告警，经内核对采集盘短暂冻结写入并立即解冻，将元数据同步后重新核验通过。块数 33554432，块大小 4096，UUID 保持一致，内核 ext4 错误计数为 0。读写探针通过，复核时余量 58.8 GiB。采集 Docker StartedAt 和 RestartCount=0 保持一致，远端调度恢复 build_workers=16、eval_workers=16。盘文件位于 /dev/shm，容量和数据与该内存盘的生命周期一致。

Roundhouse 根据 oracle 实际日志生成 gh 薄层补包方案。spqr 修正 apt 可安装候选检测后重新排队，双机 61ffab4 的 279 项测试通过。远端 MemTensor 的 model-build 已生成 npm 离线缓存补包方案。以上均待新一轮双对照回执确认入库。

- 2026-12-09 11:42:01 UTC+08:00 | published L/R 24/24 | builds 13/14 | unbuilt 116/178 | new unbuilt with source 17/30 | local free 546.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(10)
- 2026-12-09 11:42:01 UTC+08:00 | local RustPython/RustPython@f23e581c..6dd75f65 | image_ready | repair=None feasible=None | rustpython-rustpython-f23e581c-6dd75f65-b6894c8baa-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local roundhouse-rb/roundhouse@b20c69a1..86bf0e3e | building | repair=1 feasible=True | roundhouse-rb-roundhouse-b20c69a1-86bf0e3e-09e9570dd0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local pg-sharding/spqr@081555ad..f78ed7b7 | building | repair=None feasible=None | 待验收
- 2026-12-09 11:42:01 UTC+08:00 | local superdb/super@76d525db..7e2c1635 | preparing_image | repair=None feasible=None | superdb-super-76d525db-7e2c1635-42fca2c570-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | preparing_image | repair=None feasible=None | 待验收
- 2026-12-09 11:42:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | filtered_out | repair=2 feasible=False | langwatch-langwatch-3db2fb9c-fc986221-477be76d6f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local tikv/pd@70dc2a27..830f29e7 | image_ready | repair=None feasible=None | tikv-pd-70dc2a27-830f29e7-3eca4ec663-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local Infisical/infisical@fb36fb3e..784a6857 | filtered_out | repair=1 feasible=False | infisical-infisical-fb36fb3e-784a6857-e3fe2f8fce-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local tastyeffectco/sandboxd@a36d3e84..b78861b6 | filtered_out | repair=1 feasible=False | tastyeffectco-sandboxd-a36d3e84-b78861b6-9cedec1e1d-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local pipelab-org/pipelock@cc2672a6..0e935d95 | build_failed | repair=1 feasible=True | pipelab-org-pipelock-cc2672a6-0e935d95-8135e887e1-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 11:42:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | image_ready | repair=None feasible=None | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-0c9d62c487-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | image_ready | repair=None feasible=None | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | building | repair=None feasible=None | 待验收
- 2026-12-09 11:42:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | image_ready | repair=2 feasible=True | cpamp-hq-cpamp-4df09d8e-43f0086b-6b199cc9ca-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | image_ready | repair=None feasible=None | lance-format-lance-2e0573e0-fdddb34e-f450443a7a-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | building | repair=None feasible=None | 待验收
- 2026-12-09 11:42:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | building | repair=None feasible=None | 待验收
- 2026-12-09 11:42:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | image_ready | repair=1 feasible=True | memtensor-memmy-agent-63b5fabb-473a19b1-9eb1580ab2-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=None feasible=None | dagucloud-dagu-f8a2a321-6889691b-a4ed9d39f3-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | image_ready | repair=1 feasible=True | inngest-inngest-js-ca4dc1f0-d16b49e9-68f6db51cd-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | building | repair=1 feasible=True | inngest-inngest-js-17c8180b-9b0126e1-e5c9fda6af-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | building | repair=None feasible=None | agentscope-ai-agentteams-4e829062-6ee1d442-7d1d94d58d-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | image_ready | repair=1 feasible=True | fei-craft-ds-bot-ac3c2fe8-6607882a-df2687b909-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:42:01 UTC+08:00 | remote Remote reset stale: missing_img:PasarGuard/panel@0006bf8a, missing_img:DeadWaveWave/opencove@6394bfe7, missing_img:kividbio/kividb@b34ece63, missing_img:infiniflow/infinity@4eed98d6, legacy:blogminhquy/javis-os@2b59b107, missing_img:adorsys/keycloak-config-cli@b27d97d7

- 11:42 CST 复核。扩容后再次读取主超级块通过，采集盘 125.9 GiB，余 47.7 GiB，ext4 错误计数 0。首个更新后的巡检实际记录本地 13、远端 14 个构建，已按完整提交对记录 23 个候选（cpamp 前缀匹配两个提交对）。Roundhouse、cpamp 和 DS-Bot 的薄层已 image_ready，MemTensor 与一条 inngest 正在构建薄层。当前已发布 24 题，本轮暂无新增通过双对照入库。双机版本 78ad33e，15 分钟巡检及 30 分钟清理持续运行。

### 2026-12-09 11:51 CST 双机构建与代理复测

- 11:51 本地构建 13/24、评测 2/16，远端构建 16/16、评测 7/16。11:48 抽查最近 30 分钟内更新且状态为 image_ready 的回执，本地 3、远端 7，双机均发布 24 题。本地已恢复 cwci/gha-verifier:v1，核对镜像 ID 与远端采集 Docker 一致。
- 远端 11:34 的 dapr、rill、RustPython、cpamp、FastGPT、LoopForge 当次构建日志均含 no space left on device。11:49 FastGPT 已 image_ready，另五个对应提交对仍为 building。扩容后远端盘 125.9 GiB，11:48 余 43.1 GiB，11:51 余 29.0 GiB，保留按水位限制新派发的守护。
- 双机实际桥接容器均成功访问 GitHub。宿主与桥接代理各请求 GitHub、npm 和 Google 三轮，本地成功 15/18，远端 18/18。随后远端 18896 请求 GitHub、npm 成功 5/6，其中 GitHub 一次超时，后续恢复。远端宿主回环 18761 成功 6/6。构建桥接入口仍为 18896。
- 远端桥接容器直连下载同一 Noble Packages.xz 的 1 MiB 范围，三轮南京源 2.05–2.73 MB/s、阿里云 0.120–0.123 MB/s，清华 HTTP 返回 403。远端宿主用 Ubuntu archive keyring 核验南京源 noble、noble-updates、noble-security 三份 InRelease 均成功。远端 image-build 和 model-build 启动脚本已设南京源并加入 no_proxy，bash -n 通过，下次启动时生效，当前进程沿用原配置。

- 2026-12-09 11:57:01 UTC+08:00 | published L/R 24/24 | builds 17/15 | unbuilt 108/175 | new unbuilt with source 17/31 | local free 529.0 GiB | eval containers 0 | alerts local_admission_failures(8), remote_admission_failures(15)
- 2026-12-09 11:57:01 UTC+08:00 | local RustPython/RustPython@f23e581c..6dd75f65 | filtered_out | repair=1 feasible=False | rustpython-rustpython-f23e581c-6dd75f65-b6894c8baa-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | local roundhouse-rb/roundhouse@b20c69a1..86bf0e3e | filtered_out | repair=2 feasible=False | roundhouse-rb-roundhouse-b20c69a1-86bf0e3e-2b37362a32-gha nop_execution_error nop=None oracle=None
- 2026-12-09 11:57:01 UTC+08:00 | local pg-sharding/spqr@081555ad..f78ed7b7 | image_ready | repair=None feasible=None | pg-sharding-spqr-081555ad-f78ed7b7-1d25b24029-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | local superdb/super@76d525db..7e2c1635 | building | repair=None feasible=None | superdb-super-76d525db-7e2c1635-42fca2c570-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=None feasible=None | 待验收
- 2026-12-09 11:57:01 UTC+08:00 | local tikv/pd@70dc2a27..830f29e7 | filtered_out | repair=1 feasible=False | tikv-pd-70dc2a27-830f29e7-6765023e5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 11:57:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=1 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-0c9d62c487-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | image_ready | repair=None feasible=None | 待验收
- 2026-12-09 11:57:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | image_ready | repair=None feasible=None | dapr-dapr-bc39ba1f-3823a466-e1c2dd8dd9-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | image_ready | repair=None feasible=None | rilldata-rill-c93d4e19-2e5162e0-6b29ab797c-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | build_failed | repair=1 feasible=True | memtensor-memmy-agent-63b5fabb-473a19b1-9eb1580ab2-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-a4ed9d39f3-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | image_ready | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 11:57:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=2 feasible=False | fei-craft-ds-bot-ac3c2fe8-6607882a-4edbe928ac-gha nop_offline_env_error nop=0.0 oracle=0.0

- 12:01 CST 双机快照。与 11:51 相比，当前有 16 个提交对的镜像回执在窗口内更新为 image_ready（本地 5、远端 11，含重建）。本地构建 13/24、评测 5/16，远端构建 16/16、评测 8/16。远端采集盘余 46.6 GiB。两端发布清单一致，共 24 题。窗口内更新的 15 份验收回执中，9 份 nop_offline_env_error，5 份 oracle_unexpected_reward，1 份 nop_unexpected_reward，无新增通过双对照。此前遇到写盘失败的 dapr、rill、LoopForge 和 cpamp 均已有就绪镜像。

- 2026-12-09 12:12:02 UTC+08:00 | published L/R 24/25 | builds 6/16 | unbuilt 108/170 | new unbuilt with source 16/26 | local free 511.0 GiB | eval containers 0 | alerts local_admission_failures(15), remote_admission_failures(15), git_head_mismatch:local=78ad33e vs remote=1312298
- 2026-12-09 12:12:02 UTC+08:00 | local superdb/super@76d525db..7e2c1635 | image_ready | repair=None feasible=None | superdb-super-76d525db-7e2c1635-e501395649-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:12:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 12:12:02 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | image_ready | repair=None feasible=None | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:12:02 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:12:02 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-09 12:12:02 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:12:02 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | image_ready | repair=1 feasible=True | inngest-inngest-js-17c8180b-9b0126e1-31b70bf73c-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:12:02 UTC+08:00 | remote 新入库 dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha

### 2026-12-09 12:22 CST 离线依赖修复与定向重排

远端 dagucloud/dagu 的 12:05 回执为 accepted，nop=0.0、oracle=1.0。发布提交 1312298 已同步，双机发布清单均为 25 题。origin/main 与双机代码均为 e31263b。两机分别执行 282 项全量单测，均通过。双机采集 Docker 的 cwci/gha-verifier:v1 已滚动更新，容器内核对 normalizer.py 和提交标记，并在 --network none 下通过导入与规则冒烟。原有构建和 eval 均继续运行。

修复覆盖 npm 共用缓存与四层清单搜索、uv 精确 Python 版本、python 命令、离线工具版本检查与 Maven/Gradle 插件预热。另按 TiKV 的 Makefile 固定版本及忽略目录放置 golangci-lint，保留 make 的版本检查与全部测试。

按提交对和最近的两组控制日志重置 13 个候选。本地 3 个均已进入准备或构建，远端 10 个在 16 路满载下排队。6 个有本地父镜像可走薄层，7 个走新 Dockerfile。重置前保存原收据和修复计划于各自 harbor-intake/diagnostics/framework-reset-e31263b，保留历史验收回执、镜像和运行中任务。cpamp 两对最新错误为 Go 测试失败，langwatch 最新失败含 changes 与下游汇总，另一条 cuga-agent 缺 torchvision wheel，这四对保留原状态。候选重建后仍需重新通过双对照。

- 2026-12-09 12:27:01 UTC+08:00 | published L/R 25/25 | builds 2/12 | unbuilt 108/161 | new unbuilt with source 16/17 | local free 497.0 GiB | eval containers 2 | alerts local_admission_failures(15), remote_admission_failures(15), git_head_mismatch:local=e31263b vs remote=5adc40e
- 2026-12-09 12:27:01 UTC+08:00 | local tikv/pd@70dc2a27..830f29e7 | image_ready | repair=0 feasible=True | tikv-pd-70dc2a27-830f29e7-7f97fd087f-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | local 新入库 dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha
- 2026-12-09 12:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 12:27:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | building | repair=0 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-0c9d62c487-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | building | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-f450443a7a-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | image_ready | repair=0 feasible=True | rilldata-rill-c93d4e19-2e5162e0-6b29ab797c-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | queued | repair=0 feasible=True | memtensor-memmy-agent-63b5fabb-473a19b1-9eb1580ab2-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | queued | repair=0 feasible=True | fei-craft-ds-bot-ac3c2fe8-6607882a-4edbe928ac-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 21.4G -> 21.4G)
- 2026-12-09 12:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

### 2026-12-09 12:31 CST Java 测试依赖、Go 临时目录与远端滚动生效

origin/main 与双机代码均为 5adc40e。双机各 284 项单测全部通过。双机采集 Docker 重建 cwci/gha-verifier:v1，断网容器内验证 normalizer 内容与 Git 一致。Maven 的 test-compile 和 Gradle 的 testClasses 用于预热测试依赖，实际验收仍执行原工作流。公共镜像提供可写 /ci-scratch，Go 预热会创建自定义 GOTMPDIR，无法写入时回退到 Go 默认临时目录。

16 路期间的 nanobot 和 AgentTeams 构建日志出现 ENOSPC。12:26 起远端新派发最高 12 路，评测 16 路。低盘保护在余 23.7 GiB 时降到 4，正在运行的构建自然结束。远端 image-build 使用主机热加载的南京源，已在原调度进程环境中实测 rill 的 Dockerfile，APT 替换目标为 http://mirrors.nju.edu.cn/ubuntu。

上轮和本轮的定向重置已覆盖名单全部 13 个仓库。新恢复 langwatch 与较早的两条 kividb 误标，另恢复旧 TiKV 提交对被 GC 回收的源材料，核对两端 Git 树、工作流和补丁哈希，按 Makefile 的 2.14.0 固定版本重排。kividb@3b9f5496 的过时环境判定已清除，其提交对仍受 intake 的 excluded_outside_scope 约束。Lance 已在旧构建完成后排入带 Java 测试依赖的下一轮；kividb@b34ece63 的一次性请求已落盘，等待当前构建及评测空闲后处理，记录位于远端 harbor-intake/diagnostics/framework-reset-5adc40e/deferred.json。

- 12:33 CST 复核。按用户列出的 13 个仓库去重，双机累计重置 16 个提交对，其中 8 个原标 offline_feasible=False；另有 kividb@b34ece63 的空闲重置请求已持久化。远端 12:31:37 从低盘保护恢复至 12 路，运行中薄层容器 cwci-rec-inc-2ca08d864c22 的 Ubuntu APT 源已实测为南京源。

- 12:33 CST 最终核对。远端一次性重置记录确认 kividb@b34ece63 已于 12:32:54 在旧构建释放后完成重置，待空闲列表已清空。名单共 13 个仓库、17 个不同提交对，本地 4 对、远端 13 对；其中 8 对曾被标为 offline_feasible=False。远端实际 12/12 路，/dind-ram 使用率 72%，可用 35.4 GiB。

- 2026-12-09 12:42:01 UTC+08:00 | published L/R 25/None | builds 2/None | unbuilt 109/None | new unbuilt with source 15/None | local free 491.0 GiB | eval containers 0 | alerts local_admission_failures(15), remote_ssh_exception
- 2026-12-09 12:42:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=0 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-477be76d6f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:MHSanaei/3x-ui@da5d923c, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 12:57:01 UTC+08:00 | published L/R 25/25 | builds 0/4 | unbuilt 109/155 | new unbuilt with source 15/11 | local free 491.0 GiB | eval containers 4 | alerts local_admission_failures(15), remote_admission_failures(15), local_low_build_concurrency(active=0,source_ready=15)
- 2026-12-09 12:57:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | image_ready | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | image_ready | repair=0 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-477be76d6f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 12:57:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | image_ready | repair=0 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-40caa2a918-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | image_ready | repair=None feasible=None | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | image_ready | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | image_ready | repair=None feasible=None | dapr-dapr-bc39ba1f-3823a466-e1c2dd8dd9-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | image_ready | repair=0 feasible=True | rilldata-rill-c93d4e19-2e5162e0-7e2dcf506d-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=0 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-042bc46f5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-09 12:57:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | image_ready | repair=1 feasible=True | inngest-inngest-js-17c8180b-9b0126e1-31b70bf73c-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=0 feasible=False | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 12:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 24.7G -> 24.7G)

- 2026-12-09 13:12:01 UTC+08:00 | published L/R 25/None | builds 0/None | unbuilt 109/None | new unbuilt with source 17/None | local free 492.0 GiB | eval containers 0 | alerts local_admission_failures(9), remote_ssh_exception, local_low_build_concurrency(active=0,source_ready=17)
- 2026-12-09 13:12:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | build_failed | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 13:27:01 UTC+08:00 | published L/R 25/25 | builds 8/4 | unbuilt 109/151 | new unbuilt with source 17/17 | local free 506.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(15)
- 2026-12-09 13:27:01 UTC+08:00 | local pg-sharding/spqr@081555ad..f78ed7b7 | filtered_out | repair=1 feasible=False | pg-sharding-spqr-081555ad-f78ed7b7-1d25b24029-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local superdb/super@76d525db..7e2c1635 | image_ready | repair=1 feasible=False | superdb-super-76d525db-7e2c1635-877b6468fc-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local tikv/pd@70dc2a27..830f29e7 | image_ready | repair=1 feasible=False | tikv-pd-70dc2a27-830f29e7-c3dccf70e1-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local pipelab-org/pipelock@cc2672a6..0e935d95 | building | repair=1 feasible=True | pipelab-org-pipelock-cc2672a6-0e935d95-8135e887e1-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 13:27:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | building | repair=0 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-40caa2a918-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | image_ready | repair=None feasible=None | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | image_ready | repair=1 feasible=True | dapr-dapr-bc39ba1f-3823a466-e1c2dd8dd9-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | building | repair=0 feasible=True | rilldata-rill-c93d4e19-2e5162e0-7e2dcf506d-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=0 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-042bc46f5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-09 13:27:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | building | repair=1 feasible=True | inngest-inngest-js-17c8180b-9b0126e1-31b70bf73c-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=0 feasible=False | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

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

- 2026-12-09 13:42:02 UTC+08:00 | published L/R 25/None | builds 15/None | unbuilt 96/None | new unbuilt with source 17/None | local free 492.0 GiB | eval containers 0 | alerts local_admission_failures(8), remote_ssh_exception
- 2026-12-09 13:42:02 UTC+08:00 | local superdb/super@76d525db..7e2c1635 | filtered_out | repair=1 feasible=False | superdb-super-76d525db-7e2c1635-877b6468fc-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:42:02 UTC+08:00 | local tikv/pd@70dc2a27..830f29e7 | filtered_out | repair=1 feasible=False | tikv-pd-70dc2a27-830f29e7-c3dccf70e1-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:42:02 UTC+08:00 | local pipelab-org/pipelock@cc2672a6..0e935d95 | filtered_out | repair=1 feasible=False | pipelab-org-pipelock-cc2672a6-0e935d95-4f239afb27-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:42:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 13:57:01 UTC+08:00 | published L/R 25/25 | builds 9/4 | unbuilt 98/151 | new unbuilt with source 19/39 | local free 474.0 GiB | eval containers 0 | alerts local_admission_failures(13), remote_admission_failures(15), remote_dind_ram_low:19.6G
- 2026-12-09 13:57:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | build_failed | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, missing_img:Louis-CFM/coucou@0571449d, legacy:Lumiwealth/lumibot@04460166, missing_img:posit-dev/py-shiny@4fa0315a, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 13:57:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | image_ready | repair=0 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-40caa2a918-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | image_ready | repair=1 feasible=True | rilldata-rill-c93d4e19-2e5162e0-7fee5d340f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=0 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-042bc46f5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-09 13:57:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=0 feasible=False | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 13:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 19.6G -> 19.6G)

- 2026-12-09 14:12:01 UTC+08:00 | published L/R 26/26 | builds 1/5 | unbuilt 101/150 | new unbuilt with source 19/48 | local free 470.0 GiB | eval containers 0 | alerts local_admission_failures(15), remote_admission_failures(15), local_low_build_concurrency(active=1,source_ready=19)
- 2026-12-09 14:12:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | build_failed | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 14:12:01 UTC+08:00 | local 新入库 mhsanaei-3x-ui-da5d923c-d24945e6-acde7d19f6-gha
- 2026-12-09 14:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 14:12:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | image_ready | repair=1 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-09a1a3a9fc-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 14:12:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 14:12:01 UTC+08:00 | remote 新入库 mhsanaei-3x-ui-da5d923c-d24945e6-acde7d19f6-gha

- 2026-12-09 14:27:01 UTC+08:00 | published L/R 26/26 | builds 5/12 | unbuilt 96/136 | new unbuilt with source 19/57 | local free 459.0 GiB | eval containers 2 | alerts local_admission_failures(15), remote_admission_failures(15)
- 2026-12-09 14:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 14:27:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | building | repair=2 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-65b8958ffa-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 14:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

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

- 2026-12-09 14:42:01 UTC+08:00 | published L/R 26/26 | builds 10/12 | unbuilt 86/121 | new unbuilt with source 19/42 | local free 436.0 GiB | eval containers 2 | alerts local_admission_failures(15), remote_admission_failures(15)
- 2026-12-09 14:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 14:42:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | image_ready | repair=2 feasible=True | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-65b8958ffa-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 14:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 14:57:01 UTC+08:00 | published L/R 26/26 | builds 13/12 | unbuilt 79/112 | new unbuilt with source 19/55 | local free 422.0 GiB | eval containers 3 | alerts local_admission_failures(10), remote_admission_failures(15)
- 2026-12-09 14:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 14:57:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-09 14:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

## 2026-12-09 15:10 CST 双机 model-build 切换阿里云 GLM-5.3

- `cwci/auditor.py` 为 Codex 复核默认附加 `model_reasoning_effort`（默认 low），`CWCI_CODEX_DIRECT=1` 时清除子进程代理，并容忍 GLM 输出前后说明文字及 fenced JSON。`cwci/gha_packager.py` 在 `nop_offline_env_error` 且确定性规则未命中时默认跳过 LLM，仅 oracle 失败继续调模型；修复轮数默认普通仓 1、黄金仓 2，仍可用 `CWCI_GHA_MAX_REPAIR_ROUNDS` 覆盖。
- 本地 `/tmp/run_local_model_build.sh` 与远端转发的 `/tmp/jty1-review-current.sh` 均改用 `cwci-glm53` 的 `CODEX_HOME`、直连 DashScope、low reasoning 和 `HARDCI_MODEL_BUILD_WORKERS=2`。远端 `hardci300-workers:6` 同步降到 2 workers，模型请求继续经既有 SSH Unix socket 转发到本地 GLM relay。
- 先等待 5 个在飞 Codex 请求自然结束，再平滑重启本地 model-build、本地 review relay 和远端 model-build-v2；未强杀任何构建、eval 或 GLM 评测容器。重启后进程环境核验为 workers=2/direct=1/low，`review.sock` 实际 smoke 返回 `{"status":"ok"}`。
- 本地全量 `python3 -m unittest discover -s tests -p 'test_*.py'`（使用 swebench-pro-v2-runtime Python）通过 292/292。
- `ab92369` 已推送 origin/main 并远端 `156-15` 快进；远端同版本全量 unittest 也通过 292/292。

## 2026-12-09 15:36 CST 双机切换 record_once

- 全量验收对照：`dockerfile` 0/118、`incremental_overlay` 6/46、`record_once` 9/95。按用户决策停止继续修纯静态 Dockerfile 模板，双机 image-build / model-build / eval / publish 活跃脚本统一改为 `HARDCI_GHA_WARM_MODE=record_once`，并显式 `CWCI_REUSE_SIBLING_WARM_BASE=1`。本地 image-build 并发 24 -> 12，远端 12 -> 8。
- 保留 GLM-5.3 high 档、Gate B/C、南京 Ubuntu 源和 30 分钟 cleanup。平滑重启仅覆盖 image-build / model-build 进程，未强杀 eval-dind、Harbor verifier 或任何 GLM 评测容器。重启后核验：双机 image-build / model-build 均为 `record_once + reuse_sibling=1`；model-build 的 `CWCI_CODEX_REASONING_EFFORT=high`。
- 本地重置 12 个未 accepted/published 的 dockerfile 失败候选：HelixDB、MemPalace、Model-Optimizer、ember-cloudflare、Open-Web-Analytics、agent-orchestrator、PasarGuard、fastmcp、ethereumjs-monorepo、muse-gadget-sdk、cc-switch、gt。15:36 时 HelixDB 与 agent-orchestrator 已进入 building，其余等待本地 iowait 自适应槽位释放。
- 远端重置 12 个未 accepted/published 的 dockerfile 失败候选：CodeBoarding、DS-Bot、nanobot、LibreCAD、memmy-agent、SkillEvaluator、prime-agent、LoopForge、AiSOC、cogentcore、cpamp、carbon。远端当时 8 个既有构建槽已满，候选保持 sources_ready 并排队，将在真实容器释放后按 record_once 重建。

- 2026-12-09 15:12:01 UTC+08:00 | published L/R 26/26 | builds 15/12 | unbuilt 73/105 | new unbuilt with source 17/61 | local free 400.0 GiB | eval containers 0 | alerts local_admission_failures(8), remote_admission_failures(15)
- 2026-12-09 15:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 15:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 15:14:04 UTC+08:00 | published L/R 26/26 | builds 16/12 | unbuilt 71/101 | new unbuilt with source 22/57 | local free 396.0 GiB | eval containers 0 | alerts local_admission_failures(8), remote_admission_failures(15)
- 2026-12-09 15:14:04 UTC+08:00 | local Local reset stale: missing_img:lgse/strata@cc2595df, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 15:14:04 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 15:27:02 UTC+08:00 | published L/R 26/26 | builds 13/12 | unbuilt 72/96 | new unbuilt with source 20/63 | local free 380.0 GiB | eval containers 0 | alerts local_admission_failures(10), remote_admission_failures(15)
- 2026-12-09 15:27:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 15:27:02 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09T07:30:59.836096+00:00 | 30 分钟清理异常 | local_108_205 Command '['docker', 'image', 'prune', '-f']' timed out after 120 seconds

- 2026-12-09 15:42:01 UTC+08:00 | published L/R 26/26 | builds 12/8 | unbuilt 80/106 | new unbuilt with source 27/72 | local free 375.0 GiB | eval containers 0 | alerts local_admission_failures(12), remote_admission_failures(15), git_head_mismatch:local=88714f2 vs remote=249df03
- 2026-12-09 15:42:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 15:42:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | building | repair=None feasible=None | memtensor-memmy-agent-63b5fabb-473a19b1-042bc46f5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:42:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | queued | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb
- 2026-12-09 15:57:01 UTC+08:00 | published L/R 26/26 | builds 12/4 | unbuilt 73/101 | new unbuilt with source 21/76 | local free 372.0 GiB | eval containers 0 | alerts local_admission_failures(10), remote_admission_failures(15), remote_dind_ram_low:4.6G, git_head_mismatch:local=7c0af60 vs remote=87f7937
- 2026-12-09 15:57:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | build_failed | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 15:57:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | image_ready | repair=None feasible=None | memtensor-memmy-agent-63b5fabb-473a19b1-042bc46f5f-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:57:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 15:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 4.7G -> 4.6G)

- 2026-12-09 16:12:01 UTC+08:00 | published L/R 26/26 | builds 12/4 | unbuilt 72/96 | new unbuilt with source 20/75 | local free 369.0 GiB | eval containers 0 | alerts local_admission_failures(6), remote_admission_failures(15), remote_dind_ram_low:12.3G, git_head_mismatch:local=7c0af60 vs remote=87f7937
- 2026-12-09 16:12:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 16:12:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 16:12:01 UTC+08:00 | local Local reset stale: legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 16:12:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | image_ready | repair=None feasible=None | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 16:12:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 12.3G -> 12.3G)

- 2026-12-09 16:20:00 UTC+08:00 | hard priority rollout | P0 warm golden sibling -> P1 multi-job/cross-layer -> P2 single-job tail now applies to image-build and source pre-staging; hard repo cap is 4 and publisher follows the same cap. Gate A no longer treats non-strict Cargo metadata or absent lock as offline failure; Gate B ignores skipped PR-only change-gate dependencies and normalizer stubs their outputs. Local full unittest: 296 OK (isolated test commit lock; reviewer effort pinned low for test-only run).

- 2026-12-09 16:27:01 UTC+08:00 | published L/R 26/26 | builds 19/2 | unbuilt 74/102 | new unbuilt with source 22/82 | local free 363.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(15), remote_dind_ram_low:8.8G
- 2026-12-09 16:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, missing_img:fwdai/rowel@ae5d09e3, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 16:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 8.8G -> 8.8G)
- 2026-12-09 16:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 16:42:01 UTC+08:00 | published L/R 26/26 | builds 24/5 | unbuilt 74/103 | new unbuilt with source 22/87 | local free 348.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(13), remote_dind_ram_low:2.7G
- 2026-12-09 16:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 16:42:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 2.7G -> 2.7G)

- 2026-12-09 16:57:01 UTC+08:00 | published L/R 26/26 | builds 21/3 | unbuilt 73/103 | new unbuilt with source 21/93 | local free 335.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_admission_failures(15), remote_dind_ram_low:7.0G
- 2026-12-09 16:57:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | build_failed | repair=1 feasible=True | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 16:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 16:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 7.0G -> 7.0G)

- 2026-12-09 17:06:00 UTC+08:00 | offline-env root fix | commit 4eb8f74: offline replay neutralizes chained apt/git/submodule commands, strips checkout fetch-depth=0, propagates image NPM registry, aligns record/freeze/incremental npm registry, pins PNPM_STORE_DIR, adds pnpm fetch and pipx, and Gate B blocks Android sdkmanager/cmdline-tools. Local and remote full unittest both 297 OK; lint-tasks harbor_tasks 26/26 pass.
- 2026-12-09 17:06:00 UTC+08:00 | verifier rollout | rebuilt cwci/gha-verifier:v1 on all 3 Docker daemons: local sha256:10c5338f7c3f, remote collection sha256:10561e5822a8, remote eval-dind sha256:62a5fd6b0bbb. --network none import smoke confirms /opt/cwci_pkg/cwci/gha_engine/normalizer.py contains the root fix. Active *__verifier* cached tags were protected because their containers are running.
- 2026-12-09 17:06:00 UTC+08:00 | smooth reload | local image-build=2036564 eval=2036623; remote image-build=1004829 eval=1004831. Running cwci-rec-* sets were byte-identical before/after reload. Local ethereumjs@70431fab is building and kimi-code@09983c86 is preparing_image; other named samples had no current build receipt to reset, and scriptc remains pre-Gate-B without a workflow-build receipt.

- 2026-12-09 17:12:01 UTC+08:00 | published L/R 26/26 | builds 22/3 | unbuilt 72/102 | new unbuilt with source 20/93 | local free 307.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(10), remote_dind_ram_low:5.7G
- 2026-12-09 17:12:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | build_failed | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 17:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 17:12:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 5.7G -> 5.7G)

- 2026-12-09 18:15:00 UTC+08:00 | verifier duplicate-env hotfix | commit 93dfa14 fixes the case-insensitive workflow/job env collision and adds a normalized YAML uniqueness regression test; local and remote full unittests both pass 297/297. Rebuilt all three cwci/gha-verifier:v1 daemons: local sha256:78e0c7ecd7e1, remote collection sha256:691efdbc0665, remote eval-dind sha256:f0e52d00bf1a. Real published dagucloud/dagu nop smoke on remote eval-dind completed 1 trial, 0 exceptions, reward 0.0 in 9m55s with no `template is not valid` or zero-job failure.
- 2026-12-09 18:15:00 UTC+08:00 | sprint-50 reverify policy | remote 16 earlier `nop_offline_env_error` reverify backups were reclassified: 10 old `dockerfile` candidates restored to avoid wasted rechecks, 6 `record_once` candidates retained, and 7 fresh `nop_zero_jobs_executed` `record_once` evaluations were reset (4 active, 3 queued at snapshot). Local old `dockerfile` reverify backups were restored; only still-building `generaltranslation/gt` remains in its original reset flow.
- 2026-12-09 18:15:00 UTC+08:00 | sprint-50 Wave 1 reset | reset 2 local + 7 remote stale Wave 1 receipts (fastmcp@1d8754a, 3x-ui@d5c3f903, kividb@bcc72e34, kividb@6941a5df, NVIDIA-NeMo x3, OpenFrontIO@156cb083, monty@aa32c558). Post-reset snapshot has no Wave 1 `build_failed`/`filtered_out`; kividb/NVIDIA/fastmcp/monty/dagu/OpenFront/3x-ui pairs are in building, image_ready, or P0 build queue. Both intake and publish processes carry `CWCI_HARD_REPO_MAX_ACCEPTED=6`.
- 2026-12-09 18:15:00 UTC+08:00 | golden rescan and freeze | remote 180-day PR-only rescan completed for all 11 requested golden repos; local rescan is running with per-repo timeout and does not touch core workers. Remote throttle guard PID 2353576 keeps build workers 8 when DinD has >=15G free and drops to 4 below that; it never kills containers. Core engine code is frozen after 93dfa14; local image-build=12/12, eval=16/16, all core workers alive on both machines, and remote eval-auto-glm53 continues automatic nolog stamping.

- 2026-12-09 17:27:01 UTC+08:00 | published L/R 26/26 | builds 20/9 | unbuilt 80/115 | new unbuilt with source 25/104 | local free 300.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(6)
- 2026-12-09 17:27:01 UTC+08:00 | local Local reset stale: missing_img:gastownhall/beads@e813d2fb, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 17:27:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | image_ready | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-09 17:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 23.9G -> 23.8G)
- 2026-12-09 17:27:01 UTC+08:00 | remote Remote reset stale: missing_img:beenuar/AiSOC@a367c3bb, missing_img:charmbracelet/crush@9d390899, missing_img:yandex/odyssey@43ea464b, missing_img:ppmpreetham/BUI@1ed9a75e, missing_img:marimo-team/marimo@224abbad, missing_img:volcengine/OpenViking@2385b6f0, missing_img:apache/artemis@c5ae238c, missing_img:simplexai-labs/linger@907fbc0c, missing_img:ppmpreetham/BUI@67689bdd, missing_img:oomol-lab/open-connector@c5ba5dca, missing_img:google/adk-go@fad034f8, missing_img:zizmorcore/zizmor@54740f4c

- 2026-12-09T09:33:54.983230+00:00 | 30 分钟清理异常 | local_108_205 Command '['docker', 'image', 'prune', '-f']' timed out after 120 seconds

- 2026-12-09 17:42:01 UTC+08:00 | published L/R 26/26 | builds 16/5 | unbuilt 81/116 | new unbuilt with source 25/102 | local free 297.0 GiB | eval containers 0 | alerts local_admission_failures(7), remote_admission_failures(15), remote_dind_ram_low:10.5G
- 2026-12-09 17:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 17:42:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-09 17:42:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 10.1G -> 10.5G)

- 2026-12-09 17:57:01 UTC+08:00 | published L/R 26/26 | builds 13/4 | unbuilt 81/116 | new unbuilt with source 26/103 | local free 294.0 GiB | eval containers 3 | alerts local_admission_failures(6), remote_admission_failures(15)
- 2026-12-09 17:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 17:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 20.6G -> 20.6G)

- 2026-12-09 18:12:01 UTC+08:00 | published L/R 26/26 | builds 15/4 | unbuilt 85/114 | new unbuilt with source 30/103 | local free 294.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(15), remote_dind_ram_low:10.1G
- 2026-12-09 18:12:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 18:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:eugenioenko/ttt@c446048e, missing_img:zeronsh/zeron@fe8be7fe, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 18:12:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 10.1G -> 10.1G)

- 2026-12-09 18:27:01 UTC+08:00 | published L/R 26/26 | builds 12/4 | unbuilt 82/108 | new unbuilt with source 27/99 | local free 289.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(15), remote_dind_ram_low:10.0G
- 2026-12-09 18:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 18:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 10.0G -> 10.0G)

- 2026-12-09 18:42:02 UTC+08:00 | published L/R 26/27 | builds 11/8 | unbuilt 82/120 | new unbuilt with source 27/111 | local free 283.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(15), git_head_mismatch:local=c7761d2 vs remote=1a338f1
- 2026-12-09 18:42:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 18:42:02 UTC+08:00 | remote 新入库 volcengine-openviking-2385b6f0-59f4a4ef-6755c8c631-gha
- 2026-12-09 18:42:02 UTC+08:00 | remote Remote reset stale: missing_img:WhiskeySockets/Baileys@a2ffdbb7, missing_img:ppmpreetham/BUI@1ed9a75e, missing_img:crbnos/carbon@1f0ec524, missing_img:gronxb/hot-updater@c91a1340, missing_img:omnigent-ai/omnigent@f88d0d25, missing_img:kividbio/kividb@7a1a7a96, missing_img:ArcReel/ArcReel@65e19a15, missing_img:crbnos/carbon@a7c56a87, missing_img:777genius/agent-teams-ai@9026bcc7, missing_img:daymade/claude-code-skills@6333f221, missing_img:gronxb/hot-updater@e0ef581a, missing_img:LibreCAD/LibreCAD@48a2775d, missing_img:infiniflow/infinity@4e4ae72c, missing_img:facebookincubator/muse-gadget-sdk@fb902f13, missing_img:cogentcore/core@df1c3e12, missing_img:JerBouma/FinanceToolkit@63c5e4e5, missing_img:CodeBoarding/CodeBoarding@9242b37e, missing_img:getnao/nao@35ecba03, legacy:TanStack/db@183987fb

- 2026-12-09 18:57:01 UTC+08:00 | published L/R 26/27 | builds 7/8 | unbuilt 82/116 | new unbuilt with source 27/107 | local free 293.0 GiB | eval containers 2 | alerts local_admission_failures(4), remote_admission_failures(15), git_head_mismatch:local=c7761d2 vs remote=1a338f1
- 2026-12-09 18:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 19:12:01 UTC+08:00 | published L/R 26/27 | builds 12/4 | unbuilt 82/110 | new unbuilt with source 27/101 | local free 297.0 GiB | eval containers 2 | alerts local_admission_failures(4), remote_admission_failures(15), git_head_mismatch:local=a62c7f3 vs remote=2327725, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 19:12:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 19:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 19:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 19:21:26 UTC+08:00 | false-green trap rollout | commit a62c7f3 dispatched score>=5 candidates before single-job low-score tails in image-build and source pre-staging; local/remote queue snapshots had 168/198 rank0 candidates. Both machines passed full unittest 298/298. Smooth reloads preserved every in-flight image-build-one child and all image_ready work; no cwci-rec-*, eval-dind, Harbor verifier, normalizer.py, gha_packager.py, or verifier image was touched. Remote capacity guard remained build<=6 (3 below 30G, 1 below 20G) and eval=6.
- 2026-12-09 19:21:26 UTC+08:00 | false-green targeted rescan | relaunched the 15-repo 180-day PR rescan on both machines with corrected gh PATH; the local run was restarted on a temporary valid-token subset after two stale shard tokens failed, and local/remote processes are running. Remote throttle guard PID 3406155 is active and remote DinD retained 52G+ free after safe cleanup. Core engine remains frozen for Sprint-to-50; both repo heads are 2327725 before this patrol-log commit.

- 2026-12-09 19:27:01 UTC+08:00 | published L/R 27/27 | builds 19/7 | unbuilt 82/109 | new unbuilt with source 27/100 | local free 285.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_admission_failures(11), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 19:27:01 UTC+08:00 | local 新入库 volcengine-openviking-2385b6f0-59f4a4ef-6755c8c631-gha
- 2026-12-09 19:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 19:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 21.3G -> 21.3G)
- 2026-12-09 19:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 19:42:02 UTC+08:00 | published L/R 27/27 | builds 16/4 | unbuilt 82/109 | new unbuilt with source 27/98 | local free 283.0 GiB | eval containers 0 | alerts local_admission_failures(6), remote_admission_failures(14), remote_dind_ram_low:15.6G, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 19:42:02 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | build_failed | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 19:42:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 19:42:02 UTC+08:00 | remote Remote safe cleanup (dind-ram 15.6G -> 15.6G)
- 2026-12-09 19:42:02 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 19:57:01 UTC+08:00 | published L/R 27/27 | builds 14/6 | unbuilt 83/100 | new unbuilt with source 28/89 | local free 285.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(14), remote_dind_ram_low:2.5G, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 19:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 19:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 2.5G -> 2.5G)
- 2026-12-09 19:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 20:12:01 UTC+08:00 | published L/R 27/27 | builds 12/6 | unbuilt 82/116 | new unbuilt with source 27/105 | local free 275.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 20:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 20:12:01 UTC+08:00 | remote Remote reset stale: missing_img:WhiskeySockets/Baileys@a2ffdbb7, missing_img:beenuar/AiSOC@a367c3bb, missing_img:ppmpreetham/BUI@1ed9a75e, missing_img:crbnos/carbon@1f0ec524, missing_img:marimo-team/marimo@224abbad, missing_img:omnigent-ai/omnigent@f88d0d25, missing_img:ArcReel/ArcReel@65e19a15, missing_img:jo-duchan/tapflow@f988fc56, missing_img:777genius/agent-teams-ai@9026bcc7, missing_img:daymade/claude-code-skills@6333f221, missing_img:gronxb/hot-updater@e0ef581a, missing_img:RunMaestro/Maestro@b330fb4c, missing_img:ppmpreetham/BUI@67689bdd, missing_img:PrimeIntellect-ai/prime-agent@7d3199a6, missing_img:infiniflow/infinity@4e4ae72c, missing_img:facebookincubator/muse-gadget-sdk@fb902f13, missing_img:NVIDIA-NeMo/labs-OO-Agents@bf348b8b, missing_img:777genius/agent-teams-ai@b415e59c, missing_img:getnao/nao@35ecba03, legacy:TanStack/db@183987fb

- 2026-12-09 20:27:01 UTC+08:00 | published L/R 27/27 | builds 12/6 | unbuilt 84/121 | new unbuilt with source 29/100 | local free 276.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 20:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 20:42:01 UTC+08:00 | published L/R 27/27 | builds 12/6 | unbuilt 84/119 | new unbuilt with source 29/101 | local free 277.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 20:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 20:42:01 UTC+08:00 | remote Remote reset stale: missing_img:WhiskeySockets/Baileys@a2ffdbb7, missing_img:RunMaestro/Maestro@826d3560, missing_img:dagucloud/dagu@600964fb, missing_img:LibreCAD/LibreCAD@48a2775d, legacy:TanStack/db@183987fb

- 2026-12-09 20:57:01 UTC+08:00 | published L/R 27/27 | builds 12/4 | unbuilt 84/122 | new unbuilt with source 29/113 | local free 293.0 GiB | eval containers 1 | alerts local_admission_failures(3), remote_admission_failures(15), remote_dind_ram_low:16.0G, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 20:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 20:57:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 16.0G -> 16.0G)

- 2026-12-09 21:12:01 UTC+08:00 | published L/R 27/27 | builds 12/3 | unbuilt 84/117 | new unbuilt with source 29/108 | local free 294.0 GiB | eval containers 1 | alerts local_admission_failures(3), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 21:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 21:12:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 21.9G -> 21.9G)

- 2026-12-09 21:27:01 UTC+08:00 | published L/R 27/27 | builds 12/3 | unbuilt 84/115 | new unbuilt with source 29/105 | local free 263.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 21:27:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | build_failed | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 21:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 21:27:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 19.6G -> 20.0G)
- 2026-12-09 21:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 21:42:01 UTC+08:00 | published L/R 27/27 | builds 12/3 | unbuilt 83/109 | new unbuilt with source 28/100 | local free 263.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(13), remote_dind_ram_low:13.0G, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 21:42:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 21:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 21:42:01 UTC+08:00 | remote Remote safe cleanup (dind-ram 13.0G -> 13.0G)
- 2026-12-09 21:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 21:57:01 UTC+08:00 | published L/R 27/27 | builds 18/9 | unbuilt 92/130 | new unbuilt with source 37/121 | local free 251.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 21:57:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | build_failed | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 21:57:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 21:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 21:57:01 UTC+08:00 | remote Remote reset stale: missing_img:WhiskeySockets/Baileys@a2ffdbb7, missing_img:beenuar/AiSOC@a367c3bb, missing_img:ppmpreetham/BUI@1ed9a75e, missing_img:marimo-team/marimo@224abbad, missing_img:gronxb/hot-updater@c91a1340, missing_img:omnigent-ai/omnigent@f88d0d25, missing_img:trezor/trezor-suite@46eac250, missing_img:jo-duchan/tapflow@f988fc56, missing_img:777genius/agent-teams-ai@9026bcc7, missing_img:gronxb/hot-updater@e0ef581a, missing_img:infiniflow/infinity@4e4ae72c, missing_img:makecindy/cindy@58a84ca0, missing_img:PrismorSec/prismor@a1f48062, missing_img:777genius/agent-teams-ai@b415e59c, missing_img:makecindy/cindy@8c6db7e2, missing_img:kividbio/kividb@b34ece63, missing_img:getnao/nao@35ecba03, legacy:TanStack/db@183987fb

- 2026-12-09 22:12:01 UTC+08:00 | published L/R 27/27 | builds 12/6 | unbuilt 103/136 | new unbuilt with source 48/126 | local free 250.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 22:12:01 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | build_failed | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-09 22:12:01 UTC+08:00 | local Local reset stale: missing_img:ethereumjs/ethereumjs-monorepo@70431fab, missing_img:yaklang/yakit@422b3add, legacy:Lumiwealth/lumibot@cdb1f50f, missing_img:OrchestratorInc/agent-orchestrator@5409bc0f, missing_img:Noelo-Lab/kuna@4461f622, missing_img:farion1231/cc-switch@22a55726, legacy:Lumiwealth/lumibot@04460166, missing_img:mvanhorn/last30days-skill@44338274, missing_img:eugenioenko/ttt@c446048e, missing_img:flexprice/flexprice@39e3bb0b, missing_img:doobidoo/mcp-memory-service@0f56df3e, missing_img:0xPolygon/bor@a0587684, legacy:ai-dynamo/dynamo@aad28bed, missing_img:facebookincubator/muse-gadget-sdk@fb902f13, missing_img:agentscope-ai/ReMe@51965e7f
- 2026-12-09 22:12:01 UTC+08:00 | remote Remote reset stale: missing_img:charmbracelet/crush@9d390899, missing_img:erxes/erxes@396eb0f7, missing_img:RunMaestro/Maestro@826d3560, missing_img:marketcalls/openalgo@59f19d3f, missing_img:daymade/claude-code-skills@6333f221, missing_img:marketcalls/openalgo@f18189a3, missing_img:tiann/hapi@1ffc4dc4

- 2026-12-09 22:27:01 UTC+08:00 | published L/R 27/27 | builds 14/6 | unbuilt 102/136 | new unbuilt with source 47/126 | local free 254.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 22:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 22:42:01 UTC+08:00 | published L/R 27/27 | builds 11/6 | unbuilt 102/136 | new unbuilt with source 47/125 | local free 245.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(15), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 22:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 22:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09 22:57:01 UTC+08:00 | published L/R 27/27 | builds 12/1 | unbuilt 90/135 | new unbuilt with source 43/124 | local free 239.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(14), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5, remote_low_build_concurrency(active=1,source_ready=124)
- 2026-12-09 22:57:01 UTC+08:00 | local Local reset stale: missing_img:langbot-app/LangBot@7f1a56f3, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 23:12:01 UTC+08:00 | published L/R 27/27 | builds 8/0 | unbuilt 88/150 | new unbuilt with source 43/137 | local free 266.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(7), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5, remote_low_build_concurrency(active=0,source_ready=137)
- 2026-12-09 23:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 23:12:01 UTC+08:00 | remote Remote reset stale: missing_img:infiniflow/infinity@f607752c, missing_img:kividbio/kividb@bcc72e34, missing_img:riverqueue/river@59586cc2, missing_img:kividbio/kividb@6941a5df, missing_img:Tencent/LoopForge@eab68fdc, missing_img:gronxb/hot-updater@6a2af7df, missing_img:gronxb/hot-updater@0834b8b1, missing_img:RunMaestro/Maestro@b330fb4c, missing_img:dagucloud/dagu@600964fb, missing_img:tiann/hapi@54ec278d, missing_img:pocket-nexus/pocketjs@f96229de, missing_img:NVIDIA-NeMo/labs-OO-Agents@edb3f326

- 2026-12-09T15:13:36.747181+00:00 | 30 分钟清理异常 | remote_156_15 Cannot connect to the Docker daemon at unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock. Is the docker daemon running?


- 2026-12-09 23:27:01 UTC+08:00 | published L/R 27/27 | builds 13/0 | unbuilt 80/151 | new unbuilt with source 35/138 | local free 260.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(4), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5, remote_low_build_concurrency(active=0,source_ready=138)
- 2026-12-09 23:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-09 23:42:01 UTC+08:00 | published L/R 27/27 | builds 12/9 | unbuilt 103/144 | new unbuilt with source 36/134 | local free 243.0 GiB | eval containers 0 | alerts local_admission_failures(3), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 23:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-09 23:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-09T15:44:17.938605+00:00 | 30 分钟清理异常 | remote_156_15 Command '['ssh', '-o', 'ConnectTimeout=10', 'jiangty9-156-15', 'set -e; unset DOCKER_CONTEXT; export CWCI_GC_STOPPED_ONLY=1 DOCKER_HOST=unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock HARDCI_STATE_DIR=/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300; cd /mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish; docker version --format \'{{.Server.Version}}\' >/dev/null; REPORT=$(/mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3 -m cwci gc --state-dir /mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300); docker image prune -f >/dev/null; docker builder prune -f --filter until=30m --keep-storage 4GB >/dev/null; docker network prune -f --filter label=cwci.gha=1 --filter until=30m >/dev/null; DDF=$(docker --host unix:///var/run/docker.sock exec hardci-dind-jiangty9 df -h /dind-ram 2>/dev/null | tail -n 1 || true); echo "$REPORT"; echo "__DIND_DF__:$DDF"']' timed out after 360 seconds

- 2026-12-09 23:57:01 UTC+08:00 | published L/R 27/27 | builds 7/9 | unbuilt 99/145 | new unbuilt with source 32/136 | local free 257.0 GiB | eval containers 0 | alerts local_admission_failures(2), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-09 23:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-10 00:12:01 UTC+08:00 | published L/R 27/27 | builds 12/10 | unbuilt 91/131 | new unbuilt with source 24/122 | local free 260.0 GiB | eval containers 0 | alerts local_admission_failures(2), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-10 00:12:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | building | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 00:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 00:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 00:27:01 UTC+08:00 | published L/R 27/27 | builds 8/9 | unbuilt 91/129 | new unbuilt with source 24/121 | local free 244.0 GiB | eval containers 0 | alerts local_admission_failures(2), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-10 00:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 00:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 00:42:01 UTC+08:00 | published L/R 27/27 | builds 6/7 | unbuilt 91/131 | new unbuilt with source 24/123 | local free 251.0 GiB | eval containers 0 | alerts local_admission_failures(3), unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-10 00:42:01 UTC+08:00 | local HelixDB/helix-db@054eebbe..38fbb91d | filtered_out | repair=None feasible=None | helixdb-helix-db-054eebbe-38fbb91d-408b1ca648-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 00:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 00:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 00:57:01 UTC+08:00 | published L/R 27/27 | builds 4/9 | unbuilt 89/132 | new unbuilt with source 22/123 | local free 253.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci scan, local_daemon_down:cwci intake, local_daemon_down:cwci model-build, local_daemon_down:cwci image-build, local_daemon_down:cwci eval, local_daemon_down:cwci gc, git_head_mismatch:local=646745b vs remote=66b6539, unaudited_glm53_zeros(1): runs_nolog/volcengine-openviking-2385b6f0-5__n6WvNf5
- 2026-12-10 00:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 00:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 01:12:01 UTC+08:00 | published L/R 27/27 | builds 7/9 | unbuilt 89/134 | new unbuilt with source 22/121 | local free 243.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(4)
- 2026-12-10 01:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 01:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 01:27:01 UTC+08:00 | published L/R 27/27 | builds 2/9 | unbuilt 89/129 | new unbuilt with source 19/120 | local free 253.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(2)
- 2026-12-10 01:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 01:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 01:42:02 UTC+08:00 | published L/R 27/27 | builds 3/9 | unbuilt 90/113 | new unbuilt with source 22/104 | local free 220.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(3)
- 2026-12-10 01:42:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed

- 2026-12-10 01:57:01 UTC+08:00 | published L/R 27/27 | builds 5/9 | unbuilt 89/113 | new unbuilt with source 23/104 | local free 225.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(3)
- 2026-12-10 01:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:securo-finance/securo@5316983b, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 01:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-10 02:12:03 UTC+08:00 | published L/R 27/27 | builds 12/9 | unbuilt 77/109 | new unbuilt with source 37/100 | local free 211.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(2)
- 2026-12-10 02:12:03 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 02:12:03 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 02:27:01 UTC+08:00 | published L/R 27/27 | builds 4/7 | unbuilt 86/119 | new unbuilt with source 46/111 | local free 211.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(3)
- 2026-12-10 02:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:databendlabs/openraft@2d0c6561, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 02:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 02:42:01 UTC+08:00 | published L/R 27/27 | builds 3/4 | unbuilt 83/114 | new unbuilt with source 44/106 | local free 227.0 GiB | eval containers 0 | alerts remote_admission_failures(3)
- 2026-12-10 02:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 02:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 02:57:01 UTC+08:00 | published L/R 27/27 | builds 8/9 | unbuilt 79/105 | new unbuilt with source 40/96 | local free 222.0 GiB | eval containers 0 | alerts remote_admission_failures(3)
- 2026-12-10 02:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 02:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 03:12:01 UTC+08:00 | published L/R 27/27 | builds 9/8 | unbuilt 70/100 | new unbuilt with source 40/91 | local free 202.0 GiB | eval containers 0 | alerts remote_admission_failures(2)
- 2026-12-10 03:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 03:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 03:27:01 UTC+08:00 | published L/R 27/28 | builds 8/9 | unbuilt 69/96 | new unbuilt with source 39/87 | local free 226.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1), git_head_mismatch:local=4c83fd3 vs remote=90aba0f
- 2026-12-10 03:27:01 UTC+08:00 | local Local reset stale: missing_img:lgse/strata@cc2595df, missing_img:RunMaestro/Maestro@527cf8ad, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:MemPalace/mempalace@2cd12648, missing_img:GetStream/Agents@4240baf5, legacy:ai-dynamo/dynamo@aad28bed, missing_img:RunMaestro/Maestro@52ca1be9, missing_img:facebookincubator/muse-gadget-sdk@fe47541b, missing_img:aipoch/open-science@4f2b925a, legacy:Lumiwealth/lumibot@0f618015, missing_img:narwhals-dev/narwhals@a20aff66, missing_img:securo-finance/securo@59515175
- 2026-12-10 03:27:01 UTC+08:00 | remote 新入库 gravitl-netmaker-c68064e7-54697ba8-cc5eb04ca2-gha
- 2026-12-10 03:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 03:42:03 UTC+08:00 | published L/R 28/28 | builds 7/9 | unbuilt 67/92 | new unbuilt with source 37/83 | local free 200.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 03:42:03 UTC+08:00 | local 新入库 gravitl-netmaker-c68064e7-54697ba8-cc5eb04ca2-gha
- 2026-12-10 03:42:03 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 03:42:03 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 03:57:01 UTC+08:00 | published L/R 28/28 | builds 8/5 | unbuilt 62/91 | new unbuilt with source 32/82 | local free 206.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 03:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 03:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-10 04:12:01 UTC+08:00 | published L/R 28/28 | builds 5/9 | unbuilt 57/81 | new unbuilt with source 27/72 | local free 222.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(2)
- 2026-12-10 04:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 04:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 04:27:01 UTC+08:00 | published L/R 28/28 | builds 3/9 | unbuilt 59/77 | new unbuilt with source 29/65 | local free 206.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_daemon_down:cwci intake, remote_admission_failures(2)
- 2026-12-10 04:27:01 UTC+08:00 | local Local reset stale: missing_img:lgse/strata@cc2595df, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, missing_img:facebookincubator/muse-gadget-sdk@fe47541b, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 04:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 04:42:01 UTC+08:00 | published L/R 28/28 | builds 0/8 | unbuilt 59/73 | new unbuilt with source 29/61 | local free 220.0 GiB | eval containers 1 | alerts local_admission_failures(5), local_daemon_down:cwci intake, remote_admission_failures(2), local_low_build_concurrency(active=0,source_ready=29)
- 2026-12-10 04:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 04:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 04:57:01 UTC+08:00 | published L/R 28/28 | builds 0/9 | unbuilt 65/64 | new unbuilt with source 33/52 | local free 220.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_admission_failures(2), local_low_build_concurrency(active=0,source_ready=33)
- 2026-12-10 04:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:GetStream/Agents@4240baf5, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015, missing_img:narwhals-dev/narwhals@a20aff66
- 2026-12-10 04:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 05:12:01 UTC+08:00 | published L/R 28/28 | builds 0/9 | unbuilt 65/62 | new unbuilt with source 33/47 | local free 220.0 GiB | eval containers 0 | alerts local_admission_failures(3), local_low_build_concurrency(active=0,source_ready=33)
- 2026-12-10 05:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 05:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 05:27:01 UTC+08:00 | published L/R 28/28 | builds 0/9 | unbuilt 65/56 | new unbuilt with source 33/41 | local free 220.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_low_build_concurrency(active=0,source_ready=33)
- 2026-12-10 05:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 05:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 05:42:01 UTC+08:00 | published L/R 28/28 | builds 0/8 | unbuilt 66/52 | new unbuilt with source 33/37 | local free 220.0 GiB | eval containers 0 | alerts local_low_build_concurrency(active=0,source_ready=33)
- 2026-12-10 05:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 05:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 05:57:01 UTC+08:00 | published L/R 28/28 | builds 0/9 | unbuilt 66/51 | new unbuilt with source 33/35 | local free 220.0 GiB | eval containers 0 | alerts remote_admission_failures(3), local_low_build_concurrency(active=0,source_ready=33)
- 2026-12-10 05:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 05:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 06:12:01 UTC+08:00 | published L/R 28/28 | builds 0/6 | unbuilt 74/52 | new unbuilt with source 36/35 | local free 220.0 GiB | eval containers 0 | alerts remote_admission_failures(4), local_low_build_concurrency(active=0,source_ready=36)
- 2026-12-10 06:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 06:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 06:27:01 UTC+08:00 | published L/R 28/28 | builds 12/9 | unbuilt 111/136 | new unbuilt with source 79/41 | local free 209.0 GiB | eval containers 0 | alerts remote_admission_failures(4)
- 2026-12-10 06:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 06:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 06:42:01 UTC+08:00 | published L/R 28/28 | builds 11/7 | unbuilt 109/135 | new unbuilt with source 77/41 | local free 176.0 GiB | eval containers 0 | alerts remote_admission_failures(4)
- 2026-12-10 06:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb

- 2026-12-10 06:57:01 UTC+08:00 | published L/R 28/28 | builds 10/4 | unbuilt 102/134 | new unbuilt with source 70/40 | local free 187.0 GiB | eval containers 0 | alerts remote_admission_failures(1)
- 2026-12-10 06:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 06:57:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 07:12:01 UTC+08:00 | published L/R 28/28 | builds 12/2 | unbuilt 100/135 | new unbuilt with source 68/40 | local free 173.0 GiB | eval containers 0 | alerts none
- 2026-12-10 07:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 07:12:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 07:27:01 UTC+08:00 | published L/R 28/28 | builds 9/1 | unbuilt 93/136 | new unbuilt with source 61/40 | local free 193.0 GiB | eval containers 0 | alerts remote_low_build_concurrency(active=1,source_ready=40)
- 2026-12-10 07:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 07:27:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 07:42:01 UTC+08:00 | published L/R 28/28 | builds 8/2 | unbuilt 89/137 | new unbuilt with source 57/40 | local free 180.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 07:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 07:42:01 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 07:57:01 UTC+08:00 | published L/R 28/28 | builds 7/8 | unbuilt 87/123 | new unbuilt with source 55/42 | local free 190.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 07:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, missing_img:Noelo-Lab/kuna@43d25712, legacy:Lumiwealth/lumibot@04460166, missing_img:vercel-labs/ui@c4046cdd, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 07:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 08:12:01 UTC+08:00 | published L/R 28/28 | builds 7/9 | unbuilt 80/118 | new unbuilt with source 48/96 | local free 188.0 GiB | eval containers 0 | alerts local_admission_failures(2)
- 2026-12-10 08:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 08:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb

- 2026-12-10 08:27:01 UTC+08:00 | published L/R 28/28 | builds 7/9 | unbuilt 77/110 | new unbuilt with source 45/102 | local free 186.0 GiB | eval containers 0 | alerts local_admission_failures(2)
- 2026-12-10 08:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:vercel-labs/ui@c4046cdd, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 08:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c

- 2026-12-10 08:42:01 UTC+08:00 | published L/R 28/28 | builds 6/8 | unbuilt 74/108 | new unbuilt with source 42/100 | local free 181.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1)
- 2026-12-10 08:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 08:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c

- 2026-12-10 08:57:04 UTC+08:00 | published L/R 28/28 | builds 6/5 | unbuilt 72/106 | new unbuilt with source 40/98 | local free 178.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(1)
- 2026-12-10 08:57:04 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, missing_img:Paca-AI/paca@c5ce7b00, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015, missing_img:WenyuChiou/awesome-agentic-ai-zh@74fbfc5d
- 2026-12-10 08:57:04 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c

- 2026-12-10 09:12:01 UTC+08:00 | published L/R 28/28 | builds 6/1 | unbuilt 72/106 | new unbuilt with source 40/98 | local free 178.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(3), remote_low_build_concurrency(active=1,source_ready=98)
- 2026-12-10 09:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015

- 2026-12-10 09:27:01 UTC+08:00 | published L/R 29/28 | builds 4/0 | unbuilt 69/107 | new unbuilt with source 37/99 | local free 172.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_daemon_down:cwci image-build, remote_admission_failures(3), git_head_mismatch:local=8266d61 vs remote=f59461c, remote_low_build_concurrency(active=0,source_ready=99)
- 2026-12-10 09:27:01 UTC+08:00 | local 新入库 modelengine-group-nexent-8b81661a-61c392d7-e959f4430c-gha
- 2026-12-10 09:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015

- 2026-12-10 09:42:01 UTC+08:00 | published L/R 29/28 | builds 1/0 | unbuilt 70/109 | new unbuilt with source 37/100 | local free 179.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_daemon_down:cwci image-build, remote_admission_failures(2), git_head_mismatch:local=8266d61 vs remote=f59461c, local_low_build_concurrency(active=1,source_ready=37), remote_low_build_concurrency(active=0,source_ready=100)
- 2026-12-10 09:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015

- 2026-12-10 09:57:01 UTC+08:00 | published L/R 29/28 | builds 1/0 | unbuilt 70/109 | new unbuilt with source 37/101 | local free 179.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_daemon_down:cwci image-build, remote_admission_failures(2), git_head_mismatch:local=8266d61 vs remote=f59461c, local_low_build_concurrency(active=1,source_ready=37), remote_low_build_concurrency(active=0,source_ready=101)
- 2026-12-10 09:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015

- 2026-12-10 10:12:01 UTC+08:00 | published L/R 30/30 | builds 12/7 | unbuilt 59/110 | new unbuilt with source 51/101 | local free 163.0 GiB | eval containers 4 | alerts local_admission_failures(1)
- 2026-12-10 10:12:01 UTC+08:00 | local 新入库 openfrontio-openfrontio-156cb083-17a46b1b-6ca0ed2d89-gha
- 2026-12-10 10:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 10:12:01 UTC+08:00 | remote 新入库 modelengine-group-nexent-8b81661a-61c392d7-e959f4430c-gha
- 2026-12-10 10:12:01 UTC+08:00 | remote 新入库 openfrontio-openfrontio-156cb083-17a46b1b-6ca0ed2d89-gha
- 2026-12-10 10:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb

- 2026-12-10 10:27:03 UTC+08:00 | published L/R 30/30 | builds 12/7 | unbuilt 54/102 | new unbuilt with source 46/94 | local free 150.0 GiB | eval containers 2 | alerts local_admission_failures(1)
- 2026-12-10 10:27:03 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 10:27:03 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb

- 2026-12-10 10:42:01 UTC+08:00 | published L/R 30/30 | builds 9/6 | unbuilt 53/97 | new unbuilt with source 45/89 | local free 144.0 GiB | eval containers 2 | alerts remote_admission_failures(1)
- 2026-12-10 10:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb

- 2026-12-10 10:57:01 UTC+08:00 | published L/R 30/30 | builds 10/7 | unbuilt 47/90 | new unbuilt with source 39/82 | local free 158.0 GiB | eval containers 1 | alerts remote_admission_failures(1), unaudited_glm53_zeros(1): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf
- 2026-12-10 10:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 10:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 11:12:01 UTC+08:00 | published L/R 30/30 | builds 3/9 | unbuilt 46/86 | new unbuilt with source 38/78 | local free 164.0 GiB | eval containers 2 | alerts remote_admission_failures(1), unaudited_glm53_zeros(1): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf
- 2026-12-10 11:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 11:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb, legacy:blogminhquy/javis-os@2b59b107

- 2026-12-10 11:27:01 UTC+08:00 | published L/R 30/30 | builds 15/10 | unbuilt 63/141 | new unbuilt with source 51/114 | local free 151.0 GiB | eval containers 2 | alerts remote_admission_failures(1), unaudited_glm53_zeros(1): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf
- 2026-12-10 11:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 11:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:TanStack/db@183987fb

- 2026-12-10 11:42:01 UTC+08:00 | published L/R 30/30 | builds 15/14 | unbuilt 62/134 | new unbuilt with source 51/117 | local free 131.0 GiB | eval containers 11 | alerts remote_admission_failures(1), unaudited_glm53_zeros(1): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf
- 2026-12-10 11:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd

- 2026-12-10 11:57:01 UTC+08:00 | published L/R 30/30 | builds 15/14 | unbuilt 53/133 | new unbuilt with source 43/121 | local free 130.0 GiB | eval containers 3 | alerts remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79

- 2026-12-10 12:12:01 UTC+08:00 | published L/R 30/None | builds 13/None | unbuilt 55/None | new unbuilt with source 45/None | local free 126.0 GiB | eval containers 0 | alerts remote_ssh_exception
- 2026-12-10 12:12:01 UTC+08:00 | local Local reset stale: missing_img:vercel-labs/ui@c4046cdd

- 2026-12-10 12:27:01 UTC+08:00 | published L/R 30/30 | builds 12/15 | unbuilt 62/136 | new unbuilt with source 52/126 | local free 97.0 GiB | eval containers 6 | alerts remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79
- 2026-12-10 12:27:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-10 12:27:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-10 12:27:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 12:42:01 UTC+08:00 | published L/R 30/None | builds 7/None | unbuilt 60/None | new unbuilt with source 50/None | local free 116.0 GiB | eval containers 0 | alerts remote_ssh_exception

- 2026-12-10 12:57:01 UTC+08:00 | published L/R 30/30 | builds 9/11 | unbuilt 57/129 | new unbuilt with source 47/119 | local free 147.0 GiB | eval containers 0 | alerts unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 12:57:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-10 12:57:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-10 12:57:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 12:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 13:12:01 UTC+08:00 | published L/R 30/30 | builds 9/11 | unbuilt 59/128 | new unbuilt with source 49/117 | local free 149.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 13:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 13:27:01 UTC+08:00 | published L/R 30/30 | builds 12/10 | unbuilt 58/129 | new unbuilt with source 48/116 | local free 159.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, remote_admission_failures(1), unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 13:27:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 13:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 13:42:01 UTC+08:00 | published L/R 30/30 | builds 12/8 | unbuilt 58/130 | new unbuilt with source 48/120 | local free 192.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, remote_admission_failures(1), unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 13:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 13:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 13:57:01 UTC+08:00 | published L/R 31/31 | builds 13/10 | unbuilt 61/130 | new unbuilt with source 51/120 | local free 225.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 13:57:01 UTC+08:00 | local 新入库 gravitl-netmaker-221fb5dc-b18c1be4-3370fec48e-gha
- 2026-12-10 13:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 13:57:01 UTC+08:00 | remote 新入库 gravitl-netmaker-221fb5dc-b18c1be4-3370fec48e-gha
- 2026-12-10 13:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 14:12:01 UTC+08:00 | published L/R 31/31 | builds 12/10 | unbuilt 60/129 | new unbuilt with source 50/119 | local free 207.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, unaudited_glm53_zeros(3): runs_nolog/openfrontio-openfrontio-156cb083__r2yExJf, runs_wfonly/openfrontio-openfrontio-156cb083__Pep9n79, runs_offline_log/openfrontio-openfrontio-156cb083__geFePtj
- 2026-12-10 14:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 14:27:01 UTC+08:00 | published L/R 31/None | builds 12/None | unbuilt 59/None | new unbuilt with source 49/None | local free 153.0 GiB | eval containers 0 | alerts local_daemon_down:cwci gc, remote_ssh_exception

- 2026-12-10 14:42:01 UTC+08:00 | published L/R 31/31 | builds 12/10 | unbuilt 60/128 | new unbuilt with source 50/118 | local free 141.0 GiB | eval containers 1 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, remote_admission_failures(1)
- 2026-12-10 14:42:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-10 14:42:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-10 14:42:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 14:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 14:57:01 UTC+08:00 | published L/R 31/31 | builds 12/5 | unbuilt 60/128 | new unbuilt with source 50/118 | local free 195.0 GiB | eval containers 2 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc
- 2026-12-10 14:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 14:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 15:12:02 UTC+08:00 | published L/R 31/31 | builds 12/10 | unbuilt 61/128 | new unbuilt with source 51/118 | local free 165.0 GiB | eval containers 2 | alerts local_daemon_down:cwci gc, remote_daemon_down:cwci gc, remote_admission_failures(1)
- 2026-12-10 15:12:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:luminal-ai/luminal@0797d929, legacy:Lumiwealth/lumibot@0f618015, legacy:luminal-ai/luminal@362ad4e7
- 2026-12-10 15:12:02 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 15:27:04 UTC+08:00 | published L/R 31/31 | builds 10/7 | unbuilt 58/128 | new unbuilt with source 48/118 | local free 140.0 GiB | eval containers 3 | alerts none
- 2026-12-10 15:27:04 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 15:27:04 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 15:42:01 UTC+08:00 | published L/R 31/31 | builds 12/10 | unbuilt 58/129 | new unbuilt with source 48/119 | local free 121.0 GiB | eval containers 4 | alerts none
- 2026-12-10 15:42:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 15:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08

- 2026-12-10 15:57:01 UTC+08:00 | published L/R 31/None | builds 10/None | unbuilt 58/None | new unbuilt with source 48/None | local free 113.0 GiB | eval containers 0 | alerts remote_ssh_exception
- 2026-12-10 15:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:Lumiwealth/lumibot@04460166, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015

- 2026-12-10 16:12:01 UTC+08:00 | published L/R 31/None | builds 10/None | unbuilt 58/None | new unbuilt with source 48/None | local free 93.0 GiB | eval containers 0 | alerts remote_ssh_exception

- 2026-12-10 16:27:01 UTC+08:00 | published L/R 31/31 | builds 6/10 | unbuilt 61/135 | new unbuilt with source 51/125 | local free 96.0 GiB | eval containers 0 | alerts none
- 2026-12-10 16:27:01 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-10 16:27:01 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-10 16:27:01 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-10 16:27:01 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0

- 2026-12-10 16:42:01 UTC+08:00 | published L/R 31/31 | builds 4/5 | unbuilt 62/133 | new unbuilt with source 52/123 | local free 87.0 GiB | eval containers 0 | alerts remote_admission_failures(1)

- 2026-12-10 16:57:01 UTC+08:00 | published L/R 31/31 | builds 6/10 | unbuilt 62/132 | new unbuilt with source 52/122 | local free 71.0 GiB | eval containers 0 | alerts remote_admission_failures(1)
- 2026-12-10 16:57:01 UTC+08:00 | local Local cleanup: stopped cwci-rec removed=0, free=71.0G

- 2026-12-10 17:12:01 UTC+08:00 | published L/R 32/32 | builds 8/10 | unbuilt 64/132 | new unbuilt with source 54/122 | local free 84.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 17:12:01 UTC+08:00 | local 新入库 langbot-app-langbot-6981b664-a4f89cf2-5f1ca71dfc-gha
- 2026-12-10 17:12:01 UTC+08:00 | local Local reset stale: missing_img:pydantic/monty@46d009bb
- 2026-12-10 17:12:01 UTC+08:00 | remote 新入库 langbot-app-langbot-6981b664-a4f89cf2-5f1ca71dfc-gha

- 2026-12-10 17:27:01 UTC+08:00 | published L/R 32/32 | builds 8/10 | unbuilt 65/132 | new unbuilt with source 55/122 | local free 82.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1)

- 2026-12-10 17:42:01 UTC+08:00 | published L/R 33/33 | builds 10/10 | unbuilt 67/132 | new unbuilt with source 57/122 | local free 239.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-10 17:42:01 UTC+08:00 | local 新入库 langbot-app-langbot-2e44d882-461a5316-825a37fe72-gha
- 2026-12-10 17:42:01 UTC+08:00 | local Local reset stale: legacy:luminal-ai/luminal@0797d929, legacy:luminal-ai/luminal@362ad4e7
- 2026-12-10 17:42:01 UTC+08:00 | remote 新入库 langbot-app-langbot-2e44d882-461a5316-825a37fe72-gha

- 2026-12-10 17:57:01 UTC+08:00 | published L/R 33/33 | builds 10/10 | unbuilt 70/132 | new unbuilt with source 60/122 | local free 241.0 GiB | eval containers 2 | alerts local_admission_failures(1), remote_admission_failures(1)

- 2026-12-10 18:12:01 UTC+08:00 | published L/R 33/33 | builds 3/10 | unbuilt 71/133 | new unbuilt with source 60/123 | local free 257.0 GiB | eval containers 2 | alerts remote_admission_failures(1), unaudited_glm53_zeros(1): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z

- 2026-12-10 18:27:01 UTC+08:00 | published L/R 33/33 | builds 10/10 | unbuilt 101/133 | new unbuilt with source 84/123 | local free 316.0 GiB | eval containers 0 | alerts local_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc

- 2026-12-10 18:42:01 UTC+08:00 | published L/R 33/34 | builds 10/10 | unbuilt 101/148 | new unbuilt with source 91/132 | local free 349.0 GiB | eval containers 0 | alerts local_admission_failures(2), git_head_mismatch:local=f8e6486 vs remote=9605f01, unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 18:42:01 UTC+08:00 | remote 新入库 cherryhq-cherry-studio-6dbd1456-59b35234-ac46a96acf-gha

- 2026-12-10 18:57:01 UTC+08:00 | published L/R 34/34 | builds 10/10 | unbuilt 100/148 | new unbuilt with source 90/132 | local free 403.0 GiB | eval containers 2 | alerts local_admission_failures(2), remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 18:57:01 UTC+08:00 | local 新入库 cherryhq-cherry-studio-6dbd1456-59b35234-ac46a96acf-gha

- 2026-12-10 19:12:01 UTC+08:00 | published L/R 34/34 | builds 10/10 | unbuilt 100/149 | new unbuilt with source 90/132 | local free 463.0 GiB | eval containers 2 | alerts local_admission_failures(1), remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc

- 2026-12-10 19:27:01 UTC+08:00 | published L/R 35/35 | builds 10/10 | unbuilt 89/143 | new unbuilt with source 79/126 | local free 487.0 GiB | eval containers 2 | alerts remote_admission_failures(2), git_head_mismatch:local=1776c9b vs remote=7aea022, unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 19:27:01 UTC+08:00 | local 新入库 langbot-app-langbot-b264d46d-e77acfa3-bc724a2b7c-gha
- 2026-12-10 19:27:01 UTC+08:00 | remote 新入库 langbot-app-langbot-b264d46d-e77acfa3-bc724a2b7c-gha.staging

- 2026-12-10 19:42:01 UTC+08:00 | published L/R 35/35 | builds 12/10 | unbuilt 90/132 | new unbuilt with source 80/115 | local free 527.0 GiB | eval containers 4 | alerts remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 19:42:01 UTC+08:00 | local Local reset stale: missing_img:pydantic/monty@97a6c901
- 2026-12-10 19:42:01 UTC+08:00 | remote 新入库 langbot-app-langbot-b264d46d-e77acfa3-bc724a2b7c-gha
- 2026-12-10 19:42:01 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 19:57:01 UTC+08:00 | published L/R 35/35 | builds 12/10 | unbuilt 55/130 | new unbuilt with source 46/113 | local free 521.0 GiB | eval containers 4 | alerts remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 19:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 19:57:01 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 20:12:01 UTC+08:00 | published L/R 35/35 | builds 12/10 | unbuilt 55/60 | new unbuilt with source 46/44 | local free 530.0 GiB | eval containers 2 | alerts unaudited_glm53_zeros(2): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc
- 2026-12-10 20:12:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 20:12:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-10 20:27:00 UTC+08:00 | published L/R 36/36 | builds 12/10 | unbuilt 82/73 | new unbuilt with source 72/57 | local free 529.0 GiB | eval containers 2 | alerts unaudited_glm53_zeros(3): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk
- 2026-12-10 20:27:00 UTC+08:00 | local 新入库 langbot-app-langbot-467a7215-1df36a3b-5c951fd7c1-gha
- 2026-12-10 20:27:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 20:27:00 UTC+08:00 | remote 新入库 langbot-app-langbot-467a7215-1df36a3b-5c951fd7c1-gha
- 2026-12-10 20:27:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-10 20:42:00 UTC+08:00 | published L/R 36/36 | builds 12/10 | unbuilt 82/132 | new unbuilt with source 72/112 | local free 523.0 GiB | eval containers 0 | alerts local_admission_failures(1), local_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 20:42:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 20:42:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 20:57:00 UTC+08:00 | published L/R 36/36 | builds 12/10 | unbuilt 82/131 | new unbuilt with source 72/112 | local free 530.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, remote_admission_failures(2), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 20:57:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 20:57:00 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 21:12:00 UTC+08:00 | published L/R 36/36 | builds 12/10 | unbuilt 83/148 | new unbuilt with source 73/115 | local free 521.0 GiB | eval containers 1 | alerts local_admission_failures(2), local_daemon_down:cwci scan, remote_admission_failures(5), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 21:12:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 21:12:00 UTC+08:00 | remote Remote reset stale: legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@38a09c69, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 21:27:00 UTC+08:00 | published L/R 36/36 | builds 12/10 | unbuilt 83/150 | new unbuilt with source 73/115 | local free 540.0 GiB | eval containers 0 | alerts local_admission_failures(2), local_daemon_down:cwci scan, remote_admission_failures(5), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 21:27:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 21:27:00 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 21:42:00 UTC+08:00 | published L/R 36/36 | builds 14/13 | unbuilt 71/140 | new unbuilt with source 61/105 | local free 519.0 GiB | eval containers 2 | alerts local_admission_failures(1), remote_admission_failures(4), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 21:42:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 21:42:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 21:57:01 UTC+08:00 | published L/R 36/36 | builds 13/10 | unbuilt 71/141 | new unbuilt with source 61/106 | local free 479.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(3), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 21:57:01 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 21:57:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 22:12:00 UTC+08:00 | published L/R 36/36 | builds 6/10 | unbuilt 72/143 | new unbuilt with source 62/105 | local free 501.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(2), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 22:12:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 22:12:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 22:27:00 UTC+08:00 | published L/R 36/36 | builds 12/9 | unbuilt 157/145 | new unbuilt with source 111/105 | local free 506.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 22:27:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@61c3931f, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 22:27:00 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 22:42:00 UTC+08:00 | published L/R 36/36 | builds 22/12 | unbuilt 156/247 | new unbuilt with source 136/129 | local free 488.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 22:42:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@61c3931f, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed
- 2026-12-10 22:42:00 UTC+08:00 | remote Remote reset stale: legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 22:57:00 UTC+08:00 | published L/R 36/36 | builds 14/12 | unbuilt 147/246 | new unbuilt with source 127/127 | local free 485.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 22:57:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@61c3931f, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 22:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 23:12:02 UTC+08:00 | published L/R 37/37 | builds 19/12 | unbuilt 141/246 | new unbuilt with source 121/127 | local free 482.0 GiB | eval containers 0 | alerts local_admission_failures(4), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 23:12:02 UTC+08:00 | local 新入库 community-shaders-skyrim-community-shaders-c52f0035-96f32d4f-09232aa3e9-gha
- 2026-12-10 23:12:02 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@61c3931f, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 23:12:02 UTC+08:00 | remote 新入库 community-shaders-skyrim-community-shaders-c52f0035-96f32d4f-09232aa3e9-gha
- 2026-12-10 23:12:02 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 23:27:00 UTC+08:00 | published L/R 39/38 | builds 20/5 | unbuilt 141/246 | new unbuilt with source 121/127 | local free 483.0 GiB | eval containers 2 | alerts local_admission_failures(1), git_head_mismatch:local=f9202de vs remote=6715c9b, unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 23:27:00 UTC+08:00 | local 新入库 community-shaders-skyrim-community-shaders-9d6e14d1-0232a2ac-092e9bf1f5-gha
- 2026-12-10 23:27:00 UTC+08:00 | local 新入库 nats-io-nats-server-03ec3e85-f8659e9d-eedc52772b-gha
- 2026-12-10 23:27:00 UTC+08:00 | local Local reset stale: legacy:Lumiwealth/lumibot@61c3931f, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 23:27:00 UTC+08:00 | remote 新入库 community-shaders-skyrim-community-shaders-9d6e14d1-0232a2ac-092e9bf1f5-gha
- 2026-12-10 23:27:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 23:42:00 UTC+08:00 | published L/R 39/39 | builds 14/9 | unbuilt 117/224 | new unbuilt with source 94/104 | local free 475.0 GiB | eval containers 2 | alerts local_admission_failures(2), remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 23:42:00 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | building | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-10 23:42:00 UTC+08:00 | local Local reset stale: legacy:langbot-app/LangBot@1a5a3cd8, legacy:Lumiwealth/lumibot@61c3931f, legacy:hatchet-dev/hatchet@09604a06, legacy:go-gitea/gitea@1454a715, legacy:zeronsh/zeron@06f2e327, legacy:yaklang/yakit@c4041104, legacy:Lumiwealth/lumibot@67550519, legacy:Lumiwealth/lumibot@cdb1f50f, legacy:yyjeqhc/webcodex@aa697a46, legacy:alloy-rs/alloy@2c594456, legacy:BytePioneer-AI/codex-host@a821714e, legacy:ai-dynamo/dynamo@aad28bed, legacy:Lumiwealth/lumibot@0f618015
- 2026-12-10 23:42:00 UTC+08:00 | remote 新入库 nats-io-nats-server-03ec3e85-f8659e9d-eedc52772b-gha
- 2026-12-10 23:42:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@f70b0f08, legacy:pola-rs/polars@51b9cb06, legacy:pola-rs/polars@b8bacd1c, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-10 23:57:00 UTC+08:00 | published L/R 39/39 | builds 15/6 | unbuilt 135/225 | new unbuilt with source 101/104 | local free 461.0 GiB | eval containers 2 | alerts local_admission_failures(1), remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-2e44d882-461__fSfj63z, runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-10 23:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 00:12:00 UTC+08:00 | published L/R 39/39 | builds 10/10 | unbuilt 150/226 | new unbuilt with source 110/104 | local free 465.0 GiB | eval containers 3 | alerts local_admission_failures(2), remote_daemon_down:cwci publish-accepted, remote_admission_failures(1), unaudited_glm53_zeros(4): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_wfonly/langbot-app-langbot-2e44d882-461__TuXwNBc, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-11 00:12:00 UTC+08:00 | local langwatch/langwatch@3db2fb9c..fc986221 | filtered_out | repair=1 feasible=True | langwatch-langwatch-3db2fb9c-fc986221-913194ca81-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 00:12:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 00:27:01 UTC+08:00 | published L/R 39/39 | builds 5/2 | unbuilt 181/242 | new unbuilt with source 122/104 | local free 463.0 GiB | eval containers 4 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(4): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-11 00:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 00:42:00 UTC+08:00 | published L/R 39/39 | builds 8/0 | unbuilt 295/242 | new unbuilt with source 118/104 | local free 459.0 GiB | eval containers 4 | alerts local_admission_failures(2), remote_daemon_down:cwci scan, remote_daemon_down:cwci image-build, remote_admission_failures(1), unaudited_glm53_zeros(4): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, remote_low_build_concurrency(active=0,source_ready=104)

- 2026-12-11 00:57:00 UTC+08:00 | published L/R 39/39 | builds 3/7 | unbuilt 562/241 | new unbuilt with source 130/103 | local free 458.0 GiB | eval containers 5 | alerts local_admission_failures(2), remote_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(4): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ
- 2026-12-11 00:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 01:12:00 UTC+08:00 | published L/R 39/39 | builds 8/7 | unbuilt 567/241 | new unbuilt with source 165/103 | local free 456.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 01:12:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 01:27:01 UTC+08:00 | published L/R 39/39 | builds 9/5 | unbuilt 566/240 | new unbuilt with source 171/102 | local free 439.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 01:27:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 01:42:00 UTC+08:00 | published L/R 39/39 | builds 8/4 | unbuilt 572/240 | new unbuilt with source 183/102 | local free 436.0 GiB | eval containers 0 | alerts remote_daemon_down:cwci scan, remote_admission_failures(2), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 01:42:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 01:57:00 UTC+08:00 | published L/R 39/39 | builds 11/0 | unbuilt 569/240 | new unbuilt with source 182/101 | local free 445.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, remote_admission_failures(3), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH, remote_low_build_concurrency(active=0,source_ready=101)
- 2026-12-11 01:57:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 01:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 02:12:03 UTC+08:00 | published L/R 39/39 | builds 10/0 | unbuilt 740/240 | new unbuilt with source 269/102 | local free 425.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_daemon_down:cwci scan, remote_admission_failures(6), unaudited_glm53_zeros(5): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/cherryhq-cherry-studio-6dbd1456__y6yuRUk, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH, remote_low_build_concurrency(active=0,source_ready=102)
- 2026-12-11 02:12:03 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 02:12:03 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 02:27:00 UTC+08:00 | published L/R 39/39 | builds 17/0 | unbuilt 733/240 | new unbuilt with source 384/102 | local free 399.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_daemon_down:cwci scan, remote_admission_failures(6), unaudited_glm53_zeros(4): runs_nolog/langbot-app-langbot-467a7215-1df__ieDVncG, runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/langbot-app-langbot-467a7215-1df__Kmp2vJZ, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH, remote_low_build_concurrency(active=0,source_ready=102)
- 2026-12-11 02:27:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 02:27:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 02:42:00 UTC+08:00 | published L/R 39/39 | builds 19/2 | unbuilt 714/234 | new unbuilt with source 526/128 | local free 385.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_daemon_down:cwci scan, remote_admission_failures(5), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 02:42:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 02:42:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 02:57:00 UTC+08:00 | published L/R 39/39 | builds 13/4 | unbuilt 707/226 | new unbuilt with source 623/143 | local free 370.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, remote_admission_failures(4), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 02:57:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 02:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 03:12:00 UTC+08:00 | published L/R 39/39 | builds 12/7 | unbuilt 711/223 | new unbuilt with source 627/209 | local free 365.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_daemon_down:cwci scan, unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 03:12:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 03:12:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 03:27:00 UTC+08:00 | published L/R 39/39 | builds 12/8 | unbuilt 721/220 | new unbuilt with source 637/210 | local free 337.0 GiB | eval containers 0 | alerts remote_daemon_down:cwci scan, unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 03:27:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 03:27:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 03:42:01 UTC+08:00 | published L/R 39/39 | builds 10/6 | unbuilt 731/218 | new unbuilt with source 647/207 | local free 334.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_daemon_down:cwci scan, unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 03:42:01 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 03:42:01 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 03:57:00 UTC+08:00 | published L/R 39/39 | builds 9/8 | unbuilt 726/217 | new unbuilt with source 642/207 | local free 348.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_daemon_down:cwci scan, remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 03:57:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:TanStack/db@183987fb
- 2026-12-11 03:57:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 04:12:00 UTC+08:00 | published L/R 39/39 | builds 6/7 | unbuilt 718/213 | new unbuilt with source 634/203 | local free 354.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_daemon_down:cwci scan, remote_admission_failures(3), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 04:12:00 UTC+08:00 | local Local reset stale: legacy:qdrant/qdrant@79380b68, legacy:pola-rs/polars@0a8b73cd, legacy:pola-rs/polars@f70b0f08, legacy:qdrant/qdrant@1cce9ff1, legacy:pola-rs/polars@51b9cb06, legacy:vimeo/psalm@5f5e4237, legacy:TanStack/db@183987fb
- 2026-12-11 04:12:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 04:27:00 UTC+08:00 | published L/R 39/39 | builds 8/3 | unbuilt 701/206 | new unbuilt with source 617/195 | local free 334.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_daemon_down:cwci scan, remote_admission_failures(3), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 04:27:00 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237, legacy:TanStack/db@183987fb
- 2026-12-11 04:27:00 UTC+08:00 | remote Remote reset stale: legacy:pola-rs/polars@b8bacd1c

- 2026-12-11 04:42:00 UTC+08:00 | published L/R 39/39 | builds 13/6 | unbuilt 698/206 | new unbuilt with source 614/196 | local free 312.0 GiB | eval containers 0 | alerts remote_admission_failures(5), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 04:42:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 04:57:00 UTC+08:00 | published L/R 39/39 | builds 9/6 | unbuilt 696/206 | new unbuilt with source 612/196 | local free 317.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(4), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 04:57:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 05:12:00 UTC+08:00 | published L/R 39/39 | builds 10/7 | unbuilt 691/207 | new unbuilt with source 607/195 | local free 306.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(3), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 05:12:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 05:27:00 UTC+08:00 | published L/R 39/39 | builds 11/2 | unbuilt 707/210 | new unbuilt with source 619/200 | local free 303.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(4), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 05:27:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 05:27:00 UTC+08:00 | remote Remote reset stale: missing_img:qdrant/qdrant@38a09c69

- 2026-12-11 05:42:00 UTC+08:00 | published L/R 39/39 | builds 11/3 | unbuilt 708/208 | new unbuilt with source 623/198 | local free 281.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_admission_failures(2), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 05:42:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 05:57:00 UTC+08:00 | published L/R 39/39 | builds 11/3 | unbuilt 694/209 | new unbuilt with source 609/199 | local free 273.0 GiB | eval containers 0 | alerts local_admission_failures(2), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 05:57:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 06:12:00 UTC+08:00 | published L/R 39/39 | builds 11/3 | unbuilt 690/209 | new unbuilt with source 605/199 | local free 273.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1), unaudited_glm53_zeros(2): runs_nolog/nats-io-nats-server-03ec3e85-f86__mhhTmvG, runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 06:12:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 06:27:00 UTC+08:00 | published L/R 39/39 | builds 11/2 | unbuilt 693/209 | new unbuilt with source 605/199 | local free 269.0 GiB | eval containers 0 | alerts unaudited_glm53_zeros(1): runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 06:27:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 06:42:03 UTC+08:00 | published L/R 39/39 | builds 9/3 | unbuilt 691/206 | new unbuilt with source 607/196 | local free 264.0 GiB | eval containers 0 | alerts unaudited_glm53_zeros(1): runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH
- 2026-12-11 06:42:03 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 06:57:00 UTC+08:00 | published L/R 40/39 | builds 5/1 | unbuilt 692/209 | new unbuilt with source 608/199 | local free 273.0 GiB | eval containers 0 | alerts local_admission_failures(1), git_head_mismatch:local=7266d93 vs remote=e1d3bb3, unaudited_glm53_zeros(1): runs_wfonly/nats-io-nats-server-03ec3e85-f86__YrBLpPH, remote_low_build_concurrency(active=1,source_ready=199)
- 2026-12-11 06:57:00 UTC+08:00 | local 新入库 langbot-app-langbot-f3169586-6283d213-19ac901165-gha
- 2026-12-11 06:57:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 07:12:00 UTC+08:00 | published L/R 40/40 | builds 7/0 | unbuilt 693/211 | new unbuilt with source 609/201 | local free 285.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1), remote_low_build_concurrency(active=0,source_ready=201)
- 2026-12-11 07:12:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 07:12:00 UTC+08:00 | remote 新入库 langbot-app-langbot-f3169586-6283d213-19ac901165-gha

- 2026-12-11 07:27:00 UTC+08:00 | published L/R 40/40 | builds 6/8 | unbuilt 695/193 | new unbuilt with source 611/183 | local free 278.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-11 07:27:00 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb

- 2026-12-11 07:41:58 UTC+08:00 | published L/R 40/40 | builds 6/10 | unbuilt 701/192 | new unbuilt with source 617/182 | local free 244.0 GiB | eval containers 0 | alerts local_admission_failures(1)

- 2026-12-11 07:56:58 UTC+08:00 | published L/R 40/40 | builds 6/5 | unbuilt 702/191 | new unbuilt with source 618/181 | local free 257.0 GiB | eval containers 0 | alerts none

- 2026-12-11 08:11:58 UTC+08:00 | published L/R 40/40 | builds 4/9 | unbuilt 702/190 | new unbuilt with source 618/180 | local free 289.0 GiB | eval containers 0 | alerts none
- 2026-12-11 08:11:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237

- 2026-12-11 08:26:58 UTC+08:00 | published L/R 40/40 | builds 4/8 | unbuilt 690/190 | new unbuilt with source 606/180 | local free 282.0 GiB | eval containers 0 | alerts local_admission_failures(1)
- 2026-12-11 08:26:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237

- 2026-12-11 08:41:58 UTC+08:00 | published L/R 40/40 | builds 4/8 | unbuilt 687/189 | new unbuilt with source 603/179 | local free 284.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(1)

- 2026-12-11 08:57:00 UTC+08:00 | published L/R 40/40 | builds 4/5 | unbuilt 686/188 | new unbuilt with source 602/178 | local free 293.0 GiB | eval containers 2 | alerts none

- 2026-12-11 09:11:58 UTC+08:00 | published L/R 41/40 | builds 4/6 | unbuilt 684/189 | new unbuilt with source 600/179 | local free 274.0 GiB | eval containers 3 | alerts git_head_mismatch:local=044e418 vs remote=b61a67f
- 2026-12-11 09:11:58 UTC+08:00 | local 新入库 halo-dev-halo-eabd7bbf-a168a6ca-29ed6149d2-gha

- 2026-12-11 09:26:58 UTC+08:00 | published L/R 41/41 | builds 4/6 | unbuilt 690/190 | new unbuilt with source 605/180 | local free 266.0 GiB | eval containers 5 | alerts local_admission_failures(2)
- 2026-12-11 09:26:58 UTC+08:00 | remote 新入库 halo-dev-halo-eabd7bbf-a168a6ca-29ed6149d2-gha

- 2026-12-11 09:41:58 UTC+08:00 | published L/R 41/41 | builds 2/8 | unbuilt 706/186 | new unbuilt with source 622/176 | local free 284.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(2), unaudited_glm53_zeros(1): runs_nolog/halo-dev-halo-eabd7bbf-a168a6ca__zePJG3X
- 2026-12-11 09:41:58 UTC+08:00 | local Local reset stale: missing_img:mongodb-js/mongodb-mcp-server@d1f63cc3, missing_img:mavlink/mavros@597347da, missing_img:sandbox-quantum/switch@e54a1666, missing_img:meilisearch/meilisearch@b43e1697

- 2026-12-11 09:56:58 UTC+08:00 | published L/R 41/41 | builds 6/15 | unbuilt 698/188 | new unbuilt with source 613/178 | local free 284.0 GiB | eval containers 2 | alerts local_admission_failures(2), remote_admission_failures(2)
- 2026-12-11 09:56:58 UTC+08:00 | remote Remote reset stale: missing_img:qdrant/qdrant@38a09c69

- 2026-12-11 10:11:58 UTC+08:00 | published L/R 41/41 | builds 2/8 | unbuilt 700/186 | new unbuilt with source 614/176 | local free 311.0 GiB | eval containers 2 | alerts local_admission_failures(2), remote_admission_failures(1), git_head_mismatch:local=cd677d6 vs remote=8d90ad8
- 2026-12-11 10:11:58 UTC+08:00 | local Local reset stale: missing_img:openstatusHQ/openstatus@2c4ffbb0, missing_img:fosrl/pangolin@a4a6ee36, missing_img:qdrant/qdrant@1cce9ff1

- 2026-12-11 10:26:58 UTC+08:00 | published L/R 41/41 | builds 6/11 | unbuilt 689/186 | new unbuilt with source 605/176 | local free 295.0 GiB | eval containers 2 | alerts local_admission_failures(2)

- 2026-12-11 10:41:58 UTC+08:00 | published L/R 41/None | builds 4/None | unbuilt 691/None | new unbuilt with source 607/None | local free 302.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_ssh_exception

- 2026-12-11 10:56:59 UTC+08:00 | published L/R 41/41 | builds 6/9 | unbuilt 683/184 | new unbuilt with source 599/173 | local free 310.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_admission_failures(1)
- 2026-12-11 10:56:59 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 10:56:59 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 10:56:59 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 10:56:59 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0

- 2026-12-11 11:11:58 UTC+08:00 | published L/R 41/41 | builds 21/12 | unbuilt 648/174 | new unbuilt with source 563/163 | local free 290.0 GiB | eval containers 0 | alerts local_admission_failures(2)
- 2026-12-11 11:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 11:26:58 UTC+08:00 | published L/R 41/41 | builds 22/11 | unbuilt 648/174 | new unbuilt with source 563/163 | local free 290.0 GiB | eval containers 1 | alerts local_admission_failures(2)
- 2026-12-11 11:26:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 11:41:58 UTC+08:00 | published L/R 41/None | builds 16/None | unbuilt 677/None | new unbuilt with source 592/None | local free 272.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_ssh_exception

- 2026-12-11 11:56:58 UTC+08:00 | published L/R 41/41 | builds 18/22 | unbuilt 682/182 | new unbuilt with source 597/171 | local free 294.0 GiB | eval containers 18 | alerts remote_admission_failures(2), unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 11:56:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 11:56:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 11:56:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 11:56:58 UTC+08:00 | remote Remote reset stale: missing_img:qdrant/qdrant@43c68cf8, legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 12:11:58 UTC+08:00 | published L/R 41/41 | builds 18/15 | unbuilt 683/181 | new unbuilt with source 598/170 | local free 300.0 GiB | eval containers 4 | alerts local_admission_failures(3), remote_admission_failures(2), unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 12:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 12:26:58 UTC+08:00 | published L/R 41/41 | builds 12/10 | unbuilt 684/181 | new unbuilt with source 595/170 | local free 297.0 GiB | eval containers 4 | alerts local_admission_failures(3), remote_admission_failures(2), unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 12:26:58 UTC+08:00 | local Local reset stale: missing_img:mavlink/mavros@597347da, missing_img:qdrant/qdrant@79380b68, missing_img:qdrant/qdrant@1cce9ff1, missing_img:hummingbot/hummingbot@ce35e20e, missing_img:langbot-app/LangBot@50cbc3fa
- 2026-12-11 12:26:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 12:41:58 UTC+08:00 | published L/R 41/42 | builds 17/10 | unbuilt 683/181 | new unbuilt with source 598/170 | local free 298.0 GiB | eval containers 3 | alerts local_daemon_down:cwci intake, local_daemon_down:cwci eval, remote_daemon_down:cwci intake, remote_admission_failures(1), git_head_mismatch:local=47e6deb vs remote=92e4c14, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 12:41:58 UTC+08:00 | remote 新入库 pydantic-monty-e27653de-f6dca442-8c9cba9f28-gha
- 2026-12-11 12:41:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 12:56:58 UTC+08:00 | published L/R 42/42 | builds 8/9 | unbuilt 687/181 | new unbuilt with source 602/171 | local free 331.0 GiB | eval containers 0 | alerts remote_admission_failures(1), git_head_mismatch:local=a14982a vs remote=411a0fe, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 12:56:58 UTC+08:00 | local 新入库 pydantic-monty-e27653de-f6dca442-8c9cba9f28-gha
- 2026-12-11 12:56:58 UTC+08:00 | local Local reset stale: missing_img:langbot-app/LangBot@50cbc3fa
- 2026-12-11 12:56:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 13:11:58 UTC+08:00 | published L/R 42/42 | builds 26/12 | unbuilt 718/189 | new unbuilt with source 631/177 | local free 317.0 GiB | eval containers 0 | alerts remote_admission_failures(1), git_head_mismatch:local=fdfe091 vs remote=9c20709, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 13:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 13:26:58 UTC+08:00 | published L/R 42/42 | builds 23/27 | unbuilt 725/189 | new unbuilt with source 627/177 | local free 311.0 GiB | eval containers 0 | alerts git_head_mismatch:local=28435f1 vs remote=832a3f1, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 13:26:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 13:41:58 UTC+08:00 | published L/R 42/42 | builds 18/15 | unbuilt 722/189 | new unbuilt with source 622/177 | local free 310.0 GiB | eval containers 0 | alerts git_head_mismatch:local=28435f1 vs remote=832a3f1, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 13:41:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237
- 2026-12-11 13:41:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 13:56:58 UTC+08:00 | published L/R 42/None | builds 16/None | unbuilt 718/None | new unbuilt with source 620/None | local free 309.0 GiB | eval containers 0 | alerts remote_ssh_exception
- 2026-12-11 13:56:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237

- 2026-12-11 14:11:58 UTC+08:00 | published L/R 42/42 | builds 18/12 | unbuilt 713/189 | new unbuilt with source 617/177 | local free 300.0 GiB | eval containers 0 | alerts local_admission_failures(4), git_head_mismatch:local=44a188c vs remote=832a3f1, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 14:11:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237
- 2026-12-11 14:11:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 14:11:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 14:11:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 14:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 14:26:58 UTC+08:00 | published L/R 42/42 | builds 23/21 | unbuilt 712/189 | new unbuilt with source 616/177 | local free 280.0 GiB | eval containers 0 | alerts local_admission_failures(4), git_head_mismatch:local=eb2118f vs remote=70e5301, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 14:26:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237
- 2026-12-11 14:26:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 14:41:59 UTC+08:00 | published L/R 43/42 | builds 14/12 | unbuilt 709/186 | new unbuilt with source 613/174 | local free 295.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_admission_failures(1), git_head_mismatch:local=880324f vs remote=70e5301, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 14:41:59 UTC+08:00 | local 新入库 langbot-app-langbot-6a43b909-1ba1cc46-9046f7de2a-gha
- 2026-12-11 14:41:59 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 14:56:58 UTC+08:00 | published L/R 43/None | builds 15/None | unbuilt 718/None | new unbuilt with source 622/None | local free 281.0 GiB | eval containers 0 | alerts local_admission_failures(5), remote_ssh_exception

- 2026-12-11 15:11:58 UTC+08:00 | published L/R 43/43 | builds 13/12 | unbuilt 721/206 | new unbuilt with source 625/181 | local free 279.0 GiB | eval containers 0 | alerts local_admission_failures(1), remote_admission_failures(3), git_head_mismatch:local=996937c vs remote=62ec70e, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 15:11:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 15:11:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 15:11:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 15:26:59 UTC+08:00 | published L/R 43/None | builds 7/None | unbuilt 721/None | new unbuilt with source 625/None | local free 284.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_ssh_exception

- 2026-12-11 15:41:58 UTC+08:00 | published L/R 43/None | builds 4/None | unbuilt 721/None | new unbuilt with source 625/None | local free 284.0 GiB | eval containers 0 | alerts local_admission_failures(2), remote_ssh_exception

- 2026-12-11 15:56:58 UTC+08:00 | published L/R 43/43 | builds 8/5 | unbuilt 724/199 | new unbuilt with source 628/186 | local free 277.0 GiB | eval containers 6 | alerts local_admission_failures(3), remote_admission_failures(3), git_head_mismatch:local=996937c vs remote=62ec70e, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 15:56:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 15:56:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 15:56:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 15:56:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 16:11:58 UTC+08:00 | published L/R 43/43 | builds 8/9 | unbuilt 727/199 | new unbuilt with source 631/185 | local free 261.0 GiB | eval containers 6 | alerts local_admission_failures(3), remote_admission_failures(5), git_head_mismatch:local=996937c vs remote=62ec70e, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 16:11:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 16:26:58 UTC+08:00 | published L/R 43/None | builds 7/None | unbuilt 723/None | new unbuilt with source 627/None | local free 287.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_ssh_exception

- 2026-12-11 16:41:58 UTC+08:00 | published L/R 43/43 | builds 2/3 | unbuilt 309/197 | new unbuilt with source 252/184 | local free 297.0 GiB | eval containers 0 | alerts local_admission_failures(4), remote_admission_failures(7), git_head_mismatch:local=97d4027 vs remote=930890d, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 16:41:58 UTC+08:00 | local Local reset stale: legacy:TanStack/db@183987fb
- 2026-12-11 16:41:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 16:41:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 16:41:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 16:41:58 UTC+08:00 | remote Remote reset stale: legacy:TanStack/db@183987fb, legacy:dsx-ai-factory/nvke@7ff25b28

- 2026-12-11 16:56:58 UTC+08:00 | published L/R 43/43 | builds 2/2 | unbuilt 312/96 | new unbuilt with source 255/84 | local free 262.0 GiB | eval containers 6 | alerts local_admission_failures(6), remote_admission_failures(7), git_head_mismatch:local=97d4027 vs remote=930890d, unaudited_glm53_zeros(1): runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 16:56:58 UTC+08:00 | local Local reset stale: legacy:narwhals-dev/narwhals@4aaba8f0, legacy:TanStack/db@183987fb

- 2026-12-11 17:11:58 UTC+08:00 | published L/R 43/None | builds 9/None | unbuilt 341/None | new unbuilt with source 285/None | local free 244.0 GiB | eval containers 0 | alerts local_admission_failures(6), remote_ssh_exception
- 2026-12-11 17:11:58 UTC+08:00 | local Local reset stale: legacy:narwhals-dev/narwhals@4aaba8f0, legacy:TanStack/db@183987fb

- 2026-12-11 17:26:58 UTC+08:00 | published L/R 43/None | builds 26/None | unbuilt 326/None | new unbuilt with source 271/None | local free 236.0 GiB | eval containers 0 | alerts local_admission_failures(3), remote_ssh_exception
- 2026-12-11 17:26:58 UTC+08:00 | local Local reset stale: legacy:narwhals-dev/narwhals@4aaba8f0, legacy:vimeo/psalm@5f5e4237

- 2026-12-11 17:41:58 UTC+08:00 | published L/R 43/43 | builds 11/7 | unbuilt 310/110 | new unbuilt with source 254/98 | local free 226.0 GiB | eval containers 6 | alerts local_admission_failures(3), remote_admission_failures(5), git_head_mismatch:local=18284da vs remote=084067b, unaudited_glm53_zeros(2): runs_wfonly/pydantic-monty-e27653de-f6dca442__4KDFqyP, runs_offline_log/modelengine-group-nexent-8b81661__wka35sU
- 2026-12-11 17:41:58 UTC+08:00 | local Local reset stale: legacy:vimeo/psalm@5f5e4237, legacy:TanStack/db@183987fb
- 2026-12-11 17:41:58 UTC+08:00 | remote datamodel-code-generator/datamodel-code-generator@6a771276..8dd62b42 | filtered_out | repair=2 feasible=False | datamodel-code-generator-datamodel-code-generator-6a771276-8dd62b42-cd8b555bf0-gha nop_offline_env_error nop=0.0 oracle=None
- 2026-12-11 17:41:58 UTC+08:00 | remote ModernRelay/omnigraph@211eb2cd..0881e10b | filtered_out | repair=1 feasible=False | modernrelay-omnigraph-211eb2cd-0881e10b-f95e9169d6-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..f6ee69c2 | filtered_out | repair=1 feasible=True | cpamp-hq-cpamp-4df09d8e-f6ee69c2-e272004608-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote cpamp-hq/cpamp@4df09d8e..43f0086b | filtered_out | repair=2 feasible=False | cpamp-hq-cpamp-4df09d8e-43f0086b-48dc83a928-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote lance-format/lance@2e0573e0..fdddb34e | filtered_out | repair=0 feasible=True | lance-format-lance-2e0573e0-fdddb34e-54f25383ad-gha historical_diagnostic_mismatch nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote dapr/dapr@bc39ba1f..3823a466 | filtered_out | repair=2 feasible=False | dapr-dapr-bc39ba1f-3823a466-257f03acb0-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote rilldata/rill@c93d4e19..2e5162e0 | filtered_out | repair=1 feasible=False | rilldata-rill-c93d4e19-2e5162e0-5e1af37aa3-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote aklivity/zilla@892ec134..1def1f38 | filtered_out | repair=1 feasible=False | aklivity-zilla-892ec134-1def1f38-3bf12d8deb-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote MemTensor/memmy-agent@63b5fabb..473a19b1 | filtered_out | repair=1 feasible=False | memtensor-memmy-agent-63b5fabb-473a19b1-b0203bb5b6-gha nop_zero_jobs_executed nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote dagucloud/dagu@f8a2a321..6889691b | image_ready | repair=1 feasible=True | dagucloud-dagu-f8a2a321-6889691b-7baa21d933-gha accepted nop=0.0 oracle=1.0
- 2026-12-11 17:41:58 UTC+08:00 | remote inngest/inngest-js@ca4dc1f0..d16b49e9 | filtered_out | repair=2 feasible=False | inngest-inngest-js-ca4dc1f0-d16b49e9-0f53106630-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote inngest/inngest-js@17c8180b..9b0126e1 | filtered_out | repair=2 feasible=False | inngest-inngest-js-17c8180b-9b0126e1-6b22ce53d0-gha nop_offline_env_error nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote agentscope-ai/AgentTeams@4e829062..6ee1d442 | filtered_out | repair=1 feasible=False | agentscope-ai-agentteams-4e829062-6ee1d442-fdaa7cf86c-gha oracle_unexpected_reward nop=0.0 oracle=0.0
- 2026-12-11 17:41:58 UTC+08:00 | remote Fei-Craft/DS-Bot@ac3c2fe8..6607882a | filtered_out | repair=None feasible=None | fei-craft-ds-bot-ac3c2fe8-6607882a-9823c5c6cf-gha nop_offline_env_error nop=0.0 oracle=0.0

## 2026-12-13 19:17 CST 起：第 26 题终验、候选供给与验收回执修复

- 双机分别实数统计 harbor_tasks/*/task.toml，均为 56。3x-ui 的远端三个 verifier/gha_verdict.json 均为 PASS、reward=1.0：nolog 于 12 月 9 日结束（47 步），wfonly 与 offline_log 均于 12 月 11 日结束。该题的三项成绩为 1/1/1。
- 19:17 初始快照：本地构建 1/4，远端 2/2，Gate C 双机均放行。原始 build_ready 为 551/505，尚无构建状态但有 sources_ready 的为 167/85，pending_causal_review 均为 0。本地 32 份未建候选处于 source_error。已成镜像且最新回执为三类可修故障、尚无当前指纹方案的候选有 4/15 份，此数尚未按 model-build 分片筛选。复核前的 v976 快速构建池还受运行分片和重型槽位上限约束；巡检期间主线另有 0716c11 更新快慢分类及已备源码调度。按现场配置执行。
- 19:17–19:23 取样，滚动 24 小时内按实际 admission.json 文件去重：本地 21 份，accepted 4、nop_offline_env_error 4、oracle_unexpected_reward 9、其余 4；远端 74 份，分别为 4、5、37、28。每端的 accepted 是验收次数，跨机不据此累加发布数。原始远端目录数会将 4 个 accepted 计成 6 个。
- e7eb3a3 修复构建隔离阈值、评测执行错误熔断及仓库失败优先级中的重复计数。原逻辑将热修复后的包键符号链接重复作为独立验收计数；按实际配置的 4 次隔离阈值回算，本地 2 对、远端 6 对候选仅因别名跨过阈值。不同轮的实际失败继续独立计数。
- Turnstone 的三条离线路径解析为一份物理回执。时间线显示 nop 在 oracle 的 alembic 补暖前已结束，admission 却标注为补暖后的 sha256:dc2a667f…。该最终镜像在独立 --network=none 容器内，用 --no-index 从 /opt/wheels 成功取得 alembic-1.20.1，满足 >=1.14。该指纹已被后续构建状态替代。
- 544a95a 为 pip 薄层修复增加按完整版本约束的本地缓存验证；必需包无法解析时保留原标签。87ef360 使新镜像独立运行 nop 和 oracle，对历史包键别名使用新的对照目录，只跨代保留热修复次数，并防止旧镜像的热修复改写已被替换的构建回执。
- 本次相关三个回归用例双机通过。本地全量 330 项，308 通过、19 个断言失败、3 个执行错误；基线 288787f 为 328 项，306 通过，22 个非通过用例的名称及失败类别一致。未修改这些基线用例的预期。
- 按发布目录逐题，在两端现存的正式 evidence 目录找到 55/56 道题的 accepted 回执（本地 26、远端 29）；当前目录未覆盖 faker-js/faker。已找到的回执中，cfonts（4afba60c9b）有一份 nop 结束时间早于最终镜像的最后一次热修复。已从远端归档恢复该发布镜像到本地采集环境做独立复验，指定完整 sha256:ba39a04ea014a14243b03b54910a9152ef75af44fb327824cbe450b7c0baa2a4，复验保留 testing.yml 的 test 与 lint。远端全量单测 330 项，311 通过、16 个断言失败、3 个执行错误，0716c11 原始基线为 328 项、同样 19 个非通过项。
