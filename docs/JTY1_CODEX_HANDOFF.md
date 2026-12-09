# `jty1:0` Codex 执行交接包：省 Token 三段式 `0/0/0` & `0/0/1` 难题采集 + 临门一脚救活 + 30 分钟容器镜像清理

> **交接时间**：2026-12-09 11:10 CST  
> **版本基准**：`v7.68`（含 `v7.67` 的 `npm`/`pnpm`/`bun`/`uv-python`/`UTF-8`/`@ts-expect-error`/`gc` 修复 + `v7.68` 的 `hard_funnel_v2` 精准难题漏斗）  
> **角色分工**：
> - **`jty1:0` Codex（你）**：全权负责双机（本地 `108.205` + 远端 `jiangty9-156-15`）的执行、代理恢复、临门一脚难题救活、`model-build` 闭环修图、GLM-5.3 `nolog` 早停评测、以及**每 30 分钟清理不用的 Docker image / 容器**。
> - **Antigravity（监督者）**：无任何后台 cron，仅在用户主动对话时介入复核与把控方向。

---

## 一、核心方案总览（省 60%+ Token + 专打 `0 0 0` / `0 0 1` 难题）

基于已跑完的 24 道 Engine B 题三档（`nolog / wfonly / offlinelog`）实证结论：
- **大补丁 ≠ 难题**：`faker-js (2633L)`、`gpui-kit (1187L)`、`langbot (734L)`、`opentofu (396L)` 照样 `1 1 1` 秒过；而 **`seaql/sea-orm`（3 文件 56 行、`tL=0`）** 是真正的 **`0 0 1`** 硬核难题！
- **`nolog` 强信号**：`nolog == 1` 中 **89.5%（17/19）是 `1 1 1`**；`nolog == 0` 中 **80%（4/5）是 `0 0 0` / `0 0 1` / `0 1 0`**。

因此执行**三段式省 Token 架构**：
1. **上游筛选（0 Token，彻底关闭 `semantic`）**：
   - 启用 **`hard_funnel_v2`**（代码已合入 `cwci/auditor.py` & `cwci/packager.py`）：
     - 4 大黄金难题域底线放回 **`non_test_files >= 2` 且 `non_test_lines >= 35`**（救回 `sea-orm` 类真难题）；普通仓 **`>= 3` 文件且 `>= 60` 行**；
     - 继续严封 `awesome-*`、`faker*`、生成脚本、机械扇出（`>=12` 文件且中位 `<10` 行）、双目录镜像复制；
     - 取消跳过 `test_lines == 0` 的误杀（`CWCI_HARD_FUNNEL_V2=1` 时自动关闭 `CWCI_SKIP_ZERO_TEST_SINGLE_JOB_EASY`）；
     - 0-Token 排序加权：**黄金难题域 `+5.0`**、**高间接性（`log_patch_disjoint_ratio >= 0.5`）`+4.0`**、**低间接纯编译/语法错 `-6.0`**，确保最难的 `0/0/0` & `0/0/1` 候选永远排在最前面。
2. **构建与闭环修图（`dockerfile` 模式 + 极省 Token 的 `model-build`）**：
   - 保持 **`HARDCI_GHA_WARM_MODE=dockerfile`**（比老 `record_once` 快 2~4 倍，增量修图仅需 15~30s 薄层叠加）；
   - 首轮 0-Token 盲打 + `eval`；**只对 `nop=0, oracle=0` 的高潜失败题启动 `cwci model-build`**（只看末尾失败日志，1~2 轮即可把差一步的难题修成 `nop=0 -> oracle=1`，或直接判死剪枝）。
3. **评测端串联早停（省 60%+ 评测 Token）**：
   - 新入库任务**先只跑 `nolog` 一档**：若 `nolog == 1` 且步数 `<= 45`，直接打标 `easy_skip` 不再跑 `wfonly` 和 `offlinelog`；若 `nolog == 0`（或高步数险过），再放行补跑 `wfonly` + `offlinelog` 锁定 `0 0 0` / `0 0 1`。

---

## 二、立即执行顺序（从「临门一脚已建好 Dockerfile 的难题库」开始！）

