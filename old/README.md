# CrossWorkFlowCI-Factory

从公开仓库的 GitHub Actions 历史中采集有难度的 CI 修复任务。每题由一个故障提交和一个修复提交组成，按修复提交 SHA 去重。一个目标 workflow 即可成题。验收范围是这个 workflow 中的所有 job。

## 运行

需要 Linux、Bash、Python 3.10 及以上和已登录的 GitHub CLI。运行账号需要能读取公开运行日志，在自己的账号下创建评测 fork、启用 Actions 并推送 workflow。评测 fork 的默认 workflow 权限应为只读。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
gh auth login
./run.sh
```

启动器从 GitHub CLI 读取账号，同时运行在线扫描、本地证据检查和 Actions 验证。首次启动会从内置公开仓库开始。重启时使用同一状态目录继续工作。可通过 `HARDCI_STATE_DIR` 指定数据目录，默认是项目下的 `state/`。在终端用 Ctrl-C 停止本次启动的进程。

## 筛选与验证

1. 筛选超过 100 stars 的公开仓库，检查最近 90 天同一 workflow 的失败与成功运行。故障提交必须是修复提交的祖先。两端净差异允许 1–30 个文件，区间包含合并提交时最多 8 个。整个补丁至少需要 3 行有效手写变更。
2. 用失败 job 的日志提取原始报错，并匹配成功端的验证步骤。job 或步骤改名时，只有 workflow 定义能唯一对应才保留。难度审查结合补丁、原始诊断以及修复涉及的代码约束。
3. 选取并记录上游 workflow 快照和 Git blob。标准流程使用首次选定的默认分支快照，在同一评测 fork 对两个提交运行相同的 job、步骤和矩阵，触发条件统一为评测分支的 push。
4. 先运行故障端。只有匹配到历史报错才提交修复端。修复端必须通过对应步骤及所选 workflow 的全部 job。通过难度复核并归档证据后才计入 300 题目标。

扫描上限为 6 个不同仓库，验证上限为 6 对提交。GitHub 的 runner 分配决定实际执行的 job 数。两个队列共用核心 API 预算，剩余 300 次时写入暂停标记。收到短期限流时按退避时间重试。

## 查看进度与证据

| 默认路径 | 内容 |
| --- | --- |
| `state/harvest/readonly-scan/status.json` | 扫描中的仓库、实际并发和额度 |
| `state/status.json` | 候选、在途验证、正式验收和排除数 |
| `state/TASKS.md`、`state/accepted.json` | 正式验收清单和两端运行链接 |
| `state/runs/<修复 SHA>/` | 提交回执、复跑 workflow、逐端和逐 job 结果 |
| `state/runs/<修复 SHA>/evidence/` | 历史 workflow、原始故障日志、开发者差异和校验摘要 |

需要人工判断难度时，可在 `state/difficulty-reviews.json` 中以完整修复 SHA 为键，记录 `wrong`、`decision`（`reviewed` 或 `excluded`）、`category` 和 `reason`。调度器会重新读取复核结果。

到达额度预留线后，可查看 `state/harvest/readonly-scan/pause.json`。确认同一账号的额度恢复后，移除此标记并重新启动。需要将验收变化发到现有 tmux 会话时，可另外运行 `python watch_accepted.py <会话名>`。
