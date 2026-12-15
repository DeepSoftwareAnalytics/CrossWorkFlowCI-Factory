# CrossWorkFlowCI-Factory (`cwci`) 集群完整监督交接手册（`jty7` -> `jty6` 无缝接管版）

> **交接时间**：2026-12-15 18:40 CST  
> **源会话**：`jty7` (`94869dc5-0f1b-48bc-858b-eadf97f0a147`) — **旧会话所有 `schedule` 定时任务在交接确认后全部注销，由 `jty6` 唯一接管**  
> **目标接管窗口**：`tmux` 会话 `jty6:0.0` (`aa3f6604-ccab-4713-a7be-3834bad4e24c`)  
> **当前四端同步基线**：**`88` 道已入库真实 CI 题目**（`harbor_tasks/*-gha`，最新入库 `#87 tiann/hapi`、`#88 flant/shell-operator`）  
> **快照配置路径**：`configs/runtime_policy.pure_fresh_90d.json`、`configs/runtime_throttle.fast_5ph.json`

---

## 一、三台服务器角色分工与精确路径（重要：156-15 已停跑实验！）

1. **`server-205`（本机主力生产节点 A — Shard `0/2`）**
   - 机器：`172.16.108.205`（用户 `huangy956`，128 核 / 251 GiB RAM）
   - 仓库目录：`/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish`（`~/CrossWorkFlowCI-Factory-publish` 软链至此）
   - 状态目录：`HARDCI_STATE_DIR=/var/tmp/huangy956-cwci-state`
   - 本地临时镜像导出目录：`/var/tmp/huangy956-cwci-images`
   - `/dev/shm` 高速工作目录：`/dev/shm/huangy956-gha-work`
   - Python 3.12 运行时：`/home/huangy956/swebench-pro-v2-runtime/bin/python3`
   - 分片环境变量：`HARDCI_SHARD_INDEX=0`, `HARDCI_SHARD_TOTAL=2`
   - `tmux` 会话：**`cwci-local`**（共 19 个常驻窗口）：
     `scan`, `index`, `intake`, `revpkt`, `difficulty`, `semantic`, `imgbuild`, `imgboost`, `eval`, `modelbuild`, `publish`, `gc`, `relay18896`, `relay18897`, `reviewrelay205`, `repofeeder`, `overflow205`, `archive156`, `autoclean`

2. **`108.236`（远端主力生产节点 B — Shard `1/2`）**
   - 机器：SSH 别名 **`jiang-server`**（`jiangty9@172.16.108.236`，192 核 / 503 GiB RAM）
   - 仓库目录：`/home/jiangty9/CrossWorkFlowCI-Factory-publish`（实指 `/mnt/sdb/home/jiangty9/CrossWorkFlowCI-Factory-publish`）
   - 状态目录：`HARDCI_STATE_DIR=/var/tmp/jiangty9-cwci-state`
   - 本地临时镜像导出目录：`/var/tmp/jiangty9-cwci-images`
   - `/dev/shm` 高速工作目录：`/dev/shm/jiangty9-gha-work`
   - Python 3.12 运行时：`/usr/bin/python3`
   - 分片环境变量：`HARDCI_SHARD_INDEX=1`, `HARDCI_SHARD_TOTAL=2`
   - `tmux` 会话：**`cwci-236`**（共 17 个常驻窗口）：
     `bridge18897`, `scan`, `index`, `intake`, `revpkt`, `difficulty`, `semantic`, `imgbuild`, `imgboost`, `eval`, `publish`, `gc`, `reviewrelay236`, `mihomo18198`, `archive156`, `dockerd7890`, `autoclean`

3. **`156-15`（22TB 永久归档数据盘 & GitHub 推送枢纽）**
   - 机器：SSH 别名 **`jiangty9-156-15`**
   - **按用户指令已停止在 `156-15` 上跑构建/评测实验**，仅承担两项职责：
     1. 永久保存经五重校验的 Docker 镜像归档包：`/mnt/sda/home/jiangty9/CrossWorkflowCIBench/images/`（剩余空间 `~6.4 TiB`）；
     2. 永久备份代码仓与推送 GitHub `origin/main`：`/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish`（`git push origin main` 时带 `HTTPS_PROXY=http://127.0.0.1:18976`，备用 `http://127.0.0.1:18761`）。

