# CrossWorkFlowCI-Factory 每 15 分钟强制巡检与防重犯核对清单（Mandatory 15-Min Checklist）

> **最高执行纪律**：每次 15 分钟定时巡检（以及任何改代码/排障动作前），**必须先逐条对照本清单核查双机状态**（本地 `108.205` + 远端 `jiangty9-156-15`）。禁止凭记忆跳跃检查，禁止重犯已记录的任何一条错误。

---

## 一、核心构建与评测准则（严格对齐 `ci-bench-test` v2 + 用户明确要求）

每次巡检或修改代码时，必须确认以下 **5 条核心基准** 未被破坏或回退：

- [ ] **1. 只保留错误的 Jobs（不硬塞兄弟 Workflow / 无关兄弟 Job，且严禁裁剪任何核心错误 Job）**
  - 默认 `CWCI_GHA_INCLUDE_SIBLINGS=0`、`CWCI_GHA_MAX_AUX_WORKFLOWS=0`（见 `cwci/gha_packager.py`）；
  - **不是只留 1 个 Job**：如果原故障在 1 个或多个 workflow 里实际挂了**多个** Linux Job（例如 `gorm` 多数据库矩阵同时挂了 `postgres` + `mariadb`，或 `webcodex` 同时挂了 `contract` + `test-linux-rust`），**全部错误 Jobs 及其 `needs:` 前置依赖链必须 100% 完整保留**；
  - **严格对齐 `ci-bench-test` v2（`v6.48`）**：只允许静态规则 R2（非 Linux）/ R3（云端与外部私有密钥）以及非核心 `optional_siblings` 被裁剪；**凡属于 `fail_sha` 真实报错的核心历史失败 Linux Jobs（`req_jids`），`record_once` 严禁裁剪任何 1 个**（任一失败必须触发自动补依赖修复，修不通则 `filtered_out`，绝不削足适履把重测试 Job 裁掉放水）。
- [ ] **2. 准入关卡对齐 `ci-bench-test` v2（2-Control：`nop == 0.0` + `oracle == 1.0`）**
  - 默认 `CWCI_GHA_ENABLE_DEVELOPER_CONTROL=0`，不跑强制剥离测试文件的第 3 关 `developer-task`；
  - 允许原 PR 合法同步更新测试调用（如 `go-gorm/gorm`、`mypy`、`promptfoo` 等多库/跨层真题），只要 `nop=0.0`（真实复现业务故障，非断网缺包）且 `oracle=1.0`（完整补丁 + 防作弊探针通过）即准入。
- [ ] **3. 双版本对照评测（150 steps + 50 min 超时）+ 关闭 `official_tests` 注入**
  - **版本 A（当前带日志版 `runs/`）**：Agent 容器保留只读 `/ci_context/logs`；
  - **版本 B（对齐 `ci-bench-test` 零日志版 `runs_nolog/`）**：Agent 容器完全移除 `/ci_context`，使用零剧透 `instruction.md`；
  - **两个版本统一评测预算**：`CWCI_MAX_STEPS = 150`、`[agent] timeout_sec = 3000.0`（50 分钟超时），全程隔离在远端 `hardci-eval-dind`（前置 `--network=none` preflight）；
  - 双机采集全程保持 `CWCI_GHA_ENABLE_OFFICIAL_TESTS_OVERLAY=0`、`HARDCI_ENGINE=gha`、`HARDCI_GHA_WARM_MODE=record_once`。
- [ ] **4. 防删测 / 防作弊对齐 `ci-bench-test` v2（不死锁测试文件）**
  - 默认 `CWCI_GHA_PROTECT_TEST_FILES=0`（`protected_test_files=[]`），避免微调一行测试调用就被一刀切判 `CHEAT_DETECTED_TEST_TAMPER`；
  - 全程开启 **`always_run_test_probe=True`（注入编译干净的必挂运行时探针，验证测试套件真被执行且未被跳过）** + **`workflow_tamper_check`（回滚业务代码仅留 `.github/` 改动必须依然失败）**。
- [ ] **5. 上游扫描入口 (`cwci/miner.py`) 对齐 `ci-bench-test` v2**
  - 不预审整份 YAML 一刀切；允许 `Linux + macOS + Windows` 混合矩阵、允许任意第三方/本地复合 Action、允许 `>12` 矩阵；
  - 先拉 `/actions/runs` 配对，再在 `vet_workflow_offline` 中**逐个 hosted-Ubuntu Job** 检查离线可行性（只要有至少 1 个可离线的 Ubuntu Job 即放行，绝不因某 1 个旁路 Docker/e2e/ebpf Job 拒掉整份 `ci.yml`）；`COVERAGE_POLICY >= 5`。

