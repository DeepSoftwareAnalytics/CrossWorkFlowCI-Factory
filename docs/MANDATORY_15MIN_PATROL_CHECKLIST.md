# CrossWorkFlowCI-Factory 每 15 分钟强制巡检与防重犯核对清单（Mandatory 15-Min Checklist）

> **最高执行纪律**：每次 15 分钟定时巡检（以及任何改代码/排障动作前），**必须先逐条对照本清单核查双机状态**（本地 `108.205` + 远端 `jiangty9-156-15`）。禁止凭记忆跳跃检查，禁止重犯已记录的任何一条错误。

---

## 一、核心构建与评测准则（严格对齐 `ci-bench-test` v2 + 用户明确要求）

每次巡检或修改代码时，必须确认以下 **8 条核心基准** 未被破坏或回退：

- [ ] **1. 只保留错误的 Jobs（不硬塞兄弟 Workflow / 无关兄弟 Job，且严禁裁剪任何核心错误 Job）**
  - 默认 `CWCI_GHA_INCLUDE_SIBLINGS=0`、`CWCI_GHA_MAX_AUX_WORKFLOWS=0`（见 `cwci/gha_packager.py`）；
  - **不是只留 1 个 Job**：如果原故障在 1 个或多个 workflow 里实际挂了**多个** Linux Job（例如 `gorm` 多数据库矩阵同时挂了 `postgres` + `mariadb`，或 `webcodex` 同时挂了 `contract` + `test-linux-rust`），**全部错误 Jobs 及其 `needs:` 前置依赖链必须 100% 完整保留**；
  - **严格对齐 `ci-bench-test` v2（`v6.48`）**：只允许静态规则 R2（非 Linux）/ R3（云端与外部私有密钥）以及非核心 `optional_siblings` 被裁剪；**凡属于 `fail_sha` 真实报错的核心历史失败 Linux Jobs（`req_jids`），`record_once` 严禁裁剪任何 1 个**（任一失败必须触发自动补依赖修复，修不通则 `filtered_out`，绝不削足适履把重测试 Job 裁掉放水）。
- [ ] **2. 准入关卡对齐 `ci-bench-test` v2（2-Control：`nop == 0.0` + `oracle == 1.0`）**
  - 默认 `CWCI_GHA_ENABLE_DEVELOPER_CONTROL=0`，不跑强制剥离测试文件的第 3 关 `developer-task`；
  - 允许原 PR 合法同步更新测试调用（如 `go-gorm/gorm`、`mypy`、`promptfoo` 等多库/跨层真题），只要 `nop=0.0`（真实复现业务故障，非断网缺包）且 `oracle=1.0`（完整补丁 + 防作弊探针通过）即准入。
- [ ] **3. 三版本公平对照评测（`ci-bench-test` v2 对齐 `no_logs` + 纯 Workflow 零日志零 Job 版 `wf_only` + 新版离线干净 `with_logs`，均 140 steps + 40 min 超时）**
  - **设定 1（严格对齐 `ci-bench-test` v2：`runs_nolog/`，`hardci300-eval-nolog`）**：完全移除 `/ci_context`，`instruction.md` 只提失败仓库、workflow、`verify_spec.json` 精确 Linux Job ID 与通用要求；
  - **设定 2（纯 Workflow 零日志零 Job 版：`runs_wfonly/`，`hardci300-eval-wfonly`）**：完全移除 `/ci_context`，`instruction.md` **只提失败仓库与哪个 `.github/workflows/<wf>` 错了，不提任何 Job 名 / Job ID**；
  - **设定 3（新版公平 `with_logs`：`runs_offline_log/`，`hardci300-eval-offlinelog-watch`）**：提供当前离线容器 `nop` 实跑产出的干净失败日志 `/ci_context/logs/offline_ci_failure.log`，`instruction.md` 提失败仓库、workflow、`verify_spec.json` 精确 Linux Job ID 与日志路径；
  - **统一评测预算与反 AI 清理**：`CWCI_MAX_STEPS = 140`、`[agent] timeout_sec = 2400.0`（40 分钟超时），`[verifier] timeout_sec = 2400.0`，单题镜像构建上限 `2700s`（45 分钟），全程隔离在远端 `hardci-eval-dind`（前置 `--network=none` preflight），且均启用方案 B 自动清除反 AI `AGENTS.md`/`CLAUDE.md`；
  - 双机采集全程保持 `CWCI_GHA_ENABLE_OFFICIAL_TESTS_OVERLAY=0`、`HARDCI_ENGINE=gha`、`HARDCI_GHA_WARM_MODE=record_once`、`CWCI_GHA_FAST_WARM=1`。