---

## 二、代理、网络与 Review Relay 拓扑（严禁回退旧 7890，严禁打印密钥/静态 IP）

1. **双机场订阅代理池（`cwci-dual.service`）**：
   - 双机已部署双订阅 `mihomo` 服务（`server-205` 主 A 备 B，`108.236` 主 B 备 A），已通过 3 轮延迟+带宽基准测试热切换至最快节点组。
   - **容器构建下载 & Git 克隆高速入口**：双机统一为 **`http://10.123.0.1:18897`**（`CWCI_GHA_RECORD_PROXY=http://10.123.0.1:18897`；同时 `scan` 与 `revpkt` 注入了 `GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=http.https://github.com/.proxy GIT_CONFIG_VALUE_0=http://10.123.0.1:18897`，使 `git clone/fetch` 走高速池而非单线静态隧道）。
   - **GitHub API (`api.github.com`) & `agy` 静态出口**：双机各自走本机 `127.0.0.1:17908` 认证静态代理（24 个 GitHub API Key：`server-205` 11 个 + `108.236` 13 个，每小时总额度 `120,000` 次 Core API，正常余量 `>90%`）。
2. **`108.236` 的 `dockerd7890` 混合分流守护（关键，断了会导致 `docker pull` 失败！）**：
   - 原因：`108.236` 系统 `dockerd` 环境变量固定了 `HTTP_PROXY=http://127.0.0.1:7890`；全走代理会导致 BuildKit 拉 manifest 26 分钟超时，全直连会导致 `cloudfront.docker.com` EOF。
   - 方案：`cwci-236:dockerd7890` 运行 `/var/tmp/jiangty9-cwci-state/dockerd_7890_direct.py`（源码在 `scripts/dockerd_7890_hybrid_proxy.py`），对 `registry-1.docker.io` / `auth.docker.io` 走直连，对 `cloudfront.docker.com` / `cloudflare.docker.com` / `pkg-containers.githubusercontent.com` / `r2.cloudflarestorage.com` / `amazonaws.com` 等 CDN 层下载走 `10.123.0.1:18897`（实测拉基础镜像仅 3–9 秒）。
3. **Agent Review Relay (`review.sock`)**：
   - `server-205`：`cwci-local:reviewrelay205` 监听 `/var/tmp/huangy956-cwci-review-local/review.sock`（及 `/var/tmp/huangy956-cwci-review/review.sock`）。
   - `108.236`：`cwci-236:reviewrelay236` 监听 `/var/tmp/jiangty9-cwci-review/review.sock`（使用 `HOME=/home/jiangty9/.local/share/jty11-agy/home`, `CWCI_AGY_MODEL=gemini-4-neon-low`）。
   - 保活容器：双机均需常驻 `cwci-keepalive-gha-verifier`（占用 `cwci/gha-verifier:v1` 防止被误 GC；若 `docker.service` 重启后丢失，用 `docker run -d --restart unless-stopped --name cwci-keepalive-gha-verifier --entrypoint sleep cwci/gha-verifier:v1 infinity` 恢复）。

---

## 三、核心目标、题目标准与已锁定的 `5–8 题/h` 高产配置

### 1. 产题目标与质量标准
- **目标速度**：双机稳定产出 **`>= 5 题/小时`** 轻量高难题，构建槽随时保持饱和、不空转。
- **题目要求**：
  1. **100% 只扫、只建纯零覆盖新仓（`>= 500` stars）的新题**——**绝对不要回头重跑/回炉旧失败题！**
  2. **轻量高难（`0/0/0` 或 `0/0/1` 难度漏斗）**：使用 `configs/mining.triple_fail_000.json` + `CWCI_HARD_FUNNEL_V2=1` + `CWCI_SMALL_IMAGE_000_PRIORITY=1`；强制非测试文件 `>= 2`、非测试有效改动 `>= 35` 行、拦截 1–2 文件简单题（`minimal_fix_1_2_file_solvable` / `prebuild_too_easy_for_000_spec`）；历史 CI 时长 `<= 1200s`，`v1054` 历史失败 job 测试用例数 `<= 3000`（拦截上万测试臃肿套件）。
  3. **严格对齐 `ci-bench-test v2` 评测语义**：只跑失败的 causal jobs（`CWCI_GHA_FAILING_JOBS_ONLY=1`），离线容器内完整通过 `nop=0.0 -> oracle=1.0` 且零答案泄露；**严禁在 `verifier.py` 内挑拣/剔除单个测试函数**。

