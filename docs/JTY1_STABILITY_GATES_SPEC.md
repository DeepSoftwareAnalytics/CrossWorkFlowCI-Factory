# `jty1:0` 稳态构建流水线三大防呆闸门（Gate A + B + C）开发交付规格

> **目标**：把当前“偶尔出题、但大量候选在 `eval` 才爆 `nop_offline_env_error` / 离线地雷 / 代理抖动刷废队列”的构建链路，升级为**高转化率、低浪费、稳定产出 `nop=0 -> oracle=1` 并自动进 GLM-5.3 评测**的工业级流水线。  
> **基准提交**：`5adc40e`（双机已同步；`dagucloud/dagu` 与 `MHSanaei/3x-ui` 均已跑通 `nop -> pass`）。  
> **执行人**：`jty1:0` Codex 全权实现、跑单测（100% PASS）、推 `origin/main`、同步远端、滚动重载生效（不杀运行中容器）。

---

## Gate A：构图末期 15 秒「离线缓存自检闸门」（干掉 70%+ `nop_offline_env_error`）

### 痛点
`cwci/gha_packager.py:_build_warm_script()`（L605）目前所有预热命令末尾都是 `|| true` + `exit 0`。一旦在线预热因代理抖动、超时或子目录遗漏失败，`docker build` 依然成功标 `image_ready`，把“空壳缓存镜像”送进昂贵的 Harbor `eval` 白跑 10 分钟后吐 `ENOTCACHED` / `no cached version` / `No interpreter found`。

### 改造要求（`cwci/gha_packager.py`）
1. 在 `generate_gha_dockerfile()`（L923）的 **`warm` stage 末尾**（或 `final_stage` 封装完成前）加入一段轻量离线自检（受环境变量 `CWCI_PRE_SEAL_OFFLINE_SMOKE=1` 控制，默认开启）：
   - **自检必须模拟离线状态**（`unset http_proxy https_proxy HTTP_PROXY HTTPS_PROXY; export CARGO_NET_OFFLINE=true NPM_CONFIG_OFFLINE=true UV_OFFLINE=1 GOPROXY=file:///go/pkg/mod/cache/download`），且按当前仓库活跃生态只跑 10~20 秒快速检查：
     - **Node (`npm`)**：对已发现的 `package-lock.json` 目录（`-maxdepth 4`，最多 3 个），检查 `npm ci --offline --dry-run --ignore-scripts --cache /opt/npm-cache`（或校验 `/opt/npm-cache/_cacache` 非空）；
     - **Node (`pnpm`)**：检查 `command -v pnpm` 且 `/opt/npm-cache/pnpm-store` 非空；
     - **Python (`uv`)**：检查 `uv.lock` 存在时，`.python-version`（若有）能被 `UV_PYTHON_INSTALL_DIR=/opt/eco-cache/uv-python uv python find` 命中；
     - **Rust (`cargo`)**：对顶层 `Cargo.toml` 跑 `timeout 30 cargo metadata --offline --locked --format-version=1 >/dev/null`；
     - **Go (`go`)**：对顶层 `go.mod` 跑 `timeout 30 env GOPROXY=file:///go/pkg/mod/cache/download GOSUMDB=off go list ./... >/dev/null`（至少依赖解析不报 `no such file`）。
2. **失败自愈 + 拦截**：
   - 若某生态首次离线自检失败，**立刻在 `warm` 阶段恢复代理补暖重试 1 次**（仅重跑对应失败生态，超时 180s）；
   - 补暖后再次离线自检仍失败：写入明确诊断标记（如 `/opt/eco-cache/.cwci_warm_smoke_failed` 并打印 `[cwci-warm-smoke] FAILED: <eco> <reason>`），让构建器把该次构建记录为 `state="build_failed"`、`reason="warm_offline_smoke_failed: <eco>"`（可配 `CWCI_WARM_SMOKE_STRICT=1`，默认开启），**绝不把明显残缺的镜像标成 `image_ready` 送进 `eval` 浪费槽位！**

---

## Gate B：构建前 0-Token「离线地雷安检 + 无关辅助 Job 自动剥离」（直接拉高 2~3 倍 `nop -> pass` 转化率）

### 痛点
大量构建槽位被两类问题吃掉：
1. 唯一失败的 job 强依赖离线天然不可复现的外部环境（容器内套 `docker`/`docker compose`、`electron`/`playwright install` 下载大二进制、`Bazel RBE`、`mssql`+`elasticsearch` 重型集群、`actions/github-script` 读写 PR payload）；
2. 核心单测/编译 job 其实已经全绿，但同 workflow 里附带了一个无关的 `security-scan` / `govulncheck` / `docs` / `codeql` / `pr-title` 辅助 job，在断网环境里失败拖累整题判 `oracle=0`。