- [ ] **4. 防删测 / 防作弊对齐 `ci-bench-test` v2（不死锁测试文件）**
  - 默认 `CWCI_GHA_PROTECT_TEST_FILES=0`（`protected_test_files=[]`），避免微调一行测试调用就被一刀切判 `CHEAT_DETECTED_TEST_TAMPER`；
  - 全程开启 **`always_run_test_probe=True`（注入编译干净的必挂运行时探针，验证测试套件真被执行且未被跳过）** + **`workflow_tamper_check`（回滚业务代码仅留 `.github/` 改动必须依然失败）**。
- [ ] **5. 上游扫描入口 (`cwci/miner.py`) 对齐 `ci-bench-test` v2**
  - 不预审整份 YAML 一刀切；允许 `Linux + macOS + Windows` 混合矩阵、允许任意第三方/本地复合 Action、允许 `>12` 矩阵；
  - 先拉 `/actions/runs` 配对，再在 `vet_workflow_offline` 中**逐个 hosted-Ubuntu Job** 检查离线可行性（只要有至少 1 个可离线的 Ubuntu Job 即放行，绝不因某 1 个旁路 Docker/e2e/ebpf Job 拒掉整份 `ci.yml`）；`COVERAGE_POLICY >= 5`。
- [ ] **6. 真高难题收集与构建必须随时拉满并发、绝不停下或断流（用户硬性红线）**
  - 双机（本地 `108.205` + 远端 `jiangty9-156-15`）全链路守护进程（`scan` -> `packets` -> `semantic` -> `difficulty` -> `intake` -> `image-build` -> `eval` -> `publish`）必须 **7×24 全速满负荷运转，严禁闲置空等或断流停下**；
  - 每次巡检必查双机实际在跑的构建容器数与上游待建池 `build_ready` 余量：一旦发现任一机器构建并发不足（如 `< 6`）或 `build_ready` 未构建真难题 `< 10`，必须立即排查 `scan` / `packets` / `semantic` / `difficulty` 是否阻塞（例如清理因 `sources` 未就绪而误标的陈旧 `incomplete_evidence`、修复异常退出的 `packets` 进程、打通跨分片消费 `HARDCI_SHARD_TOTAL=1`、补充高星大型多模块仓源），确保构建并发随时拉满！
- [ ] **7. 遇到 `nop_offline_env_error`（断网缺包 / 缓存路径偏差）：严防残次题混入，但对真难题优先在原镜像上快速补装重验（用户硬性红线）**
  - **两手都要硬**：① 准入必须坚持 `no-network` 严格断网自检，报 `nop_offline_env_error` 时**绝不允许带环境毛病的残次题混入正式题库**；② 但对于已经过筛选的真高难题，遇到 `nop_offline_env_error`（如离线缺某个 `pnpm`/`uv`/`pip`/`cargo`/`apt` 包、缓存目录软链偏差、或本地跨 Job 缓存传递未命中，典型如 `verdaccio`），**严禁一刀切直接当废题丢弃，也不要动辄推倒重跑半小时全量构建**——必须基于已建好的现成镜像直接叠加薄层快速重装/补齐缺失依赖（`1–2 分钟` `pnpm fetch` / `pip download` / `apt-get install` + `--network none` 离线冒烟确认），立即重送 `nop=0 / oracle=1` 准入！