### 2. 已双机生效并同步至 GitHub 的 3 项锁定高产配置
1. **双机 `harbor-intake/policy.json`**（仓库快照：`configs/runtime_policy.pure_fresh_90d.json`）：
   - `"minimum_stars": 500`, `"minimum_systems_stars": 500`, `"maximum_ci_job_duration_sec": 1200`, `"minimum_non_test_files": 2`, `"minimum_non_test_lines": 35`, `"rule_only_intake": true`；
   - **`"hard_priority_repos": []`**（已清空原先 150 个历史老重仓白名单！此前 `go-gitea/gitea`、`tikv/pd`、`alloy-rs`、`gumyr/build123d` 凭白名单插队甚至跨分片双机重复建且 `0%` 转化，清空后 100% 槽位只跑纯新轻量仓）。
2. **双机 `harbor-intake/throttle.json`**（仓库快照：`configs/runtime_throttle.fast_5ph.json`）：
   - `build_workers=8`, `boost_build_workers=4`（205）/ `5`（236），`eval_workers=10`；
   - **`"inline_eval_max_hot_repairs": 2`**（今日入库新题 100% 在 0–1 轮通过；保留有效的 1–2 轮缺包热修，砍掉 3–5 轮在死题上耗 45 分钟的无效重试）；
   - **`"max_heavy_compile_slots": 1`**（双机 `11/12` 与 `12/13` 构建槽专跑轻量快题）；
   - **`"max_slow_eval_slots": 2`**（快题占 `8/10` 评测主槽，快题不足时立即放行大镜像进评测，防止已建好镜像积压占盘）。
3. **90 天全切片深扫 + 双机 `88×2=176` 扫描并发 + 防 Git 交互提示符卡死**：
   - `cwci-local:repofeeder` 搜索 `pushed:>=90天前` 的 `>=500`★ 活跃仓，每 120s 预写 `<state>/upstream/<sha256>.json` 并注入双机 `repositories.json`；**仅当扫满 90 天全部 6 个切片（`windows/<slug>-fast15-5.json` 或 `fast90.json`）或确认 `workflows==0` 时才移出列表**；
   - 双机 `scan`（`/var/tmp/*-cwci-state/.scan_run.sh`）均为 `HARDCI_SCAN_WORKERS=88`（共 176 线程）+ `GIT_TERMINAL_PROMPT=0`；
   - 双机 `revpkt`（`/var/tmp/*-cwci-state/.revpkt_run.sh`）均带 `GIT_TERMINAL_PROMPT=0`、`GIT_ASKPASS=/bin/false`、`GCM_INTERACTIVE=never`、`GIT_HTTP_LOW_SPEED_LIMIT=8192`、`GIT_HTTP_LOW_SPEED_TIME=25` 及 `< /dev/null`，防止删库/私库提示 `Username for 'https://github.com':` 冻死线程。

---

## 四、四大自定义常驻运维守护（巡检必查）