### 改造要求（`cwci/gha_packager.py`）
1. **在 `select_target_workflows_and_jobs()`（L1298）增强非核心辅助 Job 剥离**：
   - 已有逻辑会剥离纯汇总 Gate job（`All tests pass` / `CI Gate` / `report-coverage`）。
   - 当同一 workflow 中**同时存在真实编译/测试/集成 job**时，把明显无关且易在离线报错的辅助 job 归入 `optional_siblings` 自动剥离（绝不作为必过 job）：
     - 正则覆盖：`security[-_ ]?scan`, `govulncheck`, `codeql`, `trivy`, `grype`, `snyk`, `sonar`, `codecov`, `coveralls`, `docs[-_ ]?(build|check|deploy|preview)?`, `publish`, `release`, `labeler`, `pr[-_ ]?title`, `changelog`, `cla[-_ ]?check`（**前提**：该 job 不是本次 PR 唯一失败的 job；若是唯一失败 job，则保留或由下面地雷安检判定）。
2. **在 `_filter_infeasible_optional_siblings()`（L4429）及 `prebuild_offline_infeasible` 中补齐实战地雷检测**：
   - 对 retained target jobs 的 `run:` / `uses:` / `services:` 文本做静态检测（<0.1s）：
     - 嵌套 Docker：`docker\s+(compose|build|buildx|run|push)` / `docker-compose` / `testcontainers`（无本地替代时）；
     - 离线大二进制/云端强依赖：`bazel.*--remote_executor|rbe-west|remote_cache=grpcs://`、`electron-builder|electron-winstaller|playwright\s+install`、`sherpa-onnx`；
     - 超重型外部服务组合：`mcr\.microsoft\.com/mssql` 或 `elasticsearch`；
     - 若是 **optional sibling** 命中地雷 → 直接裁剪该 sibling，保留健康核心 job 继续构建；
     - 若是 **唯一核心失败 job** 命中上述硬地雷 → 直接 `state="filtered_out"`, `gha_prefiltered_v6=True`, `reason="prebuild_offline_infeasible (...)"`，**0 秒止损，把构建槽位全留给高胜率难题！**

---

## Gate C：`image-build` 派发前「60 秒缓存代理健康熔断器」（杜绝代理断流刷废队列）

### 痛点
机场节点偶发断流或超时时，`image-build` 会以 12~24 并发连续拉起几十个任务，在断网状态下把好候选全部刷成 `build_failed` 或残缺缓存。

### 改造要求（`cwci/packager.py:run_image_queue()`, L1678）
1. 新增轻量辅助函数 `_check_record_proxy_health(proxy_url: str, *, ttl_sec: float = 60.0) -> tuple[bool, str]`：
   - 内存中缓存最近 `ttl_sec`（默认 60s）的探测结果，避免高频请求；
   - 仅当配置了 `CWCI_GHA_RECORD_PROXY`（或 `http_proxy`）时，用 `urllib` / `curl` 通过该代理探测 `https://registry.npmjs.org/`（或 `https://github.com/robots.txt`），超时 `5s`，任意一个返回 `2xx/3xx/401/403` 即判定健康；
   - 可通过 `CWCI_PROXY_HEALTH_GUARD=0` 关闭（默认 `"1"` 开启；单测中不触发外网请求）。
2. **熔断与自恢复行为**：
   - 在 `run_image_queue()` 每次准备派发新构建前检查健康状态：
     - 若连续 **2 次** 探测均不健康 → **暂停派发新构建**（不杀已有正在跑的任务），在 `image-build-status.json` 中写入 `"proxy_paused": true, "proxy_error": "..."` 并打印日志；
     - 每 30 秒重新探测一次，代理一恢复健康立即自动解除暂停、继续派发！
     - 本地若配置了备用代理环境变量 `CWCI_GHA_RECORD_PROXY_FALLBACK`（如 `http://127.0.0.1:7897`），探针失败时可记录提示供巡检切换。

---

## 验收与交付清单（`jty1:0` 执行完毕后需全部满足）

1. **单元测试**：在 `tests/test_gha_engine.py` 新增覆盖 Gate A / Gate B / Gate C 的单元测试（mock 网络探针，不依赖外网），全量 `python3 -m unittest discover -s tests -p 'test_*.py'` **100% PASS**。
2. **双机同步与滚动生效**：
   - 提交并 `git push origin main`，远端 `156-15` `git pull --ff-only`（代理抖动时用 SSH bundle 同步）；
   - 双机滚动重启 `image-build`（等当前在跑任务自然完成或优雅重启，**绝不强杀正在运行的构建/eval/GLM-5.3 容器**）；
   - 如改到 `cwci/gha_engine/` 任何文件，同步重建双机 `cwci/gha-verifier:v1`。
3. **巡检记录**：把提交号、单测结果、首次 Gate A/B/C 拦截日志和最新的 `nop -> pass` 入库数写入 `docs/CODEX_PATROL_LOG.md`。
