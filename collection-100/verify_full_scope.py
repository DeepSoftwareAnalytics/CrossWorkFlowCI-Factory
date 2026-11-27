"""Look for an actual common green commit when more PR workflows failed than were originally selected."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
import re
from collect import ROOT, api, load, save
from archive_nearest import archive

def inspect(a):
    folder=ROOT/"tasks"/a["id"]
    g=load(folder/"ground-truth.json")
    if not (g["additional_fault_failures"] or g["fault_failures_without_later_green"] or g["any_failure_at_reference"]):
        return None
    r=dict(id=a["id"],original_reference=g["repair"],pr=g["pr"],pending_reason=None)
    if len(a["branches"])!=1 or a["status"] not in ("earlier_joint_green_found","verified_nearest_observed_joint_green"):
        return dict(r,pending_reason="incomplete PR branch evidence")
    branch=tuple(a["branches"][0])
    slug=load(folder/"task.json")["repository"]["repo"]
    prefix="repos/"+slug
    number=g["pr"].rsplit("/",1)[1]
    def pages(url,key=None):
        rows=[]
        for i in range(1,101):
            data=api(url+("" if i==1 and not key else "&page="+str(i)))
            if key:
                if not data or key not in data:raise RuntimeError("run inventory unavailable: "+url)
                data=data[key]
            if not isinstance(data,list):raise RuntimeError("commit inventory unavailable: "+url)
            rows.extend(data)
            if len(data)<100:return rows
        raise RuntimeError("pagination truncated")
    def inventory(sha):
        runs=pages(prefix+f"/actions/runs?head_sha={sha}&event=pull_request&per_page=100","workflow_runs")
        statuses={}
        for run in sorted(runs,key=lambda x:x["id"]):
            if (run["head_sha"]==sha and run["event"]=="pull_request" and ((run["head_repository"] or {}).get("full_name"),run["head_branch"])==branch and (not run["pull_requests"] or any(str(p["number"])==number for p in run["pull_requests"]))):
                statuses[run["path"]]=dict(conclusion=run["conclusion"],url=run["html_url"])
        return statuses
    try:
        seq=[x["sha"] for x in pages(prefix+"/pulls/"+number+"/commits?per_page=100")]
        initial=inventory(g["fault"])
        required=set(a["workflow_files"])|{p for p,v in initial.items() if v["conclusion"]=="failure"}
        checked=[]
        for sha in seq[seq.index(g["fault"])+1:]:
            states=inventory(sha)
            required.update(p for p,v in states.items() if v["conclusion"]=="failure")
            checked.append(dict(commit=sha,red=sorted(p for p,v in states.items() if v["conclusion"]=="failure"),missing_or_not_green=sorted(p for p in required if states.get(p,{}).get("conclusion")!="success")))
            if checked[-1]["missing_or_not_green"]:continue
            if not all(re.fullmatch(r"\.github/workflows/[\w.-]+\.ya?ml",p) for p in required):
                return dict(r,pending_reason="non-file check needs attribution",observations=checked)
            accepted=dict(a,nearest_sha=sha,workflow_files=sorted(required),examined=[dict(commit=sha,workflows={p:states[p] for p in required})])
            dest=folder/"full-scope-reference"/sha
            archive(accepted,destination=dest)
            return dict(r,reference=sha,workflow_files=sorted(required),observations=checked,proof=str((dest/"ground-truth.json").relative_to(ROOT)),local_replay="pending")
        return dict(r,pending_reason="no later observed same-branch commit jointly passed every observed failing workflow",workflow_files=sorted(required),observations=checked)
    except Exception as exc:
        return dict(r,pending_reason="lookup or archival incomplete",error=str(exc))

if __name__=="__main__":
    cohort=ROOT/"recent-90d"
    with ThreadPoolExecutor(4) as pool: rows=[r for r in pool.map(inspect,load(cohort/"nearest-joint-green.json")) if r]
    save(cohort/"full-scope-references.json",rows)
    print(len(rows),"broader-scope candidates examined", Counter(r["pending_reason"] or "archived" for r in rows))
