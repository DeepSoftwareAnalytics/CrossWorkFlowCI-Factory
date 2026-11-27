"""Calibrate historical fault/fix pairs and update the verified registry."""
import argparse
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from replay import ROOT, execute


def inventory(tasks):
    exclusions = json.loads((ROOT / "quality-exclusions.json").read_text())
    statuses = {}
    for task in tasks:
        task_id = task["id"]
        logs = ROOT / "calibration" / task_id
        rows = [json.loads(path.read_text()) for path in sorted(logs.glob("*.json"))]
        observed = {(row["revision"], row["workflow"], row["trial"]) for row in rows}
        expected = {(rev, wf, trial) for rev in ("bad", "fix") for wf in task["workflows"]
                    for trial in (1, 2, 3)}
        signatures = defaultdict(set)
        for row in rows:
            signatures[row["revision"],row["workflow"]].add(
                (row["outcome"], row.get("step"), tuple(row.get("hooks", []))))
        problems = [row for row in rows if not row["matched"]]
        if task_id in exclusions:
            state = "quality_excluded"
        elif problems:
            state = "blocked"
        elif any(len(outcomes) > 1 for outcomes in signatures.values()):
            state = "unstable"
        elif observed == expected:
            state = "verified"
        else:
            state = "running" if rows else "pending"
        statuses[task_id] = dict(state=state, completed_workflows=len(rows), problems=problems)
    return statuses


def save(tasks):
    states = inventory(tasks)
    verified = [t for t in tasks if states[t["id"]]["state"] == "verified"]
    for name, value in [("status.json", states), ("verified.json", verified)]:
        with NamedTemporaryFile("w", dir=ROOT, delete=False) as temp:
            json.dump(value,temp,indent=1)
            temp.write("\n")
        Path(temp.name).replace(ROOT / name)
    return states


def batch(tasks, workers, skip=()):
    states = save(tasks)
    jobs = defaultdict(list)
    for task in tasks:
        if task["id"] in skip or states[task["id"]]["state"] not in {"running","pending"}:
            continue
        directory = ROOT / "calibration" / task["id"]
        directory.mkdir(parents=True, exist_ok=True)
        for trial in (1,2,3):
            for revision in ("bad","fix"):
                for workflow in task["workflows"]:
                    if not (directory / f"{revision}-{workflow}-{trial}.json").exists():
                        jobs[trial].append((task, revision, workflow, trial, directory))
    def launch(job):
        task, revision, workflow, trial, directory = job
        if (directory / f"{revision}-{workflow}-{trial}.json").exists():
            return None
        if any(not json.loads(p.read_text())["matched"] for p in directory.glob("*.json")):
            return None
        return execute(*job)
    with ThreadPoolExecutor(workers) as pool:
        for trial in sorted(jobs):
            for future in as_completed([pool.submit(launch, job) for job in jobs[trial]]):
                row = future.result()
                if row:
                    print(row["task"],row["revision"],row["workflow"],row["trial"],
                          row["outcome"],row.get("step",""),row["seconds"],flush=True)
                    save(tasks)
    final = save(tasks)
    print(dict(Counter(value["state"] for value in final.values())),flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workers",nargs="?",type=int,default=12)
    parser.add_argument("skip",nargs="*",help="task IDs already handled by another worker")
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    batch(json.loads((ROOT/"candidate-registry.json").read_text()),args.workers,set(args.skip))