### Step 0：先检查并切通双机代理（启动前必做！）
> 2026-12-09 10:39 实测：本地系统 `mihomo`（`127.0.0.1:7897` / `18297`，东京 Azure）通；但本地 `127.0.0.2:7896`（`🇯🇵 日本S02 | IEPL`）和远端 `156-15` Clash 当时超时。

```bash
# 1. 本地检查 127.0.0.2:7896；若不通，通过控制面 127.0.0.2:9096 切到健康的日本/新加坡/美国节点（或将 bridge_proxy_relay 指到 127.0.0.1:7897）
unset all_proxy ALL_PROXY
curl -I --max-time 5 -x http://127.0.0.2:7896 https://www.google.com/generate_204 | head -n 4

# 2. 远端检查 127.0.0.1:7896 和 192.168.227.1:18896；若不通，先在远端 Clash 切换健康节点再开构建
ssh jiangty9-156-15 'unset all_proxy ALL_PROXY; curl -I --max-time 5 -x http://192.168.227.1:18896 https://www.google.com/generate_204 | head -n 4'
```

---

### Step 1：应用 `hard_funnel_v2` 策略 + 重置「临门一脚已建好 Dockerfile」的 23 道难题库候选
精选清单见 **`configs/jty1_near_miss_kickoff.json`**（已剔除 11 个硬离线死局，优先按 **Tier-0 黄金难题域 `image_ready` → Tier-0 黄金域已缓存 Dockerfile → Tier-1 高连败 `image_ready`** 排序）：
- **本地优先（Tier-0 黄金域起手）**：`RustPython/RustPython`、`roundhouse-rb/roundhouse`、`pg-sharding/spqr`、`superdb/super`、`HelixDB/helix-db` → `langwatch/langwatch`、`tikv/pd`、`Infisical/infisical`、`tastyeffectco/sandboxd`、`pipelab-org/pipelock`
- **远端优先（Tier-0 黄金域起手）**：`datamodel-code-generator`、`ModernRelay/omnigraph`、`cpamp-hq/cpamp`、`lance-format/lance`、`dapr/dapr`、`rilldata/rill`、`aklivity/zilla`、`MemTensor/memmy-agent` → `dagucloud/dagu`、`inngest/inngest-js` (x2)、`agentscope-ai/AgentTeams`、`Fei-Craft/DS-Bot`

执行命令（双机一键应用新漏斗 + 重置这 23 道临门一脚候选，保留已有 `gha-context/Dockerfile` 与 `image_ready` 供 `model-build` 薄层叠加）：

```bash
# 本地 108.205
cd /home/huangy956/CrossWorkFlowCI-Factory-publish
/home/huangy956/swebench-pro-v2-runtime/bin/python3 scripts/apply_hard_funnel_v2.py \
  --state-dir /var/tmp/huangy956-cwci-state --server-tag local --reset-near-miss

# 远端 156-15
ssh jiangty9-156-15 'cd /mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish && \
  /mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3 scripts/apply_hard_funnel_v2.py \
  --state-dir /mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300 --server-tag remote --reset-near-miss'
```

---

### Step 2：高并发拉起双机 Worker（`dockerfile` 模式 + `model-build` + 保持 `semantic` 休眠）

> 昨晚暂停前的原启动命令已备份在本地 `/tmp/local_paused_cmds.txt` 和远端 `/tmp/remote_paused_cmds.txt`。
> 硬件实测余量：本地 `108.205`（**128 核 / 251G 内存，可用 221G**），远端 `156-15`（**80 核 / 503G 内存，可用 316G，`/dind-ram` 93.5G**）。

#### 高并发推荐配比（双机合计：**40 并发构图 + 32 并发验收 + 16 并发 `model-build` 修图**）

