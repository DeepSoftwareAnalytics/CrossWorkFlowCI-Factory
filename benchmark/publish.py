"""Publish tasks whose fault and repair states passed the repeatability criteria."""
import csv
from collections import Counter
import hashlib
import json
import subprocess
from pathlib import Path

from calibrate import inventory
from replay import ROOT


def read(path):
    return json.loads(path.read_text())


def write(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n")


def publish():
    registry = read(ROOT / "candidate-registry.json")
    states = inventory(registry)
    published = []
    formal = []
    for task in registry:
        task_id = task["id"]
        if states[task_id]["state"] != "verified":
            continue
        score_dir = ROOT / "reference-scores" / task_id
        if not (score_dir / "exit.json").is_file() or read(score_dir / "exit.json")["code"] != 0:
            continue
        assert all(x["outcome"] == "success" for x in read(score_dir / "results.json"))
        run_audit = read(ROOT / "upstream" / (task_id + "-runs.json"))
        for phase, key in (("before","bad"), ("after","fix")):
            for wf, archived in run_audit[phase].items():
                assert not archived["audit_problems"] and archived["head_sha"] == task[key]
                assert archived["conclusion"] == task[phase][wf]["verdict"].lower()
                assert archived["event"] == "pull_request" and archived["status"] == "completed"
        if task.get("historical_transitions"):
            transition_file = ROOT / "upstream" / (task_id + "-transitions.json")
            checked = read(transition_file)
            assert len(checked) == len(task["historical_transitions"])
            assert all(transition["confirmed"] for transition in checked)
        formal.append(task)
        source = ROOT / "sources" / task["repo"].replace("/", "__")
        target = ROOT / "tasks" / task_id
        target.mkdir(parents=True, exist_ok=True)
        def git(*args):
            return subprocess.check_output(["git", "-C", str(source), *args])
        for key in ("bad", "fix"):
            assert git("rev-parse", task[key] + "^{tree}").decode().strip() == task["tree"][key]
            git("update-ref", f"refs/benchmark/{task_id}/{key}", task[key])
        patch = git("diff", "--no-ext-diff", "--binary", "--full-index", task["bad"], task["fix"])
        (target / "reference.patch").write_bytes(patch)
        results = [read(p) for p in sorted((ROOT / "calibration" / task_id).glob("*.json"))]
        assert len(results) == len(task["workflows"]) * 6 and all(r["matched"] for r in results)
        initial = {}
        for workflow in task["workflows"]:
            first = next(r for r in results if r["revision"] == "bad" and r["workflow"] == workflow)
            initial[f".github/workflows/{workflow}.yml"] = {k:first[k] for k in ("outcome","step","hooks") if k in first}
        failures = sum(v["outcome"] == "failure" for v in initial.values())
        problem = {"id":task_id, "repo":task["repo"], "pr":task["pr"], "title":task["title"],
                   "fault_commit":task["bad"], "fault_tree":task["tree"]["bad"],
                   "initial_workflows":initial,
                   "instruction":"Repair the repository at this revision. Preserve the intended behavior and make all listed pull-request validation workflows pass."}
        write(target / "problem.json", problem)
        evidence = {"id":task_id, "fix":task["fix"], "tree":task["tree"]["fix"],
                    "patch_sha256":hashlib.sha256(patch).hexdigest(),
                    "workflow_runs":{k:task[k] for k in ("before","after")},
                    "runner_steps":task["workflows"], "calibration":"../../calibration/"+task_id,
                    "reference_patch_score":"../../reference-scores/"+task_id+"/results.json",
                    "upstream_jobs":"../../upstream/"+task_id+".json",
                    "actions_run_identity":"../../upstream/"+task_id+"-runs.json",
                    "first_parent_evidence":"../../upstream/"+task_id+"-ancestry.json",
                    "historical_transitions":task.get("historical_transitions",[]),
                    "source_relationship":task.get("relationship","ancestral commits in the same merged PR"),
                    "repetitions_per_state_workflow":3}
        if evidence["historical_transitions"]:
            evidence["transition_run_audit"] = "../../upstream/" + task_id + "-transitions.json"
        write(target / "evidence.json", evidence)
        category = "tool dependencies" if task.get("dependency_inputs") else "repository schemas, catalogs or fixtures"
        published.append([task_id,task["repo"],task["title"],category,failures,len(task["workflows"]),len(results),len(evidence["historical_transitions"]),task["pr"]])
    with (ROOT / "catalog.tsv").open("w", newline="") as stream:
        out=csv.writer(stream,delimiter="\t",lineterminator="\n")
        out.writerow(["task","repo","upstream_title","input_family","initial_failed","workflows","calibrated_runs","documented_pass_fail_swaps","pr"])
        out.writerows(published)
    parent_counts = Counter()
    detailed = 0
    local_green_controls = []
    for task in formal:
        task_id = task["id"]
        ancestry = read(ROOT / "upstream" / (task_id + "-ancestry.json"))["nearest_earlier_double_green"]
        if ancestry:
            parent_counts["immediate_parent" if ancestry["first_parent_distance"] == 1 else "earlier_ancestor"] += 1
        else:
            parent_counts["no_archived_green_ancestor_in_search"] += 1
            control_dir = ROOT/"investigation"/"pr-base-controls"/task_id
            rows = [read(p) for p in control_dir.glob("bad-*-1.json")]
            if len(rows) == len(task["workflows"]) and all(r["outcome"] == "success" for r in rows):
                local_green_controls.append(task_id)
        historic = read(ROOT / "upstream" / (task_id + ".json"))["before"]
        if all(any(step["conclusion"] == "failure" for job in historic[wf]["jobs"] for step in job["steps"])
               for wf, original in task["before"].items() if original["verdict"] == "FAILURE"):
            detailed += 1
    summary = {"verified_tasks":len(formal),"unique_prs":len({t["pr"] for t in formal}),
               "repos":dict(Counter(t["repo"] for t in formal)),
               "stars_when_collected":read(ROOT/"upstream/pr-metadata.json")["stargazerCount"],
               "calibration_runs_in_verified_tasks":sum(r[6] for r in published),
               "additional_reference_patch_scoring_runs":sum(r[5] for r in published),
               "initial_failures_per_task":dict(Counter(r[4] for r in published)),
               "task_families":dict(Counter(r[3] for r in published)),
               "tasks_with_documented_green_to_red_and_red_to_green":sum(bool(r[7]) for r in published),
               "archived_green_ancestor_evidence":dict(parent_counts),
               "additional_locally_double_green_pre_pr_controls":local_green_controls,
               "historic_failed_step_names_available_for_all_initially_red_workflows":detailed,
               "all_candidate_states":dict(Counter(s["state"] for s in states.values()))}
    write(ROOT / "summary.json",summary)
    print(f"Published {len(published)} verified PR tasks")


if __name__ == "__main__":
    publish()
