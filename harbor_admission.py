"""Admit a versioned Harbor task only after matching all three offline controls."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

import workflow_scope
from failure_signatures import signature
from replay import save

UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
HEX_ADDR_RE = re.compile(r"\b0x[0-9a-f]{6,16}\b", re.I)
ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
TMP_DIR_RE = re.compile(r"/tmp/(?:tmp(?:\.[A-Za-z0-9_]{6,16}|[a-z0-9_]{6,12})|pytest-of-[^/\s]+/pytest-\d+)(?=/|\b)")


def normalize_diagnostic(text):
    return TMP_DIR_RE.sub(
        "/tmp/<TMP>",
        HEX_ADDR_RE.sub("<HEX>", UUID_RE.sub("<UUID>", ANSI_RE.sub("", text))),
    )


def job_indices(plan, path, name):
    matches = []
    bare_names = []
    for index, job in enumerate(plan):
        if job["path"] != path:
            continue
        values = [value for value in job["matrix"].values() if value]
        label = job["name"]
        if name == label:
            bare_names.append(index)
        rendered = label + " (" + ", ".join(values) + ")" if values else label
        if name == rendered:
            matches.append(index)
    return matches or bare_names


def omit_historical_timeouts(plan, candidates):
    excluded = {}
    kept = set()
    for candidate in candidates:
        for wf in candidate["workflows"]:
            for job in wf.get("fault_jobs", []):
                if job["conclusion"] == "timed_out":
                    matches = job_indices(plan, wf["workflow"], job["name"])
                    if len(matches) != 1:
                        raise ValueError("cannot uniquely identify historical timeout: " + job["name"])
                    excluded[matches[0]] = {"path": wf["workflow"], "job": job["name"], "id": job["id"],
                                             "job_key": plan[matches[0]]["job"], "matrix": plan[matches[0]]["matrix"],
                                             "reason": "historical_timeout"}
                else:
                    kept.update(job_indices(plan, wf["workflow"], job["name"]))
    if kept.intersection(excluded):
        raise ValueError("conflicting historical timeout evidence")
    return [job for i, job in enumerate(plan) if i not in excluded], list(excluded.values())


def job_expectations(plan, candidates):
    failures = {}
    for c in candidates:
        for wf in c["workflows"]:
            if not wf.get("fault_jobs") or not wf.get("repair_jobs"):
                raise ValueError("incomplete historical job inventory: "+wf["workflow"])
            for j in wf["fault_jobs"]:
                if j["conclusion"] in ("success", "timed_out", "skipped", "cancelled"):
                    continue
                if j["conclusion"]!="failure":
                    raise ValueError("unresolved historical job conclusion: "+str(j["conclusion"]))
                linked = [m["right_job"] for m in wf.get("jobs", []) if m["wrong_job"] == j["id"]]
                if not linked and j["id"] == c["target_job"]["wrong_job"]:
                    linked = [c["target_job"].get("right_job")]
                repair = [r for r in wf["repair_jobs"] if
                          (r["id"] in linked if linked else r["name"] == j["name"])]
                if len(repair) != 1 or repair[0]["conclusion"] != "success":
                    raise ValueError("historical repair job is missing, ambiguous or unsuccessful: "+j["name"])
                matches = job_indices(plan, wf["workflow"], j["name"])
                if len(matches)!=1:
                    raise ValueError("ambiguous historical job: "+j["name"])
                i,=matches
                log=j.get("log")
                if not log: raise ValueError("missing historical log")
                raw=gzip.decompress(Path(log).read_bytes())
                if hashlib.sha256(raw).hexdigest()!=j.get("log_sha256"):
                    raise ValueError("historical log digest mismatch")
                parts=j.get("signatures") or (c.get("signatures",[]) if j["id"]==c["target_job"]["wrong_job"] else [])
                parts=parts or signature(raw.decode(errors="replace"),c.get("changed",{}))
                historic = raw.decode(errors="replace")
                parts = [[fragment for fragment in group if fragment and fragment in historic] for group in parts]
                if not parts or not all(parts):
                    raise ValueError("missing specific diagnostic for "+j["name"])
                step_names={s["name"] for s in j["steps"] if s.get("conclusion")=="failure"}
                indices=[k for k,s in enumerate(plan[i]["steps"]) if s["kind"]=="run" and s["name"] in step_names]
                if len(indices)!=1:
                    raise ValueError("cannot bind historical failed step: "+j["name"])
                new=dict(job=j["id"],repair_job=repair[0]["id"],step=indices[0],fragments=parts,log_sha256=j["log_sha256"])
                if str(i) in failures and failures[str(i)]!=new:
                    raise ValueError("conflicting historical runs")
                failures[str(i)]=new
    if not failures: raise ValueError("no identified historical failure")
    return failures


def assess_side(side, wanted, plan, jobs, cfg):
    f = jobs / (side + ".json")
    if not f.exists():
        return "evaluating"
    result = json.loads(f.read_bytes())
    if result.get("state") != "scored":
        return side + "_execution_error"
    if result.get("reward") != wanted:
        return side + "_unexpected_reward"
    logs = Path(result["result"]).parent / "verifier"
    for i, p in enumerate(plan):
        historical = cfg["failures"].get(str(i)) if side == "nop" else None
        code = int((logs / f"job-{i}.exit").read_text())
        if (code != 0) != bool(historical):
            return side + "_unexpected_job_outcome"
        last = int((logs / f"job-{i}.last-step").read_text())
        expected = [k for k, s in enumerate(p["steps"]) if s["kind"] == "run"]
        if last != (historical["step"] if historical else expected[-1]):
            return side + "_step_mismatch"
        for k in expected:
            if k > last:
                break
            if not (logs / f"job-{i}-step-{k}.log").is_file():
                return side + "_step_missing"
        if historical:
            message = (logs / f"job-{i}-step-{last}.log").read_text(errors="replace")
            norm_message = normalize_diagnostic(message)
            if not all(fragment in message or normalize_diagnostic(fragment) in norm_message
                       for group in historical["fragments"] for fragment in group):
                return "historical_diagnostic_mismatch"
    return "ok"


def assess_controls(task, jobs, cfg):
    plan=json.loads((task/"workflow-plan.json").read_bytes())
    coverage = cfg["coverage"]
    if coverage.get("scope_sha256"):
        raw = (task/"workflow-scope.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != coverage["scope_sha256"]:
            return "scope_digest_mismatch"
        omitted = {(j["path"], j["job_key"], workflow_scope.encoded(j["matrix"]))
                   for j in coverage.get("excluded_jobs", []) if j.get("reason") == "historical_timeout"}
        try:
            workflow_scope.verify_translation(json.loads(raw), plan, "right", omitted)
        except ValueError:
            return "coverage_incomplete"
    if not plan or not cfg["failures"] or {p["path"] for p in plan}!=set(cfg["coverage"]["required"]):
        return "coverage_incomplete"
    for side,wanted in (("nop",0),("oracle",1),("developer",1)):
        outcome = assess_side(side, wanted, plan, jobs, cfg)
        if outcome != "ok":
            return outcome
    return "accepted"


def finalize(task,jobs,cfg,campaign):
    existing=[jobs/(side+".json") for side in ("nop","oracle","developer") if (jobs/(side+".json")).exists()]
    if not existing: return
    try:
        status=assess_controls(task,jobs,cfg)
    except (OSError,KeyError,ValueError) as exc:
        save(jobs/"admission.json",dict(status="incomplete_evidence",reason=str(exc)));return
    if status=="evaluating": return
    record=dict(repository=cfg["repository"],wrong=cfg["fault"],right=cfg["repair"],status=status,
                task=str(task),controls=str(jobs),image=cfg["image"],coverage=cfg["coverage"],
                reference_patch_sha256=cfg["developer_patch_sha256"])
    save(jobs/"admission.json",record)
    if status!="accepted": return
    path=campaign/"accepted"/cfg["repository"].replace("/","__")/(cfg["repair"]+".json")
    path.parent.mkdir(parents=True,exist_ok=True)
    # Link a complete file atomically; two fault pairs can share one repair SHA.
    with tempfile.NamedTemporaryFile(dir=path.parent,mode="w") as tmp:
        json.dump(record,tmp,indent=2);tmp.flush()
        try: os.link(tmp.name,path)
        except FileExistsError: pass
