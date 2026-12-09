# P0 根治 `nop_offline_env_error`（4 大系统性漏洞一次性修复清单）

> 证据来源：切回 `HARDCI_GHA_WARM_MODE=record_once` 后首批 12 个新鲜镜像中仍有 **7 个（58%）** 在断网验收时死于 `nop_offline_env_error`。以下 4 个漏洞均已从真实 `ci_evaluation.log` 定位到确切代码位置，**优先级高于 Phase 1/2，必须先彻底堵死**！

---

## 漏洞 1：离线验收时 workflow 仍在执行联网 `apt-get` 与 `git fetch github.com`
- **真实报错样本**：
  - `LibreCAD/LibreCAD@48a2775d`：`Err:1 http://mirrors.nju.edu.cn/ubuntu noble InRelease / Temporary failure resolving 'mirrors.nju.edu.cn'`
  - `omnigent-ai/omnigent@f88d0d25`：`fatal: unable to access 'https://github.com/omnigent-ai/omnigent.git/': Could not resolve host: github.com`
  - `ethereumjs/ethereumjs-monorepo@70431fab`：`git ... exit code 128`
- **根因**：`record_once` 联网阶段已把 `apt-get install` 装进镜像、代码也已完整打进 `/app`，但 `cwci/gha_engine/normalizer.py` 在**离线验收模式（`online_record=False`）**下：
  1. 未把多行 `run:` / `sudo apt-get update` / `apt-get install` / `apt update`（非本地 `.deb`）彻底替换成 no-op（可保留 `record_once` 在线执行，仅在离线验收时跳过）；
  2. 未拦截或本地化 workflow 中的联网 `git fetch` / `git pull` / `git ls-remote` / `actions/checkout`（当 step 含 `fetch-depth: 0` 或显式 `git fetch origin` 去连 `https://github.com/...` 时直接断网挂掉）。
- **彻底修复**：
  1. 在 `cwci/gha_engine/normalizer.py`（离线模式）：
     - 将任何在线 `apt-get update` / `apt-get install` / `apt update` / `apt install` 命令（非本地 `.deb` 文件路径）干净改写为 `echo "[cwci-offline] skipped pre-baked apt-get"`（或注入离线 `apt-get` shim，**前提是不破坏 `record_once` 在线录制阶段真正安装 apt 包**）；
     - 检查 `actions/checkout` 及 `run:` 里的 `git fetch` / `git pull` / `git submodule update`：确认 `actions/checkout` 在离线模式始终使用本地 workspace / 不连 `github.com`，对 `git fetch origin` 等连外网命令在离线模式下安全容错或重定向本地仓库。

---

## 漏洞 2：`NPM_CONFIG_REGISTRY` 不一致 + `pnpm-store` 错位 + `npm ci` 重跑联网 `postinstall`
- **真实报错样本**：
  - `ethereumjs/ethereumjs-monorepo@70431fab`：`npm error code ENOTCACHED: request to https://registry.npmmirror.com/lru-cache failed`
  - `MoonshotAI/kimi-code@09983c86`：`Error: ERR_PNPM_NO_OFFLINE_TARBALL: Failed to fetch tarball for process-warning@4.0.1 from https://registry.npmjs.org/...`
  - `MemTensor/memmy-agent@63b5fabb`：`npm error command sh -c node install.js / RequestError: getaddrinfo EAI_AGAIN github.com`
- **根因**（已在 `cwci/gha_packager.py` 定位到直接冲突！）：
  1. `cwci/gha_packager.py:805` 写了 `NPM_CONFIG_REGISTRY=https://registry.npmjs.org`，而 `1264` 和 `3755` 却写了 `mirror_settings()['npm_registry']`（`https://registry.npmmirror.com`），且 `cwci/gha_engine/normalizer.py` 没有把镜像里实际录制用的 `NPM_CONFIG_REGISTRY` 透传到离线验收容器！npm cache key 包含完整 URL，registry 不一致必报 `ENOTCACHED`！
  2. `pnpm` 在 `record_once` 与离线验收时，`PNPM_STORE_DIR` / `pnpm config get store-dir` 以及 `npm_config_registry` 若不完全一致，或 `record_once` 没把所有 workspace 子包的 tarball 写进 `/opt/npm-cache/pnpm-store`，断网立刻 `ERR_PNPM_NO_OFFLINE_TARBALL`。
  3. 含原生二进制下载脚本（`node install.js` / `prebuild-install`）的 npm 包，在 `record_once` 里已下好到 `node_modules`，但断网验收时 workflow 再次执行 `npm ci` 会删空 `node_modules` 重跑 `node install.js` 连 `github.com` 必死。
