# CrossWorkFlowCI-Factory 运维踩坑与防复发手册（Local `108.205` & Remote `156.15`）

> **强制前置检查单**：每 15 分钟巡检必须**先读并逐条核对** [`docs/MANDATORY_15MIN_PATROL_CHECKLIST.md`](MANDATORY_15MIN_PATROL_CHECKLIST.md)（包含对齐 `ci-bench-test` v2 的 5 条铁律 + 8 类严禁重犯错误清单）。
> 记录双机（Engine B / Harbor 1.4 Separate-Verifier + Codex CLI / GLM-5.3 自动评测）运行过程中真实发生过的故障、根因与硬性规避措施，避免本地或远端再次踩坑。

---

## 1. Engine B 环境变量丢失导致误退回 Engine A（`hardci-env:`）

- **事故现象**：重启远端 `image-build-v2` / `image-build-boost` 时，若从 `eval` 等进程拷贝环境变量，漏带 `HARDCI_ENGINE=gha` 和 `HARDCI_GHA_WARM_MODE=record_once`，全部 12 路会静默退回旧版 Engine A（从头 `docker build -t hardci-env:...` + `apt-get install`，慢且产出非 `-gha` 题）。
- **硬性规避**：
  1. 任何时候拉起本地或远端 `image-build` / `image-build --boost`，**必须显式 export**：
     - `HARDCI_ENGINE=gha`
     - `HARDCI_GHA_WARM_MODE=record_once`
     - `HARDCI_STATE_DIR=...`
     - `CWCI_GHA_ROOT=...`、`CWCI_GHA_WORK_ROOT=...`、`CWCI_GHA_WORK_HOST_DIR=...`
     - `CWCI_GHA_RECORD_PROXY=...`（本地 `http://192.168.251.1:17896`，远端 `http://192.168.227.1:17896`）
     - `HARDCI_IMAGE_ARCHIVE_DIR=...`、`HARDCI_MIRROR_PROFILE=cn`
  2. 巡检时检查 `ps -ef | grep "docker build"`，若出现 `hardci-env:` 且非明确跑 Engine A，立即告警并修正。

---

## 2. `image-build` 进程“假活僵死”（`active` 有值但 0 子进程、0 容器）

- **事故现象**：本地旧版 `image-build` 进程长时间运行后，工作线程卡死在已结束或超时的旧任务上；`image-build-status.json` 仍显示 `active = 4`，但实际 `image-build-one` 子进程为 `0`、`cwci-rec-*` 容器为 `0`、`load_per_cpu ≈ 0.05`，整机白白空转 1 小时以上。
- **硬性规避**：
  1. 每次 10 分钟巡检**不能只看进程 PID 活着**，必须交叉核对三项：`active` 列表 + 实际 `image-build-one` 子进程数 + 实际 `cwci-rec-*` / `verifier` 容器数；
  2. 若 `active > 0` 但持续无 `image-build-one` 子进程且最新 `build-gha-*.log` 停更 `> 30 分钟`，判定为线程池僵死，立即无损重启 `image-build`。

---

## 3. Verifier 子容器意外连外网（掩盖离线依赖缺失）

- **事故现象**：旧版 `airgap_docker_shim` 把 `Runner.Client` 创建的作业子容器 `$cid` 直接 `docker network connect` 到了 Harbor 的非 `--internal` 默认桥，导致 Verifier 子容器拥有外网路由（例如 `Haivision/srt` 评测时 Verifier 自己偷偷从 GitHub 拉了 `googletest` 通过了准入，但真正断网的 Agent 容器却跑不了 `ctest`）。
- **硬性规避（已代码固化于 `v6.12` + `auto_eval_new_gha.py`）**：
  1. `runner_engine.py` 为每次 Verifier 运行创建独立 `--internal` 内网桥（`cwci_airgap_<run_id>`），临时断开非 `--internal` 桥并在 `airgap_docker_shim` 层硬拒绝任何非 `--internal` 网络；
  2. 修改 `runner_engine.py` 后必须同步重建三处的 `cwci/gha-verifier:v1`：**本地 Docker、远端 collection `dind`、远端 `eval-dind`**（注意本地重建必须显式传 `DOCKER_HOST=unix:///var/run/docker.sock`，否则脚本默认指向远端 socket）；
  3. 评测前必须通过 `run_offline_repo_test_preflight()`（`--network=none` 纯断网验证单 commit 干净 `/app` + 对应生态离线测试探针无联网报错），否则禁止启动 Agent 评测。