- [ ] **8. 档位 A 硬核难度门槛：专攻 `no_logs` 下 GLM-5.3 真正做不出来（`0.0`）的难题**
  - 剔除静态分析基线（`phpstan-baseline.neon`、`*.snap`、`mockServiceWorker.js`、`.blade.php`、`.md` 文档）与测试文件后，执行 **档位 A** 硬门槛：
    - 通用仓库：纯非测试源码改动 **`>= 150 行` 且 `>= 4 个文件`**（优先调度 `>= 250L` / `>= 6F` 重型跨包题）；
    - 编译器 / VM / 解释器 / 数据库 / 异步内核类仓库：纯非测试源码改动 **`>= 100 行` 且 `>= 3 个文件`**；
  - 严禁放行 1–2 核心文件可解的伪多文件 PR、文档堆砌 PR 或机械复制粘贴型 PR（强制执行 `passes_minimal_fix_breadth_gate` 与 `RUBRIC` Rule #4/#5）。

---

## 二、严禁重犯的 12 类历史错误（每 15 分钟逐项对照检查！）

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
- **硬规则**：远端所有 `git pull/fetch` 命令必须显式带 `http_proxy=http://127.0.0.1:17890 https_proxy=http://127.0.0.1:17890`（注意：`192.168.227.1:17896` 偶发 TLS handshake 失败），每次推送后必须核对双机 `git rev-parse --short HEAD` 完全一致！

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
  4. GLM-5.3（**140 steps / 40 min 超时**，三版本 `no_logs` / `wf_only` / `offline_log` 对照）`reward=0.0` 真实有效难题累计进度（目标 `20–30` 题，每道 `0.0` 必审 `gha_verdict.json` 与 `agent_diff.patch` 确保 100% 真实有效，绝不拿规则短路误杀充数）。

### [ ] 错误 9：打镜像阶段违背 `ci-bench-test` v2 跑整套单元测试（重复耗费 20–30 分钟！）
- **教训**：`ci-bench-test` v2（`docs/architecture.md` Step 1）在打镜像阶段**只拉取依赖与构建缓存，绝不跑全量单元测试**；而之前在打镜像容器内启动 `Runner.Client` 跑完几千个单测后又 `rm -rf /_rec` 丢弃产物，导致每道重仓题白白多耗 20–30 分钟。
- **硬规则**：默认全程保持 `CWCI_GHA_FAST_WARM=1`（`v6.74`）：打镜像只做「双端锁文件依赖预拉取 + 多版本工具链/Python 预装 + Action tarball 预归档 + Service 镜像预拉取 + 零泄漏单 commit 封包」（单题 **2–6 分钟** 封包），真实测试统一在 `nop` / `oracle` 准入阶段执行；若极少数仓库准入报 `nop_offline_env_error`，直接按核心准则第 7 条做 **1 分钟薄层重装补包**！

### [ ] 错误 10：向容器注入步骤脚本时假定存在 `python3`（纯 Node/Go/Rust 容器报 `python3: command not found`）
- **教训**：`v6.73` 在重写 `actions/cache/save` 与 `restore` 时用了 `python3 - <<'EOF'`，结果纯 Node 24 镜像（`verdaccio`）内没有装 `python3`，当场报 `exit code 127: python3: command not found`。
- **硬规则**：`normalizer.py` 向工作流步骤注入的任何辅助脚本（缓存存取、路径过滤、环境变量透传等），**严禁依赖 `python3`/`jq`/`perl`**，一律只能使用所有 Linux 基础镜像必带的 **纯 `bash`/`sh` + `coreutils`（`tar`、`sha256sum`、`sed`、`sort`）**！