| Worker | 本地 `108.205`（128C / 251G） | 远端 `156-15`（80C / 503G / 93.5G `/dind-ram`） | 关键约束 |
|---|---|---|---|
| **`image-build`** | **`--workers 24`**（代码上限 24）<br>`CWCI_MAX_HEAVY_COMPILE_SLOTS=6` | **`--workers 16`**（防 93.5G `/dind-ram` 爆盘）<br>`CWCI_MAX_HEAVY_COMPILE_SLOTS=4` | 单容器 `CWCI_GHA_JOB_CPUS=16`、`CWCI_GHA_JOB_MEMORY=32g`、`HARDCI_GHA_WARM_MODE=dockerfile` |
| **`eval`** | **`--workers 16`** | **`--workers 16`** | 高并发快速消化 `image_ready`，配合 GC 立刻腾出 `/dind-ram` |
| **`model-build`** | **`HARDCI_MODEL_BUILD_WORKERS=8`**（代码上限 8） | **`HARDCI_MODEL_BUILD_WORKERS=8`** | 专救 `nop=0, oracle=0` 临门一脚难题，15~30s 薄层重建 |
| **`packets` / `intake`** | `HARDCI_PACKET_WORKERS=16`<br>`HARDCI_SOURCE_WORKERS=16` | `HARDCI_PACKET_WORKERS=16`<br>`HARDCI_SOURCE_WORKERS=16` | 快速备料 |
| **`scan`** | `HARDCI_SCAN_WORKERS=12` | `HARDCI_SCAN_WORKERS=12` | **严守防封控**：保持 `CWCI_GH_PER_TOKEN_MIN_INTERVAL_SEC=1.2`、`HARDCI_API_RESERVE=1000` |
| **`semantic` / `difficulty`** | **保持休眠 (`sleep`)** | **保持休眠 (`sleep`)** | 0 上游 LLM Token 消耗 |

1. **给本地 `/tmp/local_worker_env.txt`、`/tmp/run_local_*.sh` 和远端启动脚本注入上述高并发 + 新漏斗环境变量**：
   - `export HARDCI_GHA_WARM_MODE=dockerfile`
   - `export CWCI_HARD_FUNNEL_V2=1`
   - `export CWCI_MIN_BUILD_NON_TEST_FILES=2`
   - `export CWCI_MIN_BUILD_NON_TEST_LINES=35`
   - `export CWCI_SKIP_ZERO_TEST_SINGLE_JOB_EASY=0`
   - `export HARDCI_MODEL_BUILD_WORKERS=8`
   - `export CWCI_GHA_JOB_CPUS=16`
   - `export CWCI_GHA_JOB_MEMORY=32g`
   - 本地保持 `export CWCI_UBUNTU_MIRROR=http://mirrors.nju.edu.cn/ubuntu`（3.2~4.2 MB/s），远端保持 `mirrors.aliyun.com`。
2. **恢复本地 `cwci-local`**：
   - 先拉起 `7:image-build`（`--workers 24`）、`8:eval`（`--workers 16`）、`6:model-build`（`HARDCI_MODEL_BUILD_WORKERS=8`）、`9:gc`、`4:packets`、`2:intake`、`1:index`、`0:scan`、`11:img-sync`。
   - **保持 `3:semantic` 和 `5:difficulty` 休眠**。
3. **恢复远端 `hardci300-workers` / `hardci300-gc` / `hardci300-publish`**：
   - 用最新 `v7.68` 代码重启 `0:image-build-v2`（`--workers 16`）、`3:eval-v2`（`--workers 16`）、`6:model-build-v2`（`HARDCI_MODEL_BUILD_WORKERS=8`）、`4:review-packets-v2`、`1:intake-v2`、`7:index-v2`、`8:scan-v2`，以及 `hardci300-gc`、`hardci300-publish`。
   - **保持 `2:semantic-v2` 休眠**。
4. **先重点盯着 `configs/jty1_near_miss_kickoff.json` 里的 23 道题跑通**：
   - 任何一条被 `model-build` 修活出 `nop=0 -> oracle=1` 后立刻通过 `publish-accepted` 入库；
   - 任何一条确认需要外网/DinD/云服务导致离线死局，直接标记 `offline_feasible: false` 剪枝，绝不反复重跑！

---

### Step 3：改造远端 `eval-auto-glm53` 为「`nolog` 优先早停漏斗」（省 60%+ 评测 Token）
在 `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/eval-auto-glm53/` 中（不杀运行中的容器，空闲时修改并热重载）：
1. 保持 `auto_eval_nolog_gha.py` 自动接管所有新发布的 `harbor_tasks/*-gha`。
2. 在 `auto_eval_wfonly_gha.py` 和 `auto_eval_offlinelog_daemon.py` 派发新任务前加一道门禁：
   - 查 `runs_nolog/<task_slug>/` 是否已有完结结果；**未跑完 `nolog` 前先等待**；
   - 若 `nolog` 的 `reward == 1.0` 且 `steps <= 45` → 写入 `easy_skip` 标记直接跳过 `wfonly` 和 `offlinelog`（省 67% Token）；
   - 若 `nolog` 的 `reward == 0.0`（或 `steps > 45`）→ 立刻放行跑 `wfonly` 和 `offlinelog`，专筛 `0 0 0` / `0 0 1` / `0 1 0` 真难题！