---

## 4. `auditor.py` 循环变量复写 + 本地漏起 `intake` 导致快反馈排序未生效

- **事故现象**：
  1. `v6.12` 在 `auditor.py` 第二个循环里误用了第一个循环残留的 `cand_ci_dur`，导致所有候选都被写成同一个时长（`445s`），快反馈加分未拉开差距（已在 `v6.13` 改读 `item["ci_job_duration_sec"]` 修复）；
  2. 本地 `cwci-local` 曾缺少 `intake` 窗口，导致本地 `queue.json` 长期未按新策略刷新；
  3. 修改排序/过滤代码后若未热重载 `intake` 与 `image-build`，旧进程会继续消化老队列里的重型慢库。
- **硬性规避**：
  1. 确认双边 `intake` 窗口常驻运行（重拉远端 `intake-v2` 前若遇 `BlockingIOError`，先 `fuser -k .../intake-worker.lock`）；
  2. 每次改动 `auditor.py` 后抽查 `queue.json` 的 `ci_job_duration_sec` 分布（min/median/max 不能全相等）。

---

## 5. 双机并发 `publish` 撞上 `README.md` / `docs/BENCHMARK_CATALOG.md` 合并冲突

- **事故现象**：本地和远端几乎同时发布新题时（如 `umbraco` 与 `gnolang-gno` 相差 3 分钟），后推的一侧 `git pull --rebase` 会在 `README.md` 和 `docs/BENCHMARK_CATALOG.md` 报 `UU` 冲突，导致新题卡在暂存区未推上 `origin/main`，进而 `auto-eval` 拉不到新题。
- **硬性规避**：
  1. 10 分钟巡检增加双边 `git status --short` 检查；
  2. 一旦发现 `UU README.md` / `UU docs/BENCHMARK_CATALOG.md`，用 `git checkout --ours` + `cwci.publisher.regenerate_catalog()` 重建目录后 `git rebase --continue && git push`。

---

## 6. 本地 `/mnt/sdc` 机械盘空间告急与并发 `docker commit` 拥堵

- **事故现象**：本地 Docker `data-root`（`/data/docker` → `/mnt/sdc/data/docker`）落在 7.3T 公共机械盘上；并发 8–10 路同时做 `docker commit` 时，剩余空间一度跌至 `49G` 且单个 commit 卡顿 15–30 分钟。
- **硬性规避**：
  1. 本地并发通过 `/var/tmp/huangy956-cwci-state/harbor-intake/throttle.json` 动态控流（`/mnt/sdc < 80G` 时限 `4` 路，充足时 `<= 6` 路），无需重启进程；
  2. 巡检发现 `/mnt/sdc < 60G` 时，仅清理**未在 `harbor_tasks/` 引用且未被运行容器占用**的旧 `hardci-gha:*` / `hardci-env:*` / `<none>` 悬空层及 30 分钟前 build cache（严禁碰 k8s 容器与已发布题镜像）；
  3. 禁止在 7TB 机械盘上执行 `du -sh /mnt/sdc/*` 或无过滤 `docker system df`（会严重卡死 I/O）。

---

## 7. 评测外层超时短于 Agent 超时导致误杀孤儿容器 + 重复重跑

- **事故现象**：`auto_eval_new_gha.py` 原写死 `subprocess.run(..., timeout=4200)`（70m），短于 `task.toml` 的 `5400s`（90m），导致 `Haivision/srt` 第 2 轮在 70m 时被外层强杀，留下孤儿容器且未写 `summary.json`，随后又自动重跑了重复第 3 轮。
- **硬性规避**：
  1. 统一采用**「200 步硬上限 + 不限时间」**策略：`codex-stepcap-wrapper.py` 在达到 `CWCI_MAX_STEPS=200`（非 `reasoning` 动作步）时干净终止 `codex-real` 进程组并返回 0，直接进入 Verifier；
  2. `[agent] timeout_sec = 86400.0`，外层 `subprocess.run(..., timeout=None)`，彻底杜绝外层提前误杀。

