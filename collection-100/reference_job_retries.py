"""Distinguish same-SHA retries of the historical failure gate from unrelated retried jobs."""
from collect import ROOT,load,save

def audit():
    recent=ROOT/"recent-90d"
    references=load(recent/"job-execution-audit.json")
    histories=load(recent/"workflow-retry-audit.json")
    by_task={}
    for row in histories:
        if row.get("same_head_failure_then_success"):
            by_task.setdefault(row["id"],[]).append(row)
    rows=[]
    for ref in references:
        name=ref["id"]
        targets={(r.get("reference_run"),r["job"]):r for r in ref["job_results"]}
        evidence=[]
        for history in by_task.get(name,[]):
            if history["head_sha"]!=ref["reference"]:
                continue
            proof=load(ROOT/history["proof"])
            for change in proof["observed_changes"]:
                if (change["from_conclusion"],change["to_conclusion"])!=("failure","success"):
                    continue
                before_id,after_id=change["from_job"],change["to_job"]
                before,=[j for a in proof["attempts"] if a["attempt"]==change["from_attempt"] for j in a["jobs"] if j["id"]==before_id]
                after,=[j for a in proof["attempts"] if a["attempt"]==change["to_attempt"] for j in a["jobs"] if j["id"]==after_id]
                target=targets.get((history["run_id"],change["job"]))
                previous_failed={s["name"] for s in before["steps"] if s["conclusion"]=="failure"}
                subsequent_success={s["name"] for s in after["steps"] if s["conclusion"]=="success"}
                common=sorted(set(target["failed_steps"]) & previous_failed & subsequent_success) if target else []
                evidence.append(dict(workflow=history["workflow"],run=history["run_id"],job=change["job"],
                                     before=before_id,after=after_id,from_attempt=change["from_attempt"],to_attempt=change["to_attempt"],
                                     required_job=target is not None,repeated_original_failed_step_names=common,
                                     observed_before_failed_steps=sorted(previous_failed),proof=history["proof"]))
        if evidence:
            rows.append(dict(id=name,reference=ref["reference"],changes=evidence))
    summary=dict(audited_references=len(references),references_with_any_job_failure_then_success=len(rows),
                 references_with_same_required_job=sum(any(x["required_job"] for x in r["changes"]) for r in rows),
                 references_with_same_required_step_name=sum(any(x["repeated_original_failed_step_names"] for x in r["changes"]) for r in rows),
                 scope="Same workflow run and exact later commit. Matching a GitHub step name does not establish the same underlying test failure or rule out runner drift.")
    save(recent/"reference-job-retries.json",dict(summary=summary,records=rows))
    print(summary)
if __name__=="__main__":
    audit()
