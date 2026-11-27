"""Print calibration progress, end-to-end patch scores, and recorded blockers."""
from collections import Counter
import json

from calibrate import inventory
from replay import ROOT

tasks = json.loads((ROOT / "candidate-registry.json").read_text())
states = inventory(tasks)
counts = Counter(v["state"] for v in states.values())
blockers = json.loads((ROOT / "replay-blockers.json").read_text())
scores = {path.parent.name:json.loads(path.read_text())["code"]
          for path in (ROOT / "reference-scores").glob("*/exit.json")}
admitted = sum(state["state"] == "verified" and scores.get(task) == 0
               for task,state in states.items())
completed = sum(v["completed_workflows"] for v in states.values())
print(f"三轮校准通过 {counts['verified']} 题，逐题参考补丁评分也通过 {admitted} 题，目标 20–30 题。")
print(f"全部候选累计完成 {completed} 次校准工作流，状态分布 {dict(counts)}")
for task, state in states.items():
    for p in state["problems"][:1]:
        print(task, p["revision"], p["workflow"], f"历史预期 {p['expected']}，本机 {p['outcome']}", p.get("step",p.get("error","")))
    if task in blockers:
        print(" ",blockers[task])
    if state["state"] == "unstable":
        print(task, "相同状态与工作流的三轮失败位置不一致")
    if task in scores and scores[task]:
        print(task, f"参考补丁退出码 {scores[task]}，详见 reference-scores/{task}/terminal.txt")
for task, why in json.loads((ROOT / "quality-exclusions.json").read_text()).items():
    print(task, why)
