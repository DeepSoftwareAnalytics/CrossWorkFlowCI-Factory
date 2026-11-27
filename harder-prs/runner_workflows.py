"""Archive workflow YAML at checkout SHAs independently recovered from original job logs."""
import hashlib
import json
import re
import subprocess
from pathlib import Path

here = Path(__file__).resolve().parent

def load(path):
    return json.loads(path.read_bytes())

def save(path, value):
    path.write_text(json.dumps(value, indent=2) + "\n")

def archive(folder):
    ep = load(folder / "episode.json")
    repo = load(folder / "repository.json")["full_name"]
    source = here / "sources" / repo.replace("/", "__")
    checkouts = load(folder / "checkout-evidence.json")
    out = folder / "runner-workflows"
    records = []
    for phase, runs in ep["workflow_runs"].items():
        by_run = checkouts.get(phase, [])
        for run in runs:
            file = run["workflow"]
            assert re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml", file)
            checks = [c for c in by_run if c["run"] == run["run_id"]]
            heads = {c["actual_sha"] for c in checks}
            record = dict(phase=phase, run_id=run["run_id"], workflow=file, checkouts=sorted(heads))
            records.append(record)
            if len(heads) != 1:
                record["status"] = "missing_or_mixed_checkout"
                continue
            sha, = heads
            blob = subprocess.run(["git", "-C", source, "show", sha + ":" + file], capture_output=True)
            if blob.returncode:
                record["status"] = "checkout_workflow_unavailable"
                continue
            original = ep["workflow_configurations"][phase][file]
            assert hashlib.sha256((folder / original["file"]).read_bytes()).hexdigest() == original["sha256"]
            dest = out / phase / file
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(blob.stdout)
            digest = hashlib.sha256(blob.stdout).hexdigest()
            record.update(status="archived", source=f"https://github.com/{repo}/blob/{sha}/{file}",
                          file=str(dest.relative_to(folder)), sha256=digest, pr_head_sha256=original["sha256"],
                          matches_pr_head=digest==original["sha256"], observed_in_jobs=sorted(c["job_log"] for c in checks))
    out.mkdir(exist_ok=True)
    save(out / "index.json", records)
    return records

def inventory():
    results = {}
    for f in sorted((here / "pending-episodes").glob("*/tested-commits.json")):
        results[f.parent.name] = archive(f.parent)
    dest = here.parent / "collection-100/recent-90d/runner-workflow-audit.json"
    save(dest, results)
    print("Episodes", len(results), "runs", sum(map(len, results.values())))
    for name, rows in results.items():
        different = [r for r in rows if r.get("matches_pr_head") is False]
        if different:
            print(name, len(different), sorted({r["workflow"] for r in different}))
if __name__ == "__main__":
    inventory()
