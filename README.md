# CrossWorkFlowCI-Factory

从 GitHub Actions 历史中查找跨 workflow 的 CI 修复任务。新克隆可以直接运行候选发现脚本。正式收题还要在授权的评测 fork 中验证同一故障源码树上的空补丁和完整开发者补丁。当前仓库提供发现、历史核对、归档与离线重放脚本，fork 双端提交、运行回收和阶段一计数尚无一键入口。[完整收题流程](collect-crossworkflow-actions/SKILL.md)

## 1. 准备环境

以下命令从 Linux 终端执行。需要 Git、GitHub CLI（`gh`）和带 `venv` 的 Python 3.10 或更高版本。候选发现阶段可以直接使用公开仓库的 Actions 数据，无需准备 Docker 镜像。

```bash
git clone https://github.com/DeepSoftwareAnalytics/CrossWorkFlowCI-Factory.git
cd CrossWorkFlowCI-Factory
python3 -m venv .venv
source .venv/bin/activate
python -m pip install PyYAML
gh auth status
```

如果尚未登录，运行 `gh auth login`，选择 GitHub.com。下面的历史发现命令只读取 GitHub 数据，结果和缓存写在本地。之后的命令均在仓库根目录、已激活的虚拟环境中执行。

## 2. 第一次运行：扫描一周的候选

```bash
python collection-100/current_discovery.py --group initial --weeks 1 --pages 1
```

这条命令扫描内置的第一组仓库，查询截至昨天（UTC）的最近 7 天，每个仓库最多读取一页、每页 100 条 workflow run。终端逐仓库输出仓库名、日期范围、读取的 run 数和候选数。每个仓库、每个时间窗口各生成一份 JSON。用下面的命令区分“没找到候选”和“数据还没读完”：

```bash
python - <<'PY'
import json
from pathlib import Path

for path in sorted(Path("collection-100/current-review/discovery").glob("*-*-*..*.json")):
    row = json.loads(path.read_text())
    print(row["repository"], row["window"], "runs", row["runs_read"],
          "leads", len(row["leads"]), "complete", row["complete_window"],
          "error_page", row.get("request_error_page"))
PY
```

- `leads` 是待核验的故障与修复提交对。即使数量大于零，也还没有在自己的 fork 上验证。
- `complete_window=false` 表示没有读完整个窗口。若有 `request_error_page`，检查 `gh auth status`、API 配额或网络后重跑；若没有错误页，可增大 `--pages`。
- 扩大样本可运行 `python collection-100/current_discovery.py --group additional --weeks 2 --pages 2`。`--group` 切换内置仓库组，`--weeks` 最多扫描 12 个一周窗口。REST 响应缓存在 `/tmp/crossworkflow-hard-public/rest/`；同一台机器上的其他工作副本也可能复用它。

### 已知两条 workflow 时，定向查一个仓库

例如，先列出目标仓库的 workflow，再输入其中两个独立入口的数字 ID。也可输入各自的 YAML 文件名。

```bash
repo=eclipse-jnosql/jnosql
gh workflow list --repo "$repo" --all
read -r -p '第一个 workflow ID 或文件名：' workflow_a
read -r -p '第二个 workflow ID 或文件名：' workflow_b
python collection-100/workflow_pair_discovery.py "$repo" "$workflow_a" "$workflow_b"
```

脚本查看近 90 天的 PR 运行，查找两个入口在同一 SHA 上都失败、随后在同一来源分支上都通过的线索，并核实失败步骤。结果写入 `collection-100/recent-90d/workflow-first/<OWNER>__<REPO>.json`。查看 `materialized_leads` 下的提交对和 `exclusions` 下的筛选记录。通过后续核查的历史材料写入 `harder-prs/historical-evidence/`。

## 3. 从候选到 Actions 已验证任务

在授权的评测 fork 中为每个提交对保留一组双端运行。两侧从同一故障源码树出发，一侧使用空补丁，另一侧应用完整开发者补丁。故障端须有至少两个独立 workflow 入口各自复现原错误；补丁端所有保留检查须实际执行、全部通过，并且没有新增回归。保存两侧源码 tree、补丁哈希、run ID、attempt、job/step 日志和回归结果。疑似不稳定时复跑。在独立的 Actions 清单中按提交对计数，收齐 100 题后再进入离线容器和最小 GT 阶段。[双端验证与计数细则](collect-crossworkflow-actions/SKILL.md#在评测-fork-内实跑两端)

## 4. 恢复已有采集现场

`current_campaign.py` 是原有持续采集入口，用于从已有快照接续历史发现、材料归档和复核。它读取原流程的进度；其中的 `current_accepted` 是原流程验收数。Actions 阶段的进度应以含有自有 fork 双端运行记录的独立清单为准。

在**已有完整采集状态的独立工作副本**中，按原相对路径恢复现场后执行以下命令。现场包含 `HISTORICAL_TASKS.md`、`collection-100/recent-90d/`（含 `quick-search/minimum-patch-batch.json`）、`collection-100/current-review/`（含 `accepted.json` 与 `difficulty-shortlist.json`）、任务材料，以及原审计使用的 `collect-crossworkflow-ci/`。这些运行材料需要从已有快照取得。新克隆若报上述文件缺失，请从第 2 节开始发现候选；创建空文件会改变复核和计数依据。

```bash
python -u collection-100/current_campaign.py >> collection-100/current-review/campaign.log 2>&1
```

在另一终端查看进度：

```bash
tail -n 20 collection-100/current-review/campaign.log
python -m json.tool collection-100/current-review/progress.json
```

主循环使用 `campaign.lock` 防止同一份现场重复启动。前台运行时用 Ctrl-C 停止，在同一工作副本中重新执行原命令可接续已有记录。若快照包含 `current-review/github-account.json`，检查其中指定的 GitHub CLI 配置目录和登录账号是否与当前机器匹配。

## 本地检查

以下命令可在新克隆中验证发现入口和重放计时测试。它们不会提交远程 workflow。

```bash
python collection-100/current_discovery.py --help
python -m unittest discover -s collection-100 -p 'test_replay_timing.py'
```
