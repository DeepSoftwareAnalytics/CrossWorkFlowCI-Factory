"""Archive a real upstream failure episode while local calibration is pending."""
import argparse
import json
from pathlib import Path
import subprocess
import tempfile

from collect_episodes import HERE, assemble

def stage(name):
    evidence = HERE / "impact-evidence" / (name + ".json")
    if not evidence.exists():
        evidence = HERE / "historical-evidence" / (name + ".json")
    record = json.loads(evidence.read_text())
    repo = record["repo"]
    pr_number = record["pr"].rsplit("/", 1)[1]
    assert name == repo.replace("/", "__") + "-" + pr_number and pr_number.isdigit()
    source = HERE / "sources" / repo.replace("/", "__")
    if not source.is_dir():
        subprocess.run(["git", "init", "--bare", "--quiet", source], check=True)
    git = ["git", "-C", str(source)]
    for side in ["child", "parent"]:
        sha = record[side]
        if subprocess.run(git + ["cat-file", "-e", sha + "^{commit}"], stderr=subprocess.DEVNULL).returncode:
            subprocess.run(git + ["fetch", "--quiet", "--depth=4", "https://github.com/" + repo + ".git",
                                  sha + ":refs/benchmark/" + pr_number + "-" + side], check=True)
    if "workflows" in record:
        pairs = [[{"id": int(row[side+"_run"].rsplit("/", 1)[1])} for side in ("parent","child")]
                 for row in record["workflows"] if row["child"] == "success" and row["parent"] == "failure"]
    else:
        pairs = record["run_evidence"]
    inventory = HERE / "pending-episodes" / name / "all-pr-workflow-runs.json"
    if inventory.exists():
        observed = json.loads(inventory.read_text())["runs"]
        selected = {r["id"] for r,_ in pairs}
        paths = {r["path"] for r in observed["fault"] if r["id"] in selected}
        for path in sorted({r["path"] for r in observed["fault"]} - paths):
            before = [r for r in observed["fault"] if r["path"] == path and r["conclusion"] == "failure"]
            after = [r for r in observed["repair"] if r["path"] == path and r["conclusion"] == "success"]
            if len(before) == len(after) == 1:
                pairs.append([{"id": before[0]["id"]}, {"id": after[0]["id"]}])
    task = dict(id=name, repo=repo, pr=record["pr"], bad=record["parent"], fix=record["child"])
    runs = dict(fault=[a for a,b in pairs], repair=[b for a,b in pairs])
    with tempfile.TemporaryDirectory() as folder:
        patch = Path(folder) / "reference.patch"
        with patch.open("wb") as output:
            subprocess.run(git + ["diff", "--binary", task["bad"], task["fix"]], stdout=output, check=True)
        assemble((task, source, patch, runs, {}, 0), HERE / "pending-episodes")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("name")
    stage(parser.parse_args().name)