| 守护窗口 | 运行位置 | 脚本路径（状态目录 / 仓库 `scripts/`） | 核心职责与不可违背约束 |
| :--- | :--- | :--- | :--- |
| `archive156` | `cwci-local` & `cwci-236` | `/var/tmp/*-cwci-state/archive_to_156.py`<br>(`scripts/archive_to_156_5gate.py`) | **五重校验归档至 `156-15`（最高红线：严禁打包未入库或损坏镜像！）**<br>① 仅处理 `harbor_tasks/*-gha` 已入库题；<br>② 打包前查镜像层非空 + 容器内 `/app` git HEAD 完好；<br>③ 上传前本地校验 `>=20MiB` + `gzip -t` + `tar -ztf` + `manifest.json` 内 `Config` 与全部 `Layers` 均存在（防 10B 空 gzip 假阳性）；<br>④ `scp` 至 `156-15` 隐藏 `.tmp`，远端校验 `sha256` 一致 + `gzip -t` + `manifest.json` 通过后才原子 `mv` 转正并写入 `archived_to_156.json`；<br>⑤ 同步题目目录至 `156-15`。 |
| `autoclean` | `cwci-local` & `cwci-236` | `/var/tmp/*-cwci-state/auto_cleanup_daemon.py`<br>(`scripts/auto_cleanup_daemon.py`) | **每 5 分钟自适应清理无用镜像/缓存**（解决 `gc.py:572` 不删淘汰 `hardci-gha:*` 问题）：<br>- 低水位模式（`205` `/mnt/sdc < 260G` 或 `236` `/ < 130G`）下，已终态淘汰镜像与 `label=cwci.gha=1` 悬空层保留期缩至 **2 分钟**，并清理 `until=2h` BuildKit 缓存；<br>- 自动清理**已在 `archived_to_156.json` 五重校验完成**且 `>=30m` 的本地重复 `hardci-gha:*` 镜像与本地 `.tar.gz`；<br>- 清理 `>2h` `/dev/shm/<user>-gha-work` 残留目录、`>5m` git `.lock`、`205` 匿名 64-hex 悬空卷（每轮 10 个）。绝不触碰在跑容器或其他用户资源。 |
| `overflow205` | `cwci-local` | `/var/tmp/huangy956-cwci-state/overflow_205_to_236.py`<br>(`scripts/overflow_205_to_236.py`) | **轻量 `sources_ready` 新题反向溢流（`205 -> 236`）**：<br>- 必须在 `from cwci import packager` 前设 `HARDCI_STATE_DIR`；`KEEP_MIN_205=2`；<br>- 当 `108.236` 有空闲构建槽且 `205` 待建轻量新题 `>2` 时，先 `update-ref refs/cwci/{wrong,right}` + `git repack -a -d` 独立化 `source.git` 并双端校验 `^{tree}` 后分流至 `108.236` `salvage_build_ready.json`。 |
| `repofeeder` | `cwci-local` | `/var/tmp/huangy956-cwci-state/continuous_repo_feeder.py`<br>(`scripts/continuous_repo_feeder.py`) | **90 天纯新仓双分片持续补给**：每 120s 搜 `>=500`★ 近 90 天活跃仓，写 `<state>/upstream/<sha256>.json` 后按分片注入 `205` 与 `236` 的 `harvest/repositories.json`。 |

> **注意**：在 `tmux` 中重启已退出的窗口时，因默认 `remain-on-exit off` 窗口可能已关闭，若 `tmux respawn-pane -k -t <sess>:<win> ...` 报 `can't find window`，改用 `tmux new-window -d -t <sess> -n <win> ...` 创建。

---

## 五、四端 Git 同步标准流程（`server-205` / `108.236` / `156-15` / GitHub `origin/main`）

每当 `server-205` 或 `108.236` 有新题入库 `harbor_tasks/*-gha`：
1. 若新题产自 `108.236`，先拉回 `server-205` 并提交：
   ```bash
   ssh jiang-server 'tar -C /home/jiangty9/CrossWorkFlowCI-Factory-publish/harbor_tasks -cf - <new-task-slug>-gha' \
     | tar -C /mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish/harbor_tasks -xf -
   cd /mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish
   git add harbor_tasks/<new-task-slug>-gha && git commit -m "Publish accepted real-CI Harbor task: <new-task-slug>-gha"
   ```
2. 经 `156-15` 枢纽推上 GitHub `origin/main`，再同步回 `108.236`：
   ```bash
   cd /mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish
   git push ssh://jiangty9-156-15/mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish main:refs/heads/tmp_sync_205 -f
   ssh jiangty9-156-15 '
     cd /mnt/sda/home/jiangty9/CrossWorkflowCIBench/CrossWorkFlowCI-Factory-publish &&
     git reset --hard tmp_sync_205 && git branch -d tmp_sync_205 &&
     (HTTPS_PROXY=http://127.0.0.1:18976 git push origin main || HTTPS_PROXY=http://127.0.0.1:18761 git push origin main)
   '
   ssh jiang-server '
     cd /home/jiangty9/CrossWorkFlowCI-Factory-publish &&
     git fetch ssh://172.16.108.205/mnt/sdc/home/huangy956/CrossWorkFlowCI-Factory-publish main &&
     git reset --hard FETCH_HEAD
   '
   ```
   （同时核对 `/var/tmp/*-cwci-state/archive156.log` 确认该题打印了 `5-GATE VERIFIED archived+synced ... -> 156-15!`）。