### [ ] 错误 11：更新 `cwci/gha-verifier:v1` 时拷错内部包路径或漏删缓存的 `*__verifier*` 镜像
- **教训**：`cwci/gha-verifier:v1` 容器内 Python 实际加载路径是 **`/opt/cwci_pkg/cwci`**（绝不是 `/opt/cwci_verifier/cwci`！），且 Harbor 会把任务 Verifier 缓存为 `<slug>__verifier__trial-main` 镜像，只更新基座不删缓存标签会导致继续跑旧代码。
- **硬规则**：每次修改 `cwci/gha_engine/`（如 `normalizer.py`、`runner_engine.py`、`verifier.py`）后：
  1. 必须用 `COPY cwci /opt/cwci_pkg/cwci` 重打**全部 3 个 Docker 守护进程**（本地宿主机 Docker、远端采集 `dind`、远端评测 `eval-dind`）上的 `cwci/gha-verifier:v1`；
  2. 立即清理全部缓存的 `*__verifier*` 镜像标签，并用 `docker run --rm cwci/gha-verifier:v1 python3 -c "import inspect, cwci.gha_engine.normalizer as n; ..."` 实测确认新代码已生效！

### [ ] 错误 12：大容量磁盘只看占用百分比（`98%`）误触发 GC 清空缓存，或 30 分钟误删未准入镜像
- **教训**：本地 `/mnt/sdc` 总容量 7.4TB，剩余 **170GB** 空闲时百分比仍显示 `98%`，旧 `gc.py` 误以为空间耗尽每 45 秒跑 `docker builder prune --all -f` 清空缓存并拉爆 `iowait=60%`，且把建好满 30 分钟尚未完成准入的 `verdaccio` 镜像误删；此外 `pnpm v11/v12` 默认把 store 写到 `$XDG_DATA_HOME/pnpm/store/v11`，不显式传 `--store-dir=/opt/npm-cache/pnpm-store` 会导致离线报 `ERR_PNPM_NO_OFFLINE_TARBALL`。
- **硬规则**：
  1. GC 清理 BuildKit 缓存必须同时看**剩余绝对 GB 数**（剩余 `>= 55GB` 严禁 `builder prune`），且未完成准入的 `hardci-gha:*` `image_ready` 镜像保护期不少于 **4 小时（`14400s`）**；
  2. `pnpm fetch`（注意 `pnpm v12` 的 `pnpm fetch` 不接受 `--frozen-lockfile`！）与离线 `pnpm install` 必须统一显式带 `--store-dir=/opt/npm-cache/pnpm-store`；
  3. 上游 `auditor.py` 中 `incomplete_evidence` 严禁打入永久死刑队列 `excluded_outside_scope`，必须留在 `pending_causal_review` 等源码就绪后自动重审！

---

## 三、每 15 分钟标准巡检执行流（固定动作顺序）

1. **读本文件**（确认全部 8 条核心准则 + 12 类防错项）；
2. **双机状态快照**：查双机 `git rev-parse --short HEAD`、`HARDCI_ENGINE=gha`（`engA=0`）、磁盘/内存盘剩余（本地 `/` & `/mnt/sdc`，远端 `/dind-ram` & `/dev/shm` & `/mnt/sda`）；
3. **守护进程热重载与死锁扫描**：
   - 若 `eval` 进程早于最新 `packager.py` 提交且 `active == []`，立即安全热重载 `eval`；
   - 扫描并清理 `recipe != "gha-runner"` 或镜像缺失的失效 `image_ready` 状态；
   - 若 `/mnt/sdc < 80G` 或 `/dind-ram < 25G` 或 `/dev/shm < 100G`（或满 30 分钟），立即执行安全缓存清理；
4. **漏斗与错题审计**：查看最新 `filtered_out` / `build_failed` / `admission.json` 与 `hardci300-auto-eval` 新出分结果；定位并修复新露头的低级工程问题；
5. **向用户输出简明巡检汇报**（含 `harbor_tasks` 总数、GLM-5.3 `0.0` 累计进度、双机在跑任务与磁盘空间）。