---

## 二、严禁重犯的 8 类历史错误（每 15 分钟逐项对照检查！）

### [ ] 错误 1：测试/构建脚本写死外网 `curl` / `git clone` / `FetchContent` 的真离线死题反复重试空转
- **教训**：像 CMake `FetchContent_MakeAvailable`（运行期向 `github.com` 执行 `git clone`，如 `csv-parser`/`tonic`）、仓库自带脚本在线下载二进制（`tools/get-z3.sh`、`ci/install_mold.sh`）、本地复合 Action 删工作区跑 `git fetch https://github.com/...`（`redis/go-redis`）属于**仓库代码写死的真离线死题**，打多少层系统镜像补丁都不可能离线跑通。
- **硬规则**：
  1. 命中 `GHA_UNFIXABLE_REPO_NET_FETCH_RE`（`_deps/*-subbuild`、`FetchContent`、工作区脚本硬编码 `git clone/fetch https://github.com` 下载依赖）必须在 **第 0 轮直接标 `offline_feasible=false` 立即淘汰（0 次重试）**；
  2. 其余环境类错误严格执行 `MAX_GHA_REPAIR_ROUNDS = 2`、`MAX_GHA_SAME_SIG_RETRIES = 1`（同报错签名复现 1 次立即熔断）；
  3. **15 分钟检查项**：检查最近 30 分钟 `admission.json`，若发现任何单个候选累计跑超过 3 次 Verifier，立即排查拦截！

### [ ] 错误 2：改完 Python 代码后忘了长驻守护进程还在跑旧内存代码
- **教训**：`image-build` 每次起子进程会自动加载新代码，但 **`eval`、`scan`、`intake`、`publish` 是常驻内存进程**！昨晚本地 `eval` 没热重载导致一直卡在旧 `1140s` 超时连杀 `snipe-it`/`narwhals`；今天改 `v6.46` 2-Control 后若不重载 `eval`，旧 `eval` 仍会按旧逻辑跑。
- **硬规则**：
  1. 每次修改 `packager.py` / `gha_packager.py`（涉及 `eval`）或 `miner.py` / `auditor.py` / `publisher.py` 后，**立即检查对应常驻进程的启动时间 vs `git log -1` 时间**；
  2. 对 `eval`：一旦 `evaluation-status.json["active"] == []`（当前无运行中 Verifier 容器），**立即热重载 `eval` 进程**；
  3. **严禁直接向无 `remain-on-exit` 的 tmux 窗口发裸 `C-c`**（会导致窗口直接关闭消失！），统一使用启动脚本 + `tmux respawn-pane -k`（或 `new-window`）并在 3 秒后核验新 PID 存活与环境变量完整！

### [ ] 错误 3：分片饥饿（`HARDCI_SHARD_TOTAL=2` 一边跑空闲置、另一边积压干等）
- **教训**：远端昨晚 `shard 0` 跑空后闲置数小时，而 35 个 `shard 1` 重仓干等无人构建。
- **硬规则**：每次 15 分钟巡检必查双机 `build_ready` 未构建数与 `image-build` 活跃槽位；任一机器本分片未构建数 `< 5` 时，立即将该机切为 `HARDCI_SHARD_TOTAL=1` 满负荷消费全量队列。

### [ ] 错误 4：残留旧状态（旧 `workflow-plan` 或镜像已被 GC 删掉的假 `image_ready`）占坑死锁
- **教训**：`status.json` 写着 `state="image_ready"`，但底层 Docker 镜像已被 GC 回收，导致 `image-build` 以为建好了不重建、`eval` 检查镜像不存在又跳过，形成永久死锁（如今早 `snipe-it` 与 `narwhals`）。
- **硬规则**：每 15 分钟巡检自动扫描 `build_ready`：
  1. 凡 `recipe != "gha-runner"` 的历史状态一律删除；
  2. 凡 `state == "image_ready"` 但 `docker image inspect <tag>` 返回非 0（且不在 `accepted` 中）的失效状态一律删除 `status.json` 触发重建！

### [ ] 错误 5：远端非交互 SSH 忘配 HTTP 代理导致 `git pull` 超时不同步
- **教训**：远端 `jiangty9-156-15` 直连 `github.com:443` 不通，非交互 `ssh` 不自动加载交互式代理。
- **硬规则**：远端所有 `git pull/fetch` 命令必须显式带 `http_proxy=http://192.168.227.1:17896 https_proxy=http://192.168.227.1:17896`，每次推送后必须核对双机 `git rev-parse --short HEAD` 完全一致！

