"""Bind additional PR workflow jobs and logs to the failing and fixed revisions."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import re
from urllib.parse import quote
from zipfile import ZipFile
from collect import ROOT, api, load, save
from collect_episodes import archived
from record_checkout import git_head_command, match_logged_sha

def capture(task_id):
    folder = ROOT / "tasks" / task_id
    truth = load(folder / "ground-truth.json")
    task = load(folder / "task.json")
    dest = folder / "regression-workflows"
    dest.mkdir(exist_ok=True)
    slug = task["repository"]["repo"]
    api_base = f"repos/{slug}"
    selected = set(truth["states"]["repair"])
    assert len(selected) == truth["selected_workflows"]
    expected = load(folder / "pr-run-identity.json")
    assert expected["verified"] and truth["all_runs_inventoried"]
    requests = [(phase, run) for phase in ("fault","repair")
                for run in truth["all_pr_runs"][phase] if run["path"] not in selected]
    def evidence(item):
        phase, brief = item
        path, rid = brief["path"], brief["id"]
        assert re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml",path)
        run = api(f"{api_base}/actions/runs/{rid}")
        assert run["head_sha"] == truth[phase] and run["path"] == path and run["conclusion"] == brief["conclusion"]
        assert run["head_branch"] == expected["expected_branch"] and run["head_repository"]["id"] == expected["expected_fork"]
        assert expected["opened"] <= run["created_at"] <= expected["closed"]
        if run["pull_requests"]:
            assert int(truth["pr"].rsplit("/",1)[1]) in [pr["number"] for pr in run["pull_requests"]]
        jobs=[]
        for page in range(1,100):
            reply=api(f"{api_base}/actions/runs/{rid}/attempts/{run['run_attempt']}/jobs?per_page=100&page={page}")
            jobs.extend(reply["jobs"])
            if len(jobs)==reply["total_count"]:break
            assert reply["jobs"]
        assert len(jobs)==reply["total_count"]
        config = api(f"{api_base}/contents/{quote(path)}?ref={run['head_sha']}")
        raw = base64.b64decode(config["content"])
        assert hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()==config["sha"]
        file = dest/phase/path
        file.parent.mkdir(exist_ok=True,parents=True);file.write_bytes(raw)
        row=dict(phase=phase,path=path,run_id=rid,url=run["html_url"],event=run["event"],head=run["head_sha"],attempt=run["run_attempt"],
                 conclusion=run["conclusion"],pr_head_config=str(file.relative_to(dest)),config_sha256=hashlib.sha256(raw).hexdigest(),
                 jobs=[dict(id=j["id"],name=j["name"],conclusion=j["conclusion"],steps=[dict(name=s["name"],conclusion=s["conclusion"]) for s in j["steps"]]) for j in jobs])
        if any(j["steps"] and j["conclusion"]!="skipped" for j in jobs):
            row["logs"] = archived(dict(run,repo=slug),dest)
            row["checkout_observations"]={}
            if row["logs"]["status"]=="archived":
                with ZipFile(dest/row["logs"]["file"]) as z:
                    for member in z.namelist():
                        if "/" in member or not member.endswith(".txt"):continue
                        lines=z.read(member).decode(errors="replace").splitlines()
                        shas=[m[1] for i,line in enumerate(lines[:-1]) if git_head_command.search(line) for m in [match_logged_sha(lines[i+1])] if m]
                        if shas:row["checkout_observations"][member]=shas
        return row
    with ThreadPoolExecutor(3) as pool: rows=list(pool.map(evidence,requests))
    save(dest/"inventory.json",dict(task=task_id,pr=truth["pr"],selected=sorted(selected),other_runs=rows))
    print(task_id,len(rows),"additional workflow runs,",sum("logs" in r and r["logs"]["status"]=="archived" for r in rows),"raw archives",flush=True)

if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("id");capture(p.parse_args().id)
