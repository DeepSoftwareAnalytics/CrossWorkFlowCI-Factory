"""Run reviewed upstream workflows on owned evaluation forks and retain both attempts."""
import os
import base64
import fcntl
import gzip
import hashlib
import json
import re
import subprocess
import time
from pathlib import Path

from workflow_yaml import load_workflow
from job_matching import descriptors, replay_target

ROOT = Path(os.environ.get("HARDCI_STATE_DIR", Path(__file__).resolve().parent / "state")).expanduser().resolve()
SOURCE = Path(os.environ.get("HARDCI_ARCHIVE_DIR", ROOT / "archive")).expanduser().resolve()
STATE = ROOT / "runs"
OWNER = os.environ.get("HARDCI_OWNER", "")
# Installed only by the hosted verifier; local evidence readers also import this module.
before_api_request = None


def save(path, obj):
    from tempfile import NamedTemporaryFile
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile("w",dir=path.parent,prefix="."+path.name+"-",delete=False) as stream:
        tmp=Path(stream.name)
        try:
            json.dump(obj,stream,ensure_ascii=False,indent=2)
            stream.write("\n")
            stream.flush()
            tmp.replace(path)
        finally:
            tmp.unlink(missing_ok=True)


def record_backoff(delay):
    pause = ROOT / "api-backoff.json"
    with (ROOT / "api-backoff.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        previous = json.loads(pause.read_bytes())["until"] if pause.exists() else 0
        save(pause, dict(until=max(previous, time.time() + max(60, delay))))


def api(endpoint, data=None, method=None, raw=False, missing=False, accept=None):
    pause=ROOT/"api-backoff.json"
    if pause.is_file():
        until=json.loads(pause.read_bytes())["until"]
        if until>time.time():
            raise RuntimeError(f"GitHub rate limit backoff until {int(until)}")
    args = ["gh", "api", "--allow-escape-sequences", endpoint]
    if accept:
        args += ["-H", "Accept: " + accept]
    if method:
        args += ["-X", method]
    if data is not None:
        args += ["--input", "-"]
    for n in range(4):
        if before_api_request is not None:
            before_api_request(endpoint)
        res = subprocess.run(args, input=json.dumps(data).encode() if data is not None else None,
                             capture_output=True, timeout=100)
        if res.returncode == 0:
            return res.stdout if raw else json.loads(res.stdout or b"null")
        error = res.stderr.decode(errors="replace")
        if re.search(r"rate limit|HTTP 429|abuse detection",error,re.I):
            retry=re.search(r"retry[- ]after[:\s]+(\d+)(?:\s*(minutes?|seconds?))?",error,re.I)
            delay=int(retry[1])*(60 if retry[2] and retry[2].lower().startswith("min") else 1) if retry else 300
            record_backoff(delay)
            raise RuntimeError("GitHub rate limit backoff") from None
        if missing and "HTTP 404" in error:
            return None
        if not re.search(r"EOF|connection reset|TLS handshake timeout|HTTP 50[234]", error):
            break
        time.sleep(2**n)
    raise RuntimeError(f"{endpoint}: {error.strip()[:260]}")


def next_submission(task, receipts, result):
    if "wrong" not in receipts:
        return "wrong"
    if "right" in receipts or result.get("status") in ("accepted","excluded"):
        return None
    wrong=result.get("sides",{}).get("wrong",{})
    if (result.get("wrong")==task["wrong"] and result.get("right")==task["right"]
            and wrong.get("state")=="completed" and wrong.get("matched") is True
            and wrong.get("head")==receipts["wrong"]["head"]):
        return "right"
    return None


def submission_recipe(task, recipe):
    if recipe["fork"].split("/")[0].casefold() == OWNER.casefold():
        return recipe
    upstream = task["repository"].lower().replace("/", "-")
    return dict(recipe, fork=f"{OWNER}/hardci-{upstream}")


def submit(task, recipe, folder, verified_fork=None):
    receipt_path=folder/"submission.json"
    result=json.loads(receipt_path.read_bytes()) if receipt_path.exists() else {}
    verdict_path=folder/"result.json"
    verdict=json.loads(verdict_path.read_bytes()) if verdict_path.exists() else {}
    side=next_submission(task,result,verdict)
    if side is None:
        return
    recipe = submission_recipe(task, recipe)
    repo, fork = task["repository"], recipe["fork"]
    if any(row["fork"].casefold() != fork.casefold() for row in result.values()):
        raise RuntimeError("Archive the partial replay before submitting under a new account")
    base = "repos/" + fork
    assert fork.split("/")[0] == OWNER and fork.split("/")[1].startswith(("cwci-","hardci-"))
    meta = verified_fork if verified_fork and "permissions" in verified_fork else api(base)
    assert meta["full_name"].lower() == fork.lower()
    assert meta["parent"]["full_name"].lower() == repo.lower() and meta["permissions"]["push"]
    if verified_fork is None:
        assert api(base + "/actions/permissions")["enabled"]
    assert api(base + "/actions/permissions/workflow")["default_workflow_permissions"] == "read"
    source = "repos/" + repo
    workflow = task["workflows"][0]["workflow"]
    local=folder/"upstream.yml"
    data=local.read_bytes() if local.is_file() else b""
    if not data:
        key=repo+recipe["snapshot"]+workflow
        blob_cache=ROOT/"upstream"/(hashlib.sha256(key.encode()).hexdigest()+".json")
        if blob_cache.is_file():
            stored=json.loads(blob_cache.read_bytes())
            if stored and stored.get("sha")==recipe["blob"] and stored.get("encoding")=="base64":
                data=base64.b64decode(stored["content"])
    if hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()!=recipe["blob"]:
        current=api(f"{source}/contents/{workflow}?ref={recipe['snapshot']}")
        data=base64.b64decode(current["content"])
        assert current["sha"]==recipe["blob"]==hashlib.sha1(f"blob {len(data)}\0".encode()+data).hexdigest()
    yml=data.decode()
    # Replace only the event stanza. Both source trees run exactly the same jobs.
    new, count = re.subn(r"(?m)^on:[^\n]*\n(?:[ \t]+[^\n]*\n|\n)*",
                         'on:\n  push:\n    branches: ["hardci300-*"]\n\n', yml, count=1)
    parsed, actual = [load_workflow(t) for t in (yml,new)]
    assert count == 1 and {k:v for k,v in parsed.items() if k!="on"} == {k:v for k,v in actual.items() if k!="on"}
    assert actual["on"] == {"push":{"branches":["hardci300-*"]}}
    folder.mkdir(parents=True, exist_ok=True)
    (folder/"upstream.yml").write_text(yml)
    (folder/"replay.yml").write_text(new)
    entry={"path":Path(workflow).name,"mode":"100644","type":"blob","content":new}
    prepared=result.get("wrong",{})
    payload_sha=hashlib.sha256(new.encode()).hexdigest()
    suite=prepared.get("workflow_tree") if (
        prepared.get("fork")==fork and prepared.get("workflow")==workflow
        and prepared.get("workflow_sha256")==payload_sha) else None
    if not suite:
        suite=api(base+"/git/trees",{"tree":[entry]})["sha"]
    stamp={"name":"HardCI","email":"hardci@users.noreply.github.com","date":"2026-01-01T00:00:00Z"}
    original=task[side]
    commit=api(f"{source}/git/commits/{original}")
    item={"path":".github/workflows","mode":"040000","type":"tree","sha":suite}
    tree=api(base+"/git/trees",{"base_tree":commit["tree"]["sha"],"tree":[item]})["sha"]
    branch=f"hardci300-{task['wrong'][:10]}-{task['right'][:10]}-{recipe['blob'][:8]}-{side}"
    head=api(base+"/git/commits",dict(tree=tree,parents=[original],message=branch,
                                      author=stamp,committer=stamp))["sha"]
    ref=base+"/git/ref/heads/"+branch
    prior=api(ref,missing=True)
    if prior is None:
        api(base+"/git/refs",{"ref":"refs/heads/"+branch,"sha":head})
    else:
        assert prior["object"]["sha"]==head, "Existing branch has another tree"
    result[side]=dict(branch=branch,head=head,original=original,source_tree=commit["tree"]["sha"],
                      replay_tree=tree,workflow=workflow,fork=fork,snapshot=recipe["snapshot"],
                      workflow_tree=suite,workflow_sha256=payload_sha)
    save(receipt_path,result)


def clean(text):
    text=re.sub(r"\x1b\[[0-9;]*[a-zA-Z]", "", text)
    # Hosted checkouts use the evaluation fork's repository name in these two
    # segments. Keep the complete path within the checkout and the diagnostic.
    text=re.sub(r"/home/runner/work/([A-Za-z0-9_.-]+)/\1/", "<workspace>/",text)
    return re.sub(r"(?<= object at )0x[0-9a-fA-F]+","<address>",text)


def match_diagnostics(lines, needles):
    normalized=[[clean(part) for part in terms] for terms in needles]
    first=normalized[0]
    for i,line in enumerate(lines):
        if not all(s in line for s in first):
            continue
        if "#test_" in first[0] and len(normalized)==2:
            if (not i or i+1>=len(lines) or not re.search(r"(?:^|\s)\d+\)\s+(?:Error|Failure):\s*$",lines[i-1])
                    or not line.rstrip().endswith(first[0]) or not all(s in lines[i+1] for s in normalized[1])):
                continue
            return [line,lines[i+1]]
        # For a test heading followed by an exception require one local block.
        # A list of independent FAILED pytest lines may occur anywhere in the report.
        context=lines if all("FAILED" in terms for terms in normalized) else lines[i:i+24]
        hits=[next((other for other in context if all(s in other for s in terms)),None) for terms in normalized]
        if all(hits):
            return hits
    return []


def job_text(path,repo,job_id):
    if not path.exists():
        path.write_bytes(gzip.compress(api(f"repos/{repo}/actions/jobs/{job_id}/logs",raw=True),mtime=0))
    return clean(gzip.decompress(path.read_bytes()).decode(errors="replace"))


def alternative_pytest_failure(history,current,changed):
    # Require the full parameterized case, source assertion and traceback location
    # on both runs. A shared short summary by itself can hide different failures.
    strip_time=re.compile(r"^\d{4}-\d\d-\d\dT\S+Z\s?")
    def sections(lines):
        result={};section=None
        for raw in lines:
            line=strip_time.sub("",raw).strip()
            header=re.fullmatch(r"_{3,}\s+(.+?)\s+_{3,}",line)
            if header:
                section=result.setdefault(header[1],set())
            elif line.startswith(("===","FAILED ")):
                section=None
            elif section is not None and (line.startswith((">","E ")) or re.search(r"\.py:\d+: AssertionError$",line)):
                section.add(line)
        return result
    def key_difference(section):
        values={}
        for line in section:
            m=re.match(r"^E\s+([-+]) (\{.*\})$",line)
            if not m:
                continue
            try:
                value=json.loads(m[2])
            except ValueError:
                continue
            if m[1] in values or not isinstance(value,dict):
                return None
            values[m[1]]=value
        if len(values)==2 and values["-"].keys()!=values["+"].keys():
            return dict(missing=sorted(values["-"].keys()-values["+"].keys()),extra=sorted(values["+"].keys()-values["-"].keys()))
        return None
    old=sections(history);new=sections(current)
    summary=re.compile(r"\bFAILED\s+(\S+::\S+) - (.+)")
    observed={m[0] for line in current if (m:=summary.search(line))}
    for line in history:
        match=summary.search(line)
        if not match or match[0] not in observed:
            continue
        path,case=match[1].split("::",1)
        if not any(p==path or p.endswith("/"+path) for p in changed):
            continue
        keys=[case.replace("::","."),case.split("::")[-1]]
        for k in keys:
            shared=old.get(k,set()) & new.get(k,set())
            assertion=next((s for s in sorted(shared) if re.match(r">\s*assert\s",s)),None)
            location=next((s for s in sorted(shared) if s.startswith(path+":") and s.endswith(": AssertionError")),None)
            detail=next((s for s in sorted(shared) if s.startswith("E ") and len(s)>30 and "..." not in s[:90]),None)
            if assertion and location and detail:
                return dict(case=match[1],summary=match[0],assertion=assertion,location=location,detail=detail[:280])
            if assertion and location:
                delta=key_difference(old[k])
                if delta and delta==key_difference(new[k]):
                    return dict(case=match[1],summary=match[0],assertion=assertion,location=location,json_key_difference=delta)
    return None


def matrix_cause(workflow,failed,cancelled):
    for job_id,definition in workflow.get("jobs",{}).items():
        strategy=definition.get("strategy",{})
        matrix=strategy.get("matrix",{})
        if definition.get("name") or str(strategy.get("fail-fast","true")).lower()!="true" or len(matrix)!=1:
            continue
        dimension,values=next(iter(matrix.items()))
        if dimension in ("include","exclude") or not isinstance(values,list) or not all(re.fullmatch(r"[A-Za-z0-9_.-]+",str(v)) for v in values):
            continue
        names={f"{job_id} ({v})":str(v) for v in values}
        if failed not in names or cancelled not in names or failed==cancelled:
            continue
        labels={name:re.sub(r"^(?=\d)","_",re.sub(r"[^A-Za-z0-9_]","_",val)) for name,val in names.items()}
        if len(set(labels.values()))==len(names):
            return job_id+"."+labels[failed]
    return None


def other_failures(task,row,job,all_jobs,directory):
    from failure_signatures import signature
    workflow=task["workflows"][0]
    expected={j["name"]:j for j in workflow["jobs"]}
    if any(j["conclusion"]=="failure" and j["name"] not in expected for j in all_jobs):
        historical=directory/"historical-matrix.json"
        if not historical.exists():
            rid=workflow["wrong_run"].rstrip("/").split("/")[-1]
            ep=f"repos/{task['repository']}/actions/runs/{rid}"
            attempt=workflow.get("wrong_attempt")
            if not attempt:
                attempt=api(ep)["run_attempt"]
            save(historical,api(f"{ep}/attempts/{attempt}/jobs?per_page=100"))
        for j in json.loads(historical.read_text())["jobs"]:
            steps=[s["name"] for s in j["steps"] if s["conclusion"]=="failure"]
            if j["conclusion"]=="failure" and steps:
                expected.setdefault(j["name"],dict(wrong_job=j["id"],steps=steps))
    details=[]
    for current in all_jobs:
        if current["id"]==job["id"] or current["conclusion"]=="success":
            continue
        old=expected.get(current["name"])
        item=dict(job=current["name"],matched=False)
        details.append(item)
        if current["conclusion"]=="cancelled":
            workflow=load_workflow((directory.parents[1]/"replay.yml").read_text())
            cause=matrix_cause(workflow,job["name"],current["name"])
            if cause:
                annotations=directory/f"annotations-{current['id']}.json"
                if not annotations.exists():
                    data=api(f"repos/{row['fork']}/check-runs/{current['id']}/annotations?per_page=100",missing=True)
                    save(annotations,data or [])
                message=f'The strategy configuration was canceled because "{cause}" failed'
                if any(a.get("annotation_level")=="failure" and a.get("path")==".github" and a.get("start_line")==1 and a.get("message")==message for a in json.loads(annotations.read_bytes())):
                    item.update(matched=True,conclusion="cancelled",new_job=current["id"],cause_job=job["id"],
                                coverage="matrix_fail_fast",annotation=message)
            continue
        if (not old or current["conclusion"]!="failure" or
                not all(any(s["name"]==step and s["conclusion"]=="failure" for s in current["steps"]) for step in old["steps"])):
            continue
        history=job_text(directory/f"historical-{old['wrong_job']}.log.gz",task["repository"],old["wrong_job"])
        observed=job_text(directory/f"job-{current['id']}.log.gz",row["fork"],current["id"])
        sig=signature(history,task.get("changed",{}))
        hits=match_diagnostics(observed.splitlines(),sig) if sig else []
        if not hits:
            for line in history.splitlines():
                if "FAILED " in line and "::" in line:
                    alt=signature(line)
                    if alt:
                        hits=match_diagnostics(observed.splitlines(),alt)
                        if hits:
                            break
        item.update(historical_job=old["wrong_job"],new_job=current["id"],matched=bool(hits),diagnostics=hits)
    return details


def unittest_failure_block(text, needles):
    if not needles or not needles[0][0].startswith("test_"):
        return None
    lines=text.splitlines()
    hits=match_diagnostics(lines,needles)
    if len(hits)!=2:
        return None
    first,last=lines.index(hits[0]),lines.index(hits[1],lines.index(hits[0]))
    block=[re.sub(r"^\d{4}-\S+Z\s?", "", line).rstrip() for line in lines[first:last+1]]
    if not re.match(r"^(FAIL|ERROR): test_",block[0]) or not re.match(r"^\w*(?:Error|Exception): .+",block[-1]):
        return None
    if any(re.match(r"^(FAIL|ERROR): ",line) for line in block[1:]):
        return None
    trace=[(line.strip(),block[i+1].strip()) for i,line in enumerate(block[:-1])
           if re.search(r'File "<workspace>/tests/[^"]+", line \d+, in ',line) and i+1<len(block)-1]
    frames=[]
    for i,line in enumerate(block[:-1]):
        if not line.lstrip().startswith('File "'):
            continue
        frame=re.fullmatch(r'\s*File "<workspace>/([^"]+)", line (\d+), in (.+)',line)
        if not frame or i+1>=len(block)-1 or not block[i+1].startswith("    "):
            frames=[]
            break
        path,number,function=frame.groups()
        frames.append(dict(path=path,line=int(number),function=function,statement=block[i+1].strip()))
    return dict(test=block[0],trace=trace,error=block[-1],frames=frames) if trace else None


def same_unittest_failure(original,observed,changed):
    if not original or not observed or (original["test"],original["error"])!=(observed["test"],observed["error"]):
        return False
    if original["trace"]==observed["trace"]:
        return True
    # PR merge commits can shift a test line. Bind the entire call chain and the
    # exact throwing line in changed implementation code before allowing that shift.
    before,after=original["frames"],observed["frames"]
    if len(before)!=len(after) or sum(not f["path"].startswith("tests/") for f in before)<2:
        return False
    if before[-1]["path"] not in changed or before[-1]["path"].startswith("tests/"):
        return False
    for old,new in zip(before,after):
        if old["path"].startswith("tests/"):
            old=dict(old,line=new["line"])
        if old!=new:
            return False
    return True


def pytest_exception_evidence(text,changed):
    """Bind a concrete pytest exception to the test, source call and repository stack."""
    lines=[re.sub(r"^\d{4}-\S+Z ", "", line).rstrip() for line in text.splitlines()]
    summaries={}
    for line in lines:
        match=re.fullmatch(r"FAILED (\S+\.py)::(test_\S+) - (\w+(?:Error|Exception): .{12,600})",line)
        if match:
            summaries.setdefault(match[2],set()).add((match[1],match[3]))
    evidence={}
    for i,line in enumerate(lines):
        header=re.fullmatch(r"_+ (test_\S+) _+",line)
        if not header or len(summaries.get(header[1],()))!=1:
            continue
        path,error=next(iter(summaries[header[1]]))
        frames=[];call=None
        for detail in lines[i+1:i+251]:
            if detail.startswith(("____","====")):
                break
            if call is None and detail.startswith("> "):
                call=detail[1:].strip()
            frame=re.fullmatch(r"([\w./-]+\.py):(\d+):(?: in (\S+))?",detail)
            if frame and not frame[1].startswith("/"):
                frames.append(frame.groups())
            if re.fullmatch(r"E\s+"+re.escape(error),detail):
                if (call and len(frames)>=2 and frames[0][0]==path and
                        any(f[0] in changed and f[0]!=path for f in frames[1:])):
                    node=path+"::"+header[1]
                    evidence[node]=dict(test=node,call=call,trace=frames,error=error,
                                        summary=f"FAILED {node} - {error}")
                break
    return evidence


def inspect(task, recipe, folder, recent=None):
    receipts=json.loads((folder/"submission.json").read_text())
    if "target_job" in task:
        m={"wrong_job":task["target_job"]["wrong_job"],"steps":task["target_job"]["steps"]}
        log_path=Path(task["original_log"])
    else:
        m=json.loads((SOURCE/task["evidence"]/"material.json").read_text())
        log_path=SOURCE/task["evidence"]/"failed-job.log.gz"
    original=clean(gzip.decompress(log_path.read_bytes()).decode(errors="replace"))
    wf = task["workflows"][0]
    has_renames = any(j.get("rename_proof") for j in wf["jobs"])
    replay_jobs = wf["jobs"]
    if has_renames:
        frozen = load_workflow((folder/"replay.yml").read_bytes())
        definitions = descriptors(frozen)
    proof_version = 4 if has_renames else 3
    needles=recipe["diagnostics"][task["right"]]
    if (len(needles)==1 and needles[0][-1]=="cannot find symbol") or "#test_" in needles[0][0]:
        from failure_signatures import signature
        needles=signature(original,task["changed"])
        assert needles and not (len(needles)==1 and needles[0][-1]=="cannot find symbol"), "historical log lacks a specific failure diagnostic"
    assert match_diagnostics(original.splitlines(),needles), "historical signature does not bind a failure block"
    verdict={}
    prev_path=folder/"result.json"
    previous=json.loads(prev_path.read_bytes()).get("sides",{}) if prev_path.is_file() else {}
    for side in ("wrong","right"):
        if side not in receipts:
            continue
        row=receipts[side]
        base="repos/"+row["fork"]
        saved=previous.get(side,{})
        # Bind a completed verdict to this exact submitted head and pinned attempt.
        alternate=verdict.get("wrong",{}).get("matrix_reproduction") if side=="right" else None
        if (saved.get("state")=="completed" and saved.get("head")==row["head"] and saved.get("attempt")
                and saved.get("proof_version")==proof_version and (not alternate or saved.get("matrix_success_job")==alternate["job"])):
            verdict[side]=saved
            continue
        prior=(recent or {}).get(previous.get(side,{}).get("id"))
        if prior and (prior["head_sha"],prior["path"],prior["head_branch"],prior["event"])==(row["head"],row["workflow"],row["branch"],"push"):
            matches=[prior]
        else:
            runs=api(f"{base}/actions/runs?head_sha={row['head']}&event=push&per_page=100")["workflow_runs"]
            matches=[r for r in runs if r["path"]==row["workflow"] and r["head_branch"]==row["branch"] and r["head_sha"]==row["head"]]
        if len(matches)!=1:
            timeout=time.time()-(folder/"submission.json").stat().st_mtime>1800
            verdict[side]={"state":"completed" if timeout or matches else "awaiting_run",
                           "conclusion":"missing_or_ambiguous_run","matched":False}
            continue
        r=matches[0]
        info=dict(state=r["status"],conclusion=r["conclusion"],url=r["html_url"],id=r["id"],attempt=r["run_attempt"],head=row["head"],proof_version=proof_version)
        verdict[side]=info
        if r["status"]!="completed":
            continue
        d=folder/side/f"attempt-{r['run_attempt']}"
        save(d/"run.json",r)
        jobs_file=d/"jobs.json"
        js=json.loads(jobs_file.read_bytes()) if jobs_file.exists() else {}
        if not js.get("jobs") or not all(j.get("run_id")==r["id"] and j.get("run_attempt")==r["run_attempt"] for j in js["jobs"]):
            js=api(f"{base}/actions/runs/{r['id']}/attempts/{r['run_attempt']}/jobs?per_page=100")
        assert len(js["jobs"])==js["total_count"]
        save(d/"jobs.json",js)
        if has_renames:
            replay_jobs = [replay_target(j, definitions, js["jobs"]) for j in task["workflows"][0]["jobs"]]
        if any(j is None for j in replay_jobs) or len({j["name"] for j in replay_jobs}) != len(replay_jobs):
            info.update(matched=False, reason="target check has no unique definition in replay workflow")
            continue
        target=next(j for j in replay_jobs if j["wrong_job"]==m["wrong_job"])
        expected=[j for j in js["jobs"] if j["name"]==target["name"]]
        state="success" if side=="right" else "failure"
        info["matched"]=False
        if len(expected)!=1 or r["conclusion"]!=state:
            continue
        job=expected[0]
        if side=="wrong" and job["conclusion"]=="cancelled":
            wf=load_workflow((folder/"replay.yml").read_text())
            siblings=[j for j in js["jobs"] if j["conclusion"]=="failure" and matrix_cause(wf,j["name"],job["name"])]
            original_block=unittest_failure_block(original,needles)
            pytest_blocks=pytest_exception_evidence(original,task["changed"]) if needles[0][0]=="FAILED" else {}
            if (original_block or pytest_blocks) and len(siblings)==1:
                sibling=siblings[0]
                observed=job_text(d/f"job-{sibling['id']}.log.gz",row["fork"],sibling["id"])
                observed_block=unittest_failure_block(observed,needles)
                if pytest_blocks:
                    reproduced=pytest_exception_evidence(observed,task["changed"])
                    common=next((node for node in sorted(pytest_blocks) if reproduced.get(node)==pytest_blocks[node]),None)
                    if common:
                        original_block=observed_block=pytest_blocks[common]
                if ((original_block and original_block.get("summary") and original_block==observed_block) or
                        same_unittest_failure(original_block,observed_block,task.get("changed",{}))):
                    info["matrix_reproduction"]=dict(target=job["name"],job=sibling["name"],job_id=sibling["id"],
                                                     failure=original_block,replayed_failure=observed_block)
                    job=sibling
        if job["conclusion"]!=state or not all([s["conclusion"] for s in job["steps"] if s["name"]==step]==[state] for step in target["steps"]):
            continue
        log=d/(f"job-{job['id']}.log.gz" if "matrix_reproduction" in info else "job.log.gz")
        if not log.exists():
            log.write_bytes(gzip.compress(api(f"{base}/actions/jobs/{job['id']}/logs",raw=True),mtime=0))
        lines=clean(gzip.decompress(log.read_bytes()).decode(errors="replace")).splitlines()
        if side=="wrong":
            hits=match_diagnostics(lines,needles)
            matrix_failure=info.get("matrix_reproduction",{}).get("replayed_failure",{})
            if not hits and matrix_failure.get("summary"):
                hits=match_diagnostics(lines,[[matrix_failure["summary"]]])
            if not hits:
                other=alternative_pytest_failure(original.splitlines(),lines,task.get("changed",{}))
                if other:
                    hits=[other["summary"]]
                    info["alternative_failure"]=other
            info["diagnostics"]=hits
            mapped_task = dict(task, workflows=[dict(task["workflows"][0], jobs=replay_jobs)])
            peers=other_failures(mapped_task,row,job,js["jobs"],d) if hits else []
            info["other_failed_jobs"]=peers
            info["matched"]=bool(hits) and all(j["matched"] for j in peers)
        else:
            info["matched"]=all(j["conclusion"]=="success" for j in js["jobs"])
            for check in replay_jobs:
                actual = [j for j in js["jobs"] if j["name"] == check["name"]]
                if len(actual) != 1 or not all(
                    [s["conclusion"] for s in actual[0]["steps"] if s["name"] == step] == ["success"]
                    for step in check["steps"]
                ):
                    info["matched"] = False
            if alternate:
                peer=[j for j in js["jobs"] if j["name"]==alternate["job"]]
                info["matched"]=info["matched"] and len(peer)==1 and all(
                    any(s["name"]==step and s["conclusion"]=="success" for s in peer[0]["steps"]) for step in target["steps"])
                if info["matched"]:
                    info["matrix_success_job"]=alternate["job"]
    status="in_flight"
    if "right" not in receipts and verdict.get("wrong",{}).get("state")=="completed" and not verdict["wrong"].get("matched"):
        status="excluded"
        verdict["right"]=dict(state="not_submitted",reason="wrong commit did not reproduce the required failure")
    elif all(verdict.get(s,{}).get("state")=="completed" for s in ("wrong","right")):
        status="accepted" if all(verdict[s]["matched"] for s in ("wrong","right")) else "excluded"
    save(folder/"result.json",dict(status=status,repository=task["repository"],wrong=task["wrong"],right=task["right"],sides=verdict))
    return status