---

## 8. 代理、Python 版本与敏感信息红线

- **Python 版本**：系统默认 `python3`（3.10）缺少 `tomllib`，本地必须用 `/home/huangy956/swebench-pro-v2-runtime/bin/python3`，远端用 `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3`。
- **DashScope 探活与 Codex 调用**：执行前必须 `unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY all_proxy ALL_PROXY`，直连 `dashscope.aliyuncs.com`（否则会被本地 Clash 代理干扰报错）。
- **SSH 别名**：远端主机 SSH 别名为 `jiangty9-156-15`（不是 `156.15`）。
- **零泄密与隔离**：绝不打印 `api_info.txt` 或 `github_tokens*.txt`；Agent 评测严格隔离在远端 `hardci-eval-dind`，严禁混用采集 `dind`；绝不改动只读参考库 `ci-bench-test`。


---

## 9. 构建医生闭环（`cwci-build-doctor`）与 `v6.20` 四类低级构建故障防复发

> 完整巡检、根因分类、修复与重置规程已固化在仓库技能 [`.agents/skills/cwci-build-doctor/SKILL.md`](../.agents/skills/cwci-build-doctor/SKILL.md)。

1. **宿主机回环代理（`127.0.0.2:7896` / `127.0.0.1:18297`）漏进桥接容器触发 `ECONNREFUSED`**：
   - 桥接网络容器内 `127.0.0.0/8` 指向容器自身 `lo`。`gha_packager._resolve_container_reachable_proxy()` 统一拦截所有 `127.*`/`localhost`/`[::1]`，优先使用 `CWCI_GHA_RECORD_PROXY`（本地 `http://192.168.251.1:17896`、远端 `http://192.168.227.1:17896`）或 `daemon.json` 桥接代理。
2. **`services:` 多容器工作流（`postgres`/`mysql`/`mariadb`/`redis`）在 `record_once` 报 `docker: command not found`**：
   - `Runner.Client -P ci-runner=-self-hosted` 在启动 `services:` 时需调用 `docker network create` / `docker create`。`v6.20` 在检测到 `discovered_service_images` 非空时，向一次性录制容器挂载 `/var/run/docker.sock` 与临时 `/_cwci_stage/shim_bin/docker`（自动把录制容器接入 `github_network_<guid>` 并在 `docker commit` 前彻底清理 `cwci.gha.rec_svc=<run_id>` 子容器与子网，冻结镜像内零 socket、零 `docker` 二进制残留）。
3. **工作流步骤直接执行 `apt-get install` 因 `/var/lib/apt/lists` 已清空报 `exit code 100`**：
   - `record_once` 执行 `Runner.Client` 前，若检测到工作流含 `apt(-get)? install`，先执行一次 `apt-get -o Acquire::Retries=3 update -qq`，并在 `sanitize_script` 阶段再次清空 `/var/lib/apt/lists/*`。
4. **跨分片定向构建（如 `fast-hard`）产出的 `image_ready` 被 `eval` 分片过滤跳过**：
   - `packager.py` 的 `run_evaluation_queue` 先检查本地是否已有 `state == "image_ready"` 的构建收据，若有则无论分片归属均直接打包并送入 Harbor 3-control 准入。

---

## 10. 通宵双机运行与 `v6.27`–`v6.43` 关键运维教训（2026-12-06）

1. **远端采集 `dind` 独立挂载 94G `/dind-ram` tmpfs（与宿主机 `/dev/shm` 分离）**：
   - 严禁只看 `df -h /dev/shm` 误判远端磁盘充裕！必须通过 `DOCKER_HOST=.../dind/sock/docker.sock docker run --rm --entrypoint df debian:bookworm -h /` 实时巡检 `/dind-ram`，并保持远端 `throttle.json = {"build_workers": 3}`（`3+3=6` 稳态）；低于 `25G` 时立刻安全清理未引用的退役 `hardci-gha:*` 镜像与 BuildKit 缓存（绝不碰运行中容器与已发布 `harbor_tasks/` 镜像）。