- **彻底修复**：
  1. **全链路统一 `NPM_CONFIG_REGISTRY` & `npm_config_registry`**：
     - 在 `record_once` 封镜时，把录制阶段实际使用的 `NPM_CONFIG_REGISTRY`（与 `npm_config_registry`）固化写入镜像 `ENV`，并让 `cwci/gha_engine/normalizer.py` 从 `img_env` 原样读取透传（与 `PNPM_STORE_DIR`、`NPM_CONFIG_CACHE` 同样处理），彻底消灭 `npmjs.org` vs `npmmirror.com` 错配；
     - 统一 `cwci/gha_packager.py:805`、`1264`、`3755` 不再互相打架。
  2. **`pnpm` 离线 store 兜底**：在 `record_once` 封镜前确保 `PNPM_STORE_DIR=/opt/npm-cache/pnpm-store` 且若仓库含 `pnpm-lock.yaml`，补一次 `pnpm fetch --store-dir /opt/npm-cache/pnpm-store` 锁定所有 workspace tarball。
  3. **`postinstall` 联网下载二进制处理**：检查 `MemTensor/memmy-agent` 是哪个包触发 `node install.js` 连 `github.com`（如 `electron`/`playwright`/`better-sqlite3`/`sharp` 等），在 `record_once` 保留预编译缓存（如 `npm_config_cache` / `prebuild` cache 目录，或将预编译二进制持久化到 `/opt/eco-cache/` 并设置对应环境变量），或对纯外网下载器在 Gate B 提前拦截。

---

## 漏洞 3：基础镜像缺 GitHub Ubuntu Runner 标配工具（如 `pipx`）
- **真实报错样本**：
  - `CodeBoarding/CodeBoarding@9242b37e`：`pipx: command not found (exit code 127)`
- **彻底修复**：
  - 在 `cwci/gha_packager.py` 的 `shared_base_pkgs`（或 Python 工具链基座检测）补齐 `pipx`（以及确保 `/root/.local/bin` 在 `ENV PATH` 且 `normalizer.py` 透传），防止任何调用 `pipx` 的 Python CI 报 127。

---

## 漏洞 4：Gate B 补拦“在线下载 Android SDK / `curl ... github` 安装器”
- **真实报错样本**：
  - `vercel-labs/scriptc@f4468d50`：`curl: (6) Could not resolve host: github` + `/cmdline-tools/latest/bin/sdkmanager: No such file or directory`
- **彻底修复**：
  - 在 `cwci/gha_packager.py` Gate B 危害规则中增加对 `sdkmanager` / Android `cmdline-tools` 在线下载等不可离线步骤的拦截（且确认不会误杀 26 道已发布黄金题！）。

---

## 执行与验收要求（必须闭环验证！）
1. **代码修复 + 单测**：以上 4 项全部改完并新增针对性单元测试（覆盖 `apt-get` 离线跳过、`git fetch` 离线化、`NPM_CONFIG_REGISTRY` 透传对齐、`pnpm-store`、`pipx`、Gate B `sdkmanager`），双机全量 `unittest` 100% 通过。
2. **重建双机 Verifier 镜像（关键！改了 `normalizer.py` 必须重建才生效！）**：
   - 本地 `108.205` 和远端 `156-15` 都要重新构建 `cwci/gha-verifier:v1`！
3. **重置并复验真实样本**：
   - 重置 `LibreCAD@48a2775d`、`omnigent@f88d0d25`、`ethereumjs@70431fab`、`kimi-code@09983c86`、`CodeBoarding@9242b37e`（以及 `scriptc` 验证会被 Gate B 0s 秒拦），平滑重启双机 `image-build` 与 `eval`（绝不强杀正在跑的 `eval-dind` / Harbor verifier）。
4. 完成后推送 `origin/main`、同步远端，并写入 `docs/CODEX_PATROL_LOG.md`，然后继续按顺序落地 `docs/JTY1_AUTONOMOUS_FACTORY_SPEC.md` 的 Phase 1 & Phase 2。