---

## 六、接管后 `jty6` 必须立即挂载的 2 个定时监督任务（使用 `schedule` 工具）

接管后请**立即**在 `jty6` 会话调用 `schedule` 工具注册以下两个后台监督任务：

1. **每 20 分钟双机常驻守护巡检（`CronExpression="*/20 * * * *"`, `IsDaemon=True`）**：
   - 检查 `server-205` 与 `108.236` 下载代理 `http://10.123.0.1:18897`、`review.sock`、`cwci-keepalive-gha-verifier` 保活容器、`cwci-236:dockerd7890`；
   - 检查 `cwci-local`（19 窗口）与 `cwci-236`（17 窗口）全部存活，核查上游新仓扫描速率（`candidate.json <15m`）、构建槽（`cwci-rec-*`）与评测槽（`*-verifier-1`）饱和度；
   - 检查磁盘空间（`server-205` `/mnt/sdc` 需 `>220G`、`108.236` `/` 需 `>70G`、`156-15` `/mnt/sda`）与 `autoclean.log`；
   - 检查是否有新入库 `harbor_tasks/*-gha`：若有新题，确认 `archive156.log` 已完成 **`5-GATE VERIFIED`** 落盘 `156-15` 并执行四端 Git 同步；
   - 仅在有新题入库、异常自动修复或关键告警时向用户简洁汇报，全部健康则一行简报。

2. **每 1 小时闭环产出复盘（`DurationSeconds=3600`，每次触发后自动续挂下一个 `3600s` 定时器）**：
   - 统计本小时双机新增 `image_ready` 镜像数、新增 `accepted` 入库题数（对照 `>= 5 题/小时` 目标）、评测淘汰原因分布；
   - 若发现构建槽空转或某种新的共性配置阻塞，在不中断在跑容器的前提下微调配置补齐（**大改核心代码须等用户次日早上确认**），并简洁汇报本小时产出与四端同步状态。

---

## 七、绝对红线与历史踩坑警示（零纰漏必读）

1. **严禁打包坏镜像 / 未入库镜像**：任何传往 `156-15` 的 `.tar.gz` 必须在本地先过 `>=20MiB` + `gzip -t` + `manifest.json` 全部 `Config`/`Layers` 校验，远端核对 `sha256` 一致后才可原子转正（注意：`echo -n | gzip` 产生的 10 字节空流能骗过 `test -s` 和 `gzip -t`！）。
2. **严禁回头重跑旧失败题，严禁恢复 `hard_priority_repos` 老大仓插队**：全程只跑纯零覆盖新仓的轻量高难题。
3. **严禁开启 `CWCI_PRECOMMIT_NOP_GATE=1` / `CWCI_PRECOMMIT_ORACLE_GATE=1`**（会让每道通过题多跑几遍 CI 严重拖慢产出），**严禁修改 `verifier.py` 挑拣/跳过单个失败测试**。
4. **严禁大改 `cwci/*.py` 代码**：用户明确要求现阶段不改核心代码（仅允许巡检微调配置/运维脚本，若需大改代码须等用户早上确认）。
5. **多用户安全与命令自杀防护**：绝不触碰其他用户（尤其 `108.236` 上 `hy2121`、`xiemling`、`openhands` 等）的容器、镜像、卷或 `/dev/shm` 目录；用 `pgrep -f` / `pkill -f` 时必须加方括号如 `"[p]attern"` 防止误匹配自身子 shell；`server-205` 上避免无过滤 `docker system df`（卷多较慢）。
6. **保密与命名规范**：称呼三机统一用 **`server-205`**、**`108.236`**、**`156-15`**；严禁在输出或提交文件中打印任何明文 Token、密码或静态出口公网 IP。