2. **重启任何 tmux worker 时绝不可裸继承无 `HARDCI_ENGINE=gha` 的兄弟窗口环境**：
   - 每次 `respawn-pane` / `new-window` 重载 `eval` / `image-build` / `model-build` / `publish`，必须显式写入 `export HARDCI_ENGINE=gha HARDCI_GHA_WARM_MODE=record_once CWCI_GHA_ENABLE_OFFICIAL_TESTS_OVERLAY=0` 与正确的 `DOCKER_HOST`，启动后立刻核查 `/proc/$PID/environ` 验证 `engA=0`。
3. **跨分片饥饿与重复发布闭环**：
   - 当远端 `shard 0` 队列消费完毕但队列中滞留本地缺失的 `shard 1` 重型候选（且 `status.json` 中存在旧 Engine A `unsupported` 遗留）时：先清理 `recipe != "gha-runner"` 的旧 `unsupported` 状态解锁候选，再将空闲的远端 build/eval 切为 `HARDCI_SHARD_TOTAL=1` 防止远端空转；配合 `cwci/publisher.py`（`v6.35`）的 `(repo.casefold(), wrong[:12], right[:12])` 跨指纹去重，杜绝双机重复发布同一题。
4. **多库 `services:` 与高频低级构建坑闭环（详见 `SKILL.md` 第 26–49 条）**：
   - `docker network prune` 并行竞态拦截为安全 no-op（`v6.32`）；`matrix_pin` 交集为空时绝不覆写异构数据库轴（`v6.34`）；Engine B Verifier 放宽至 `1500s`/`1380s` 且 `record_once` 内存提至 `24g`（`v6.35`）；`record_script` 同步预热 `wrong_sha` lockfile（`-maxdepth 5`）、自动设置 `rustup default` 并预装 `rustfmt`/`clippy`（`v6.38`–`v6.42`）；Rule 6.3 零成本自动裁剪离线损坏的可选 sibling job（如 `go-gorm/gorm` 切除 `tidb` 后 5 数据库全绿）。
   - **`v6.44`（2026-12-06 08:37）**：① `@sha256:` 固定摘要的 `services:` 镜像（如 `go-gitea/gitea` 的 `postgres:14@sha256:...` / `bitnamilegacy/mysql:8.4@sha256:...`）预拉时自动剥离 `@sha256:` 为 `pull_ref` 并将 `service_image_overrides` 同步注入 `record_once`；② `warm-gha.sh` 支持 `-maxdepth 4` 子目录 `Cargo.toml` workspace 预热（`Noelo-Lab/kuna`）；③ `build_gha_incremental_overlay` 升至 `6 CPU / 24g + CARGO_BUILD_JOBS=4` 并在 sanitize 前检查容器存活（`PyO3/pyo3`）；④ `select_auxiliary_workflows` 过滤 `cache-warmup`/`cache-cleanup` 维护型 workflow。
   - **`v6.45`（2026-12-06 09:07）**：① 解决 54/99 构建死在 `record_once` 非目标旁路（`Docs-CI-Gate`/`Build-Documentation`/`miri`/`nightly`/`npMin`/`cargo-semver-checks`）的问题：在 `_is_job_offline_sibling_candidate` 过滤此类旁路，并在 `record_once_freeze_image` 中当至少 1 个核心历史失败 job 在 `right_sha` 通过时自动裁剪未通过且不被核心 job `needs:` 依赖的旁路 job（全部通过的 sibling 与 `services:` DB job 100% 保留）；② 将 `MAX_GHA_REPAIR_ROUNDS` 从 `3 -> 2`、`MAX_GHA_SAME_SIG_RETRIES` 从 `2 -> 1`，阻断 71% Verifier 算力被死题 6–7 轮抢救循环吞噬。
   - **`v6.46`（2026-12-06 09:33，全面对齐 `ci-bench-test` v2）**：① 只保留实际失败的目标 Jobs（单个或多个均完整保留 + `needs:` 依赖链），默认不强塞无关兄弟 Job（`CWCI_GHA_INCLUDE_SIBLINGS=0`）与无关辅助 Workflow（`CWCI_GHA_MAX_AUX_WORKFLOWS=0`）；② 准入改为 2-Control（`nop=0.0` + `oracle=1.0`，关闭剥离测试的 `developer-task` 第 3 关）；③ 防删测对齐 `ci-bench-test` v2（`protected_test_files=[]` + `always_run_test_probe=True` + `workflow_tamper_check`），保留 `/ci_context/logs`；④ `miner.py:vet_workflow_offline` 改为逐个 Ubuntu Job 判断离线可行性并升级 `COVERAGE_POLICY=5`；⑤ 修复 `Runner.Worker` 丢失 `RUSTUP_HOME=/usr/local/rustup`（`seaql/sea-orm`）。
   - **`v6.63–v6.64`（2026-12-06 15:15，双档构建预算 + 重系统难题三大根因闭环）**：① 双档单题构建墙钟预算（普通题严控 `<=15min/900s`，高难重系统题 `35min/2100s`），`run_image_queue` 按 `>=150L/>=8F` 优先调度大题；② 修复 `pnpm` v11/v12 离线 `minimumReleaseAge` 供应链校验触发 `ERR_PNPM_NO_OFFLINE_META`（`XDG_CACHE_HOME=/root/.cache` + `--config.minimum-release-age=0`）及 `pnpm test:${{ matrix.suite }}` 正则；③ 修复 `Runner.Worker` 步骤结束按 `RUNNER_TRACKING_ID` 误杀 R5 服务容器端口转发器及 MySQL 首次初始化重启竞态（`env -u RUNNER_TRACKING_ID setsid` + 3306 握手二次稳态探测，`snipe-it`）；④ `Record-Once` 启动 `Runner.Client` 前将 `.gitmodules` 克隆并提交进 `/_rec/repo`（`openrocket`）。
   - **`v6.66–v6.74`（2026-12-06 17:38，全面切齐 `ci-bench-test` v2 极速依赖预热 + 最小修复跨度审计 + 6 类低级重复坑根治）**：
     1. **彻底砍掉打镜像阶段重复跑全量单测（`v6.74`, `CWCI_GHA_FAST_WARM=1`）**：严格对齐 `ci-bench-test` v2 `docs/architecture.md` Step 1，打镜像只预热双端锁文件依赖、多版本 `uv` Python、Gradle/Maven 依赖与 Action tarball，直接单 commit 封包（2–6 分钟出镜像），全量测试留给 `nop` / `oracle` 准入执行；遇到 `nop_offline_env_error` 走 1 分钟薄层重装补包，绝不推倒重跑半小时。
     2. **真实最小修复跨度门禁（`v6.70`, `passes_minimal_fix_breadth_gate`）**：剥离 `phpstan-baseline.neon`、`mockServiceWorker.js`、`*.snap`、`.blade.php` 等静态基线/资源文件后，淘汰实际仅改 1–2 个核心文件即可过 CI 的伪多文件水题（如 `snipe-it`）。
     3. **严禁向未知语言容器注入 `python3` 脚本（`v6.73.1`）**：`actions/cache/save` + `restore` 跨 DooD 子容器共享缓存（`/_cwci_job_cache`）一律使用零依赖纯 `bash + tar + sha256sum`，兼容无 Python 的纯 Node/Go/Rust 容器（`verdaccio` 已 `accepted` 入库）。
     4. **`pnpm v11/v12` 存储路径与参数兼容（`v6.72`）**：`pnpm v12` 的 `pnpm fetch` 移除了 `--frozen-lockfile` 参数且默认写往 `$XDG_DATA_HOME/pnpm/store/v11`，统一显式传 `--store-dir=/opt/npm-cache/pnpm-store` 并建软链。
     5. **`cwci/gha-verifier:v1` 内部真实代码路径与缓存清理**：Verifier 镜像内 Python 包位于 `/opt/cwci_pkg/cwci`（非 `/opt/cwci_verifier`），更新后必须同步三端 Docker 并删除所有 `*__verifier*` 缓存标签。
     6. **多 TB 物理盘 GC 剩余绝对容量保护与上游 `incomplete_evidence` 防死锁（`v6.71` & `v6.74`）**：`gc.py` 在可用空间 `>=55GB` 时禁止 `builder prune`（本地 `iowait` 从 `60.6%` 降至 `0–3%`），未准入 `hardci-gha:*` 镜像保护期延至 `4h`；`auditor.py` 将 `incomplete_evidence` 留在 `pending_causal_review` 随源码就绪自动重审，一次性解锁双机各 273 个多文件候选。