3. 保持 `2400s (40 min) / 140 steps` 预算与 `key#3` 健康检查不变。

---

### Step 4：启动每 30 分钟自动安全清理不用的 Docker image / 容器
脚本已写好并单测覆盖：**`scripts/cleanup_unused_docker_30m.py`**（双机通用，绝不跑 `docker image prune -a`，绝不碰 `hardci-eval-dind` / GLM-5.3 容器 / 正在运行的构建和验证容器，同时执行 `cwci gc` 维持本地 `/` `<75%` 与远端 `/dind-ram` `<75%`）：

```bash
# 方式 A：单次验证（先 --dry-run 看一遍，再真跑）
/home/huangy956/swebench-pro-v2-runtime/bin/python3 \
  /home/huangy956/CrossWorkFlowCI-Factory-publish/scripts/cleanup_unused_docker_30m.py --once --dry-run

# 方式 B：放到独立 tmux 会话里每 30 分钟（1800s）自动清理双机不用的 image/容器/悬空网络/30m+ BuildKit 缓存
tmux new-session -d -s cwci-cleanup-30m \
  "/home/huangy956/swebench-pro-v2-runtime/bin/python3 -u /home/huangy956/CrossWorkFlowCI-Factory-publish/scripts/cleanup_unused_docker_30m.py --daemon --interval 1800 >> /var/tmp/huangy956-cwci-logs/cleanup-30m.log 2>&1"
```

---

## 三、双机环境速查与不可触碰红线

| 项目 | 本地 (`108.205`) | 远端 (`jiangty9-156-15`) |
|---|---|---|
| 代码仓库（**唯一可改**） | `/home/huangy956/CrossWorkFlowCI-Factory-publish` | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish` |
| 状态目录 | `/var/tmp/huangy956-cwci-state` | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/HardCI-300` |
| Python 运行时 | `/home/huangy956/swebench-pro-v2-runtime/bin/python3` | `/mnt/sda/home/jiangty9/CrossWorkflowCIBench/swebench-pro-v2-runtime/bin/python3` |
| 采集 Docker | 宿主机默认 `docker` | `DOCKER_HOST=unix:///mnt/sda/home/jiangty9/CrossWorkflowCIBench/dind/sock/docker.sock` |
| 评测 Docker (`GLM-5.3`) | 无 | `docker exec hardci-eval-dind docker ...`（**严禁清理/干扰**） |
| 单测命令 | `/home/huangy956/swebench-pro-v2-runtime/bin/python3 -m unittest discover -s tests -p 'test_*.py'` | 本地推 `origin/main` 后远端 `git pull --ff-only` |

**绝对红线**：
1. 只改 `/home/huangy956/CrossWorkFlowCI-Factory-publish`（`origin/main`），绝不碰 `/home/huangy956/ci-bench-test` 或 `old/`；
2. 绝不重跑 `graphile/crystal`，绝不重试 `configs/jty1_near_miss_kickoff.json` 里已确认的 11 个硬离线死局；
3. 绝不强杀正在运行的 `cwci-rec-*`、Harbor verifier 或 GLM-5.3 `eval-dind` 容器；
4. 绝不向 tmux 发裸 `C-c`，一律用 `tmux respawn-pane -k`；
5. 绝不在 `/mnt/sdc` 上跑 `du -sh /mnt/sdc/*` 或无过滤 `docker image prune -a`；
6. 绝不打印任何原始 GitHub Token / Clash Secret / DashScope API Key；
7. 每次重大变更、新入库、30 分钟清理异常与 GLM-5.3 `0.0` 审计结论持续追加到 `docs/CODEX_PATROL_LOG.md`，方便用户与 Antigravity 随时复核监督。
