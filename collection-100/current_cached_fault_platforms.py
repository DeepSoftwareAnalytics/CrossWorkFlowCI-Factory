"""Inspect cached failed-run job inventories before provisioning offline replay environments."""
from collections import Counter
from pathlib import Path
import re
from collect import ROOT,load,save
from audit import cached
out=ROOT/"current-review"
history=out/"history"
reviews={(r["fault"],r["success"]) for r in load(out/"difficulty-decisions.json")}
records=[]
for hfile in sorted(history.glob("*.json")):
    h=load(hfile)
    if h.get("decision") not in ("existing_archive_for_scope_review","new_archive_for_scope_review"):
        continue
    fault,success=h["fault"],h["success"]
    if (fault,success) in reviews: continue
    point=next((x for x in h["observations"] if x["sha"]==fault),None)
    if not point: continue
    missing=[]
    collection=[]
    for path,ids in point.get("failed_run_ids",{}).items():
        for rid in ids:
            page=cached(f"repos/{h['repository']}/actions/runs/{rid}/jobs?per_page=100")
            if not page or not page.get("jobs") or len(page["jobs"])!=page.get("total_count"):
                missing.append([path,rid]);continue
            for j in page["jobs"]:
                if j["conclusion"]!="failure":continue
                if j.get("run_id")!=rid or j.get("head_sha") not in (None,fault):
                    missing.append([path,rid]);continue
                labels=j.get("labels",[])
                runner=" ".join(labels).lower()
                if re.search(r"windows|macos|darwin",runner):category="nonlinux"
                elif "self-hosted" in runner:category="self_hosted_review"
                elif re.search(r"ubuntu|linux|debian",runner):category="linux"
                else:category="unknown"
                collection.append(dict(workflow=path,run=rid,attempt=j.get("run_attempt"),job_id=j["id"],name=j["name"],labels=labels,
                     category=category,steps=[s["name"] for s in j.get("steps",[]) if s.get("conclusion")=="failure"]))
    categories={j['category'] for j in collection}
    paths={j['workflow'] for j in collection if j['steps']}
    expected=set(point.get('failed_run_ids',{}))
    if "nonlinux" in categories:stage="check_required_nonlinux"
    elif missing or not expected or paths!=expected or len(paths)<2 or "unknown" in categories:stage="incomplete_jobs_or_platform"
    elif "self_hosted_review" in categories:stage="check_self_hosted"
    else:stage="all_observed_failed_jobs_linux"
    records.append(dict(repository=h["repository"],task=h.get("task_id"),fault=fault,success=success,status=stage,targets=sorted(expected),missing=missing,jobs=collection))
counts=dict(Counter(r["status"] for r in records))
save(out/"cached-fault-platforms.json",dict(counts=counts,records=records,scope="Latest cached attempt for identified failed runs. Timings, permitted failures, all attempts and passing regression matrix require separate proof."))
print(counts)
for r in records:
 if r['status']=='all_observed_failed_jobs_linux' and len(r['jobs'])<=4: print(r['repository'],r['fault'][:9],len(r['targets']),len(r['jobs']))