### [ ] 错误 6：双机缓存与 94GB `/dind-ram` 未及时清理导致 `ENOSPC`
- **教训**：远端采集 Docker 跑在 `94GB` 内存盘 `/dind-ram` 上，低于 `20G` 时大镜像 `docker commit` 会直接失败；本地 `/mnt/sdc` 7TB 盘剩余 ~140G 也需持续守护（且严禁在 `/mnt/sdc` 上跑全盘 `du -sh` 或无过滤 `docker system df`）。
- **硬规则**：每 15 分钟检查：
  - 本地 `/mnt/sdc` 可用空间（`< 80G` 立即清；每 30 分钟例行清）；
  - 远端 `/dind-ram` 可用空间（`< 25G` 立即清理已退出容器、已被新 `IMAGE_COMPILER_VERSION` 淘汰且无运行容器引用的旧 `hardci-gha*` 镜像、`>30m` BuildKit 缓存）与 `/dev/shm`（`< 100G` 立即清）；
  - 清理时 **100% 保护**：正在运行的容器、`harbor_tasks/*/tests/verify_spec.json` 引用的镜像、当前版本 `image_ready`/`building` 镜像、`cwci/gha-verifier:v1`。

### [ ] 错误 7：`Runner.Worker` 环境变量剥离与多锁文件漏预热
- **教训**：`rust:1.x-bookworm` 的工具链在 `/usr/local/rustup`，`Runner.Worker` 以 `HOME=/root` 启动时不透传 `RUSTUP_HOME` 会报 `no default is configured`（`sea-orm`）；前后端分离或 `wrong_sha` 与 `right_sha` 锁文件不一致会报离线 `ENOTCACHED`（`Umbraco-CMS`）；`@sha256:` 固定摘要的 `services:` 镜像无法直接 `docker tag`（`gitea`）。
- **硬规则**：保持 `/root/.rustup -> /usr/local/rustup` 软链、`wrong_sha` + `right_sha` 双端 `-maxdepth 5` 锁文件与 `-maxdepth 4` 子目录 `Cargo.toml` 预热、以及 `@sha256:` 服务镜像剥离摘要透传 `service_image_overrides`。

### [ ] 错误 8：闷头空等不看 15/30 分钟漏斗转化率与题目难度结构
- **教训**：一晚上只出 1 题或连出单 Job 小题没及时止损调整。
- **硬规则**：每 15 分钟巡检必须看 **4 个硬数字**：
  1. 双机近 30 分钟新建成 `image_ready` 数 vs `filtered_out`/`build_failed` 数（若转化率异常低，当场看最新失败日志修共性工程坑）；
  2. 双机 `eval` 进程是否已运行在最新代码（如 `v6.46+` 2-Control）且无僵尸卡死；
  3. 新增 `harbor_tasks/` 题数及 `hardci300-auto-eval` 是否已在 `hardci-eval-dind`（`--network=none` preflight）接单开跑 GLM-5.3；
  4. GLM-5.3（**150 steps / 50 min 超时**，双版本 `with_logs` vs `no_logs` 对照）`reward=0.0` 真实有效难题累计进度（目标 `20–30` 题，每道 `0.0` 必审 `gha_verdict.json` 与 `agent_diff.patch` 确保 100% 真实有效，绝不拿规则短路误杀充数）。

---

## 三、每 15 分钟标准巡检执行流（固定动作顺序）

1. **读本文件**（确认全部 5 条准则 + 8 类防错项）；
2. **双机状态快照**：查双机 `git rev-parse --short HEAD`、`HARDCI_ENGINE=gha`（`engA=0`）、磁盘/内存盘剩余（本地 `/` & `/mnt/sdc`，远端 `/dind-ram` & `/dev/shm` & `/mnt/sda`）；
3. **守护进程热重载与死锁扫描**：
   - 若 `eval` 进程早于最新 `packager.py` 提交且 `active == []`，立即安全热重载 `eval`；
   - 扫描并清理 `recipe != "gha-runner"` 或镜像缺失的失效 `image_ready` 状态；
   - 若 `/mnt/sdc < 80G` 或 `/dind-ram < 25G` 或 `/dev/shm < 100G`（或满 30 分钟），立即执行安全缓存清理；
4. **漏斗与错题审计**：查看最新 `filtered_out` / `build_failed` / `admission.json` 与 `hardci300-auto-eval` 新出分结果；定位并修复新露头的低级工程问题；
5. **向用户输出简明巡检汇报**（含 `harbor_tasks` 总数、GLM-5.3 `0.0` 累计进度、双机在跑任务与磁盘空间）。
