"""Bind each selected Actions run to the PR that was open when the push occurred."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
import csv
import hashlib
import re
from zipfile import ZipFile
from collect import ROOT, api, load, save

def checkout_proof(run, pr):
    slug=pr["base"]["repo"]["full_name"]
    folder=ROOT/"tasks"/(slug.replace("/","__")+"-"+str(pr["number"]))
    return folder/"pr-identity-archives"/(str(run["id"])+".json")

def archive_checkout(run, pr):
    from collect_episodes import archived
    path=checkout_proof(run,pr)
    slug=pr["base"]["repo"]["full_name"]
    inventory=archived(dict(run,repo=slug),path.parent)
    if inventory["status"]!="archived":
        return
    evidence=[]
    pattern=re.compile(r"\[command\][^\n]*?git [^\n]*?fetch [^\n]*?\+([a-f0-9]{40}):refs/remotes/pull/(\d+)/merge")
    with ZipFile(path.parent/inventory["file"]) as z:
        for member in z.namelist():
            if "/" in member or not member.endswith(".txt"):continue
            text=z.read(member).decode(errors="replace")
            if ("Syncing repository: "+slug).casefold() not in text.casefold():continue
            for sha,number in set(pattern.findall(text)):
                if int(number)!=pr["number"]:continue
                parents=[x["sha"] for x in api(f"repos/{slug}/git/commits/{sha}").get("parents",[])]
                if len(parents)==2 and parents[1]==run["head_sha"]:
                    evidence.append(dict(member=member,merge=sha,parents=parents))
    if evidence:
        save(path,dict(run=run["id"],number=pr["number"],head=run["head_sha"],archive=inventory,evidence=evidence))

def binding(run, pr):
    if not run or not pr or run.get("event")!="pull_request":
        return "missing_evidence"
    ids={p["number"] for p in run.get("pull_requests") or []}
    if ids:
        return "explicit_pr" if pr["number"] in ids else "different_pr"
    repo=pr.get("head",{}).get("repo") or {}
    run_repo=run.get("head_repository") or {}
    if not repo.get("id") or not run_repo.get("id") or not run.get("head_branch"):
        proof=checkout_proof(run,pr)
        if proof.is_file():
            item=load(proof)
            archive=item["archive"]
            if (item["run"],item["number"],item["head"])==(run["id"],pr["number"],run["head_sha"]) and item["evidence"]:
                assert hashlib.sha256((proof.parent/archive["file"]).read_bytes()).hexdigest()==archive["sha256"]
                return "archived_pr_merge_ref"
        return "missing_branch_identity"
    if (pr["head"]["ref"],repo["id"])!=(run["head_branch"],run_repo["id"]):
        return "different_branch_or_fork"
    dates=[pr.get("created_at"),run.get("created_at"),pr.get("closed_at") or pr.get("merged_at")]
    if not all(dates):
        return "missing_dates"
    opened,created,closed=(datetime.fromisoformat(s.replace("Z","+00:00")) for s in dates)
    return "branch_fork_and_open_interval" if opened<=created<=closed else "outside_pr_lifetime"

confirmed={"explicit_pr","branch_fork_and_open_interval","archived_pr_merge_ref"}
def inspect(row):
    folder=ROOT/"tasks"/row["id"]
    t=load(folder/"task.json")
    slug=t["repository"]["repo"]
    pr=api(f"repos/{slug}/pulls/"+row["pr"].rsplit("/",1)[1])
    runs=[]
    for w in t["workflow_runs"]:
        remote=api(f"repos/{slug}/actions/runs/{w['id']}")
        status=binding(remote,pr)
        if status=="missing_branch_identity" and remote.get("head_branch")==pr.get("head",{}).get("ref"):
            archive_checkout(remote,pr)
            status=binding(remote,pr)
        if remote and (remote.get("head_sha")!=w["head_sha"] or remote.get("path")!=w["workflow"]):
            status="different_sha_or_workflow"
        runs.append(dict(run=w["id"],phase=w["phase"],workflow=w["workflow"],head_sha=w["head_sha"],binding=status,
                         observed_fork=(remote.get("head_repository") or {}).get("id"),observed_branch=remote.get("head_branch"),created=remote.get("created_at")))
    ok=bool(runs and all(r["binding"] in confirmed for r in runs))
    record=dict(id=t["id"],pr=row["pr"],verified=ok,expected_fork=(pr.get("head",{}).get("repo") or {}).get("id"),
                expected_branch=pr.get("head",{}).get("ref"),opened=pr.get("created_at"),closed=pr.get("closed_at"),runs=runs)
    save(folder/"pr-run-identity.json",record)
    return record

def audit():
    recent=ROOT/"recent-90d"
    rows=list(csv.DictReader((recent/"catalog.csv").open()))
    with ThreadPoolExecutor(6) as pool:
        records=list(pool.map(inspect,rows))
    by_event=defaultdict(set)
    for item in records:
        for r in item["runs"]:
            by_event[r["run"]].add(item["id"])
    duplicates={str(run):sorted(names) for run,names in by_event.items() if len(names)>1}
    summary=dict(standard_prs=len(records),verified=sum(r["verified"] for r in records),
                 needs_review=[r["id"] for r in records if not r["verified"]],shared_run_ids=duplicates)
    save(recent/"pr-run-identity-summary.json",summary)
    print("standard PRs",len(records),"confirmed",summary["verified"],"held",summary["needs_review"],"shared run IDs",len(duplicates))
if __name__=="__main__":
    audit()
