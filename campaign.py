"""Schedule and reconcile bounded GitHub Actions replays on owned public forks."""
import argparse
import base64
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import fcntl
import hashlib
import json
import math
import re
import time
from pathlib import Path

from workflow_yaml import load_workflow
from replay import OWNER, ROOT, SOURCE, STATE, api, inspect, next_submission, save, submission_recipe, submit
from difficulty import assess
from evidence import freeze
from commit_range import MAX_COMMITS_DEFAULT, MAX_COMMITS_STREAK, compare_reason, file_reason
from patch_size import collected_before_change, effective_lines, line_minimum

TARGET=300
MAX_ACTIVE=6
VERIFY_WORKERS=6
CACHE=ROOT/"upstream"
TRANSIENT=re.compile(r"EOF|timed out|timeout|HTTP 50[234]|connection reset|connection refused|rate limit|HTTP 429",re.I)


class Ineligible(Exception):
    pass


def read(path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def cached(key, fetch):
    path=CACHE/(hashlib.sha256(key.encode()).hexdigest()+".json")
    if path.exists():
        return read(path)
    obj=fetch()
    save(path,obj)
    return obj


def local_range(repo, wrong, right):
    folder = ROOT/"harvest"/"source-diffs"/repo.replace("/", "__")/(wrong+"_"+right)
    record = read(folder/"index.json", {})
    if ((record.get("repo"), record.get("wrong"), record.get("right")) == (repo, wrong, right)
            and record.get("ancestry") == "git merge-base --is-ancestor"
            and isinstance(record.get("has_merge"), bool)):
        return folder, record
    return folder, {}


def github_range(repo, wrong, right, fetch, *, max_commits=MAX_COMMITS_DEFAULT):
    endpoint = f"repos/{repo}/compare/{wrong}...{right}"
    key = repo+wrong+right+"/files"
    compare = cached(key, lambda: fetch(endpoint))
    def page(n):
        path = f"{endpoint}?per_page=100&page={n}"
        return cached(path, lambda: fetch(path))
    return compare, compare_reason(compare, page, max_commits=max_commits)


def check_range(task):
    repo, wrong, right = task["repository"], task["wrong"], task["right"]
    max_commits = MAX_COMMITS_STREAK if (task.get("fail_streak", 1) >= 2 or task.get("seesaw")) else MAX_COMMITS_DEFAULT
    _, record = local_range(repo, wrong, right)
    if record:
        reason = file_reason(record["files"], record["has_merge"],
                             total_changes=record.get("total_changes"),
                             total_commits=record.get("total_commits"),
                             max_commits=max_commits)
    else:
        _, reason = github_range(repo, wrong, right, api, max_commits=max_commits)
    if reason:
        raise Ineligible(reason)


def vet(text):
    cfg=load_workflow(text)
    if not isinstance(cfg,dict) or not cfg.get("jobs"):
        raise Ineligible("unusable workflow")
    if re.search(r"secrets\s*[.\[]|\bid-token\b|self-hosted|pull_request_target|\bdeploy\b|\bpublish\b|gh\s+(?:pr|release)|git\s+push|github\.token|GH_TOKEN|GITHUB_TOKEN|schedule.*cron|\brandom versions\b",text,re.I):
        raise Ineligible("external integration, privileged, or non-deterministic workflow")
    # A concurrency group may mention a PR number purely to isolate runs.
    # Examine execution fields for dependencies on the upstream event context.
    execution=json.dumps({k:v for k,v in cfg.items() if k not in ("on","name","concurrency","run-name")})
    if re.search(r"github\.event(?:\.|\[)|github\.event_name|github\.repository(?:_owner)?\b|github\.base_ref|github\.ref\s*[!=]|github\.ref_name\s*[!=]|github\.head_ref(?!\s*!=\s*['\"]bump-version)",execution,re.I):
        raise Ineligible("event-dependent execution")
    events=cfg.get("on",[])
    if isinstance(events,str):
        events=[events]
    if not set(events).intersection({"pull_request","push","workflow_call"}):
        raise Ineligible("no program CI trigger")
    permissions=[cfg.get("permissions",{})]
    count=0
    for job in cfg["jobs"].values():
        if not isinstance(job,dict) or not job.get("steps") or "environment" in job:
            raise Ineligible("requires reusable workflow resolution or environment")
        permissions.append(job.get("permissions",{}))
        matrix=job.get("strategy",{}).get("matrix",{})
        if not isinstance(matrix,dict) or any(not isinstance(v,list) for v in matrix.values()):
            raise Ineligible("runtime-generated matrix")
        os=job.get("runs-on")
        if not isinstance(os,str):
            raise Ineligible("nonstandard runner")
        dimension=re.fullmatch(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}",os.strip())
        runners=matrix.get(dimension[1],[]) if dimension else [os]
        if not runners or any(not re.fullmatch(r"ubuntu-(?:latest|22\.04|24\.04)",str(v)) for v in runners):
            raise Ineligible("not a standard Linux matrix")
        if any(not isinstance(v,dict) or "runs-on" in v or "os" in v and v["os"] not in runners for v in matrix.get("include",[])):
            raise Ineligible("custom matrix runners")
        count+=math.prod(len(v) for k,v in matrix.items() if k not in {"include","exclude"})+len(matrix.get("include",[]))
        for step in job["steps"]:
            action=step.get("uses","")
            if action and not re.fullmatch(r"(?:actions/(?:checkout|setup-python|setup-node|setup-go|setup-java|cache|upload-artifact|download-artifact)(?:/[\w-]+)?|astral-sh/setup-uv|hynek/(?:setup-cached-uv|build-and-inspect-python-package)|re-actors/alls-green|ruby/setup-ruby|shivammathur/setup-php|pnpm/action-setup|Swatinem/rust-cache|dtolnay/rust-toolchain)@[a-zA-Z0-9_.-]+",action,re.I):
                raise Ineligible("action needs separate workflow review")
            if action.startswith("actions/checkout") and any(k in step.get("with",{}) for k in ("ref","repository","path","token","ssh-key")):
                raise Ineligible("alternate checkout needs explicit mapping")
    if any(p!="read-all" and (not isinstance(p,dict) or any(v not in ("read","none") for v in p.values())) for p in permissions):
        raise Ineligible("workflow requests write permissions")
    if count>12:
        raise Ineligible("full current matrix exceeds batch capacity")
    return count


def prepare(t,explicit):
    wf=t["workflows"][0]["workflow"]
    meta=cached(t["repository"],lambda:api("repos/"+t["repository"]))
    slug=meta["full_name"]
    if meta.get("private") or meta.get("archived") or meta.get("stargazers_count",0)<=100:
        raise Ineligible("requires an active public repository with over 100 stars")
    if t["right"] in explicit:
        return explicit[t["right"]]
    snap=cached(slug+"/snapshot",lambda:api("repos/"+slug+"/commits/"+meta["default_branch"])["sha"])
    content=cached(slug+snap+wf,lambda:api(f"repos/{slug}/contents/{wf}?ref={snap}"))
    cost=vet(base64.b64decode(content["content"]).decode())
    owner,name=slug.lower().split("/")
    existing=api(f"repos/{OWNER}/cwci-{name}",missing=True)
    if existing and (existing.get("parent") or {}).get("full_name","").lower()==slug.lower():
        fork=existing["full_name"]
    else:
        fork=f"{OWNER}/hardci-{owner}-{name}"
    return dict(fork=fork,snapshot=snap,blob=content["sha"],jobs_upper_bound=cost,
                diagnostics={t["right"]:t["signatures"]})


def provision(t,recipe):
    fork=recipe["fork"]
    if fork.split("/")[0].casefold() != OWNER.casefold():
        raise RuntimeError("Evaluation fork owner differs from the configured account")
    meta=api("repos/"+fork,missing=True)
    if not meta:
        assert fork.startswith(OWNER+"/hardci-")
        meta=api("repos/"+t["repository"]+"/forks",{"name":fork.split("/")[1],"default_branch_only":True})
        if meta["full_name"].lower()!=fork.lower():
            raise Ineligible("another fork exists, do not change it")
    if not meta["fork"] or (meta.get("parent") or {}).get("full_name","").lower()!=t["repository"].lower():
        raise Ineligible("fork parent mismatch")
    if not api("repos/"+fork+"/actions/permissions")["enabled"]:
        api("repos/"+fork+"/actions/permissions",{"enabled":True},method="PUT")
        if not api("repos/"+fork+"/actions/permissions")["enabled"]:
            raise Ineligible("fork Actions are disabled")
    if api("repos/"+fork+"/actions/secrets")["total_count"]!=0:
        raise Ineligible("use a clean evaluation fork")
    return meta


def advance(t,r,recent=None):
    sub=STATE/t["right"]
    receipts=read(sub/"submission.json",{})
    if next_submission(t,receipts,read(sub/"result.json",{})):
        meta = provision(t,r)
        submit(t,r,sub,verified_fork=meta)
    return inspect(t,r,sub,recent)


def foreign_receipts(receipts):
    return any(row["fork"].split("/")[0].casefold() != OWNER.casefold() for row in receipts.values())


def cycle():
    from scan_workflow_runs import STORE
    if (STORE / "pause.json").exists() or (ROOT / "harbor-intake" / "policy.json").exists():
        return 60
    if api("user")["login"].casefold() != OWNER.casefold():
        raise RuntimeError("Active GitHub account differs from verifier owner")
    tasks={t["right"]:t for t in read(ROOT/"inventory.json",[])}
    options=read(ROOT/"alternatives.json",{})
    for path in (ROOT/"harvest"/"pairs").glob("*/*/candidate.json"):
        t=read(path)
        s=t["right"]
        if s in tasks and t["wrong"]==tasks[s]["wrong"] and t["workflows"][0]["workflow"]!=tasks[s]["workflows"][0]["workflow"]:
            options.setdefault(s,[]).append(t)
        else:
            tasks.setdefault(s,t)
    explicit={k:r for r in read(ROOT/"workflows.json", []) for k in r["diagnostics"]}
    for t in read(SOURCE/"data/tasks.json", []):
        if t["right"] in explicit:
            tasks[t["right"]]=dict(t,level="reviewed")
    for path in (ROOT/"plans").glob("*.json"):
        t=read(path)
        tasks[path.stem]=t
    for t in tasks.values():
        if t.get("level")=="reviewed":
            t["previously_reviewed"]=True
            t["level"]="difficulty_review_required"
    for sha,v in read(ROOT/"difficulty-reviews.json",{}).items():
        if sha in tasks and tasks[sha]["wrong"]==v["wrong"]:
            if v.get("decision")=="excluded":
                tasks.pop(sha)
            elif v.get("decision")=="reviewed":
                tasks[sha].update(level="reviewed",category=v["category"],difficulty_evidence=v["reason"],
                                  dependency_chain=v.get("dependency_chain", []))
                if v.get("suppression_review"):
                    tasks[sha]["suppression_review"]=v["suppression_review"]
    prior_pairs = set(read(ROOT/"collection-policy-history.json", {}).get("prior_pairs", []))
    def meets_size(t):
        return effective_lines(t["changed"]) >= line_minimum(t["repository"], t["wrong"], t["right"], prior_pairs)
    tasks={s:assess(t) for s,t in tasks.items() if meets_size(t)
           if not re.search(r"\bexploit\b|\bCVE-\d|\bvulnerabilit(?:y|ies)\b|\bsecurity (?:fix(?:es)?|patch(?:es)?|advisory)\b|authentication bypass",
                            (t.get("title") or "")+" "+str(t.get("changed",{})),re.I)}
    reviewed={"reviewed","evidence_rule_reviewed"}
    for t in tasks.values():
        if collected_before_change(t["repository"], t["wrong"], t["right"], prior_pairs):
            continue
        chain = t.get("dependency_chain", [])
        if t.get("level") in reviewed and not (
                isinstance(chain, list) and all(isinstance(node, str) and node.strip() for node in chain)
                and len({node.strip().casefold() for node in chain}) >= 3):
            t["level"] = "dependency_review_required"
    outcomes=read(ROOT/"decisions.json",{})
    recipes=read(ROOT/"recipes.json",{})
    done={}; active=[]; blocked=[]; pending=[]
    delayed_active=0
    foreign=set()
    for sha,t in tasks.items():
        previous=read(STATE/sha/"result.json",{})
        if previous.get("status") in ("accepted","excluded"):
            done[sha]=previous
        elif foreign_receipts(read(STATE/sha/"submission.json",{})):
            foreign.add(sha)
            continue
        elif outcomes.get(sha,{}).get("terminal") and outcomes[sha].get("option_count",0)>=len(options.get(sha,[])) and not (outcomes[sha].get("reason") in ("action needs separate workflow review","not a standard Linux matrix","no program CI trigger","event-dependent execution") and outcomes[sha].get("version")!=3):
            blocked.append(sha)
        elif outcomes.get(sha,{}).get("retry_after",0)>time.time():
            if (STATE/sha/"submission.json").exists():
                delayed_active+=1
            continue
        elif (STATE/sha/"submission.json").exists():
            active.append(sha)
        else:
            pending.append(sha)
    accepted={s for s,d in done.items() if d["status"]=="accepted" and tasks[s]["level"] in reviewed}
    remaining=TARGET-sum((STATE/s/"evidence"/"index.json").exists() for s in accepted)
    if remaining<=0:
        pending=[]
    pending.sort(key=lambda s:(s not in explicit,tasks[s]["level"] not in reviewed,not tasks[s].get("previously_reviewed"),
                                sum(tasks[k]["repository"]==tasks[s]["repository"] for k in accepted),s))
    budget=api("rate_limit")["resources"]["core"]
    if budget["remaining"]<100:
        return max(60,budget["reset"]-int(time.time())+15)
    polling_only=budget["remaining"]<180
    if polling_only:
        pending=[]
    pair_limit=MAX_ACTIVE
    # Reconcile the least recently checked receipts first, including pre-existing batches.
    def last_checked(sha):
        result=STATE/sha/"result.json"
        return result.stat().st_mtime if result.exists() else 0
    selected=sorted(active,key=last_checked)[:pair_limit]
    # Pending entries that fail inexpensive checks immediately yield their slot.
    for sha in pending[:35]:
        if len(selected)+delayed_active>=min(pair_limit,remaining):
            break
        try:
            check_range(tasks[sha])
            if sha not in recipes:
                last=None
                for task in [tasks[sha],*options.get(sha,[])]:
                    try:
                        if not meets_size(task):
                            raise Ineligible("below effective line threshold for this commit pair")
                        if task["wrong"] != tasks[sha]["wrong"]:
                            check_range(task)
                        recipes[sha]=prepare(task,explicit)
                        chosen=dict(task)
                        for field in ("level","category","difficulty_evidence","dependency_chain"):
                            if tasks[sha].get(field) is not None:
                                chosen[field]=tasks[sha][field]
                        tasks[sha]=chosen
                        break
                    except Ineligible as exc:
                        last=exc
                if sha not in recipes:
                    raise last or Ineligible("no usable workflow evidence")
            recipes[sha]=submission_recipe(tasks[sha],recipes[sha])
            save(ROOT/"plans"/(sha+".json"),tasks[sha])
            if outcomes.get(sha,{}).get("terminal"):
                outcomes.pop(sha,None)
            selected.append(sha)
        except Exception as exc:
            note=str(exc)
            term=isinstance(exc,Ineligible) or "HTTP 404" in note
            outcomes[sha]=dict(terminal=term,reason=note[:300],retry_after=time.time()+300,version=3,option_count=len(options.get(sha,[])))
    save(ROOT/"recipes.json",recipes)
    save(ROOT/"decisions.json",outcomes)
    seen_forks=set(); batch=[]
    stages={sha:next_submission(tasks[sha],read(STATE/sha/"submission.json",{}),read(STATE/sha/"result.json",{}))
            for sha in selected}
    for sha in sorted(selected,key=lambda s:stages[s]!="right"):
        r=recipes.get(sha) or explicit.get(sha)
        if not r:
            continue
        if stages[sha] is not None:
            if polling_only:
                continue
            if r["fork"] in seen_forks:
                continue
            seen_forks.add(r["fork"])
        batch.append((sha,r))
    with ThreadPoolExecutor(max_workers=min(VERIFY_WORKERS,pair_limit)) as pool:
        polling=Counter(r["fork"] for sha,r in batch if (STATE/sha/"result.json").exists())
        recent={}
        for fork,n in polling.items():
            if n>=2:
                rows=api(f"repos/{fork}/actions/runs?event=push&per_page=100")["workflow_runs"]
                recent[fork]={v["id"]:v for v in rows}
        futures={pool.submit(advance,tasks[sha],r,recent.get(r["fork"])):sha for sha,r in batch}
        for f in as_completed(futures):
            sha=futures[f]
            try:
                f.result()
            except Exception as exc:
                note=str(exc)
                count=outcomes.get(sha,{}).get("attempts",0)+1
                terminal=isinstance(exc,(AssertionError,Ineligible)) or ("HTTP 4" in note and not TRANSIENT.search(note))
                outcomes[sha]=dict(reason=note[:350],terminal=terminal,attempts=count,retry_after=time.time()+min(1800,60*count))
    save(ROOT/"decisions.json",outcomes)
    records={s:read(STATE/s/"result.json",{}) for s in tasks}
    passed=[]
    pending_materials={}
    for s,d in records.items():
        if d.get("status")!="accepted" or tasks[s]["level"] not in reviewed:
            continue
        try:
            check_range(tasks[s])
            freeze(tasks[s],STATE/s)
            passed.append(dict(tasks[s],verification=d))
        except Ineligible:
            continue
        except Exception as exc:
            pending_materials[s]=str(exc)[:260]
    save(ROOT/"pending-materials.json",pending_materials)
    save(ROOT/"accepted.json",passed[:TARGET])
    lines=["# GitHub Actions 实际复跑验收","",
           "| 仓库 | 类别 | 故障提交 | 修复提交 | 复跑记录 |","|---|---|---|---|---|"]
    for t in passed[:TARGET]:
        d=t["verification"]["sides"]
        lines.append(f"| {t['repository']} | {t['category']} | `{t['wrong'][:12]}` | `{t['right'][:12]}` | [故障端]({d['wrong']['url']}) · [修复端]({d['right']['url']}) · [本地回执](runs/{t['right']}/result.json) |")
    (ROOT/"TASKS.md").write_text("\n".join(lines)+"\n")
    summary=dict(timestamp=time.time(),target=TARGET,candidates=len(tasks),accepted=len(passed),
                 max_active_pairs=MAX_ACTIVE,current_pair_limit=pair_limit,verification_workers=min(VERIFY_WORKERS,pair_limit),
                 acceptance_by_review=dict(Counter(t["level"] for t in passed)),
                 passing_pairs_pending_materials=len(pending_materials),
                 replayed_pending_difficulty=sum(d.get("status")=="accepted" and tasks[s]["level"] not in reviewed for s,d in records.items()),
                 in_flight=sum(d.get("status")=="in_flight" and s not in foreign for s,d in records.items()),
                 verifier_account=OWNER, foreign_receipts_pending=len(foreign),
                 excluded_after_run=sum(d.get("status")=="excluded" for d in records.values()),
                 filtered_before_run=sum(outcomes.get(s,{}).get("terminal",False) and not (STATE/s/"submission.json").exists() for s in tasks),api_remaining=budget["remaining"])
    save(ROOT/"status.json",summary)
    print(json.dumps(summary),flush=True)
    if polling_only:
        return min(300,max(60,budget["reset"]-int(time.time())+15))
    if pending and batch and summary["in_flight"] + delayed_active < min(pair_limit, remaining):
        return 2
    return 45 if batch else 180


def queue_revision():
    paths=(ROOT/"harvest"/"queue-updated",ROOT/"difficulty-reviews.json",ROOT/"inventory.json")
    return tuple(p.stat().st_mtime_ns if p.exists() else 0 for p in paths)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--once",action="store_true")
    opts=parser.parse_args()
    import replay
    from scan_workflow_runs import ACCOUNT, reserve_request
    if not OWNER or ACCOUNT.casefold() != OWNER.casefold():
        parser.error("Set HARDCI_OWNER to the authenticated GitHub account.")
    ROOT.mkdir(parents=True, exist_ok=True)
    replay.before_api_request=reserve_request
    with (ROOT/"campaign.lock").open("w") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        while True:
            revision=queue_revision()
            try:
                delay=cycle()
            except Exception as e:
                print(type(e).__name__,str(e)[:350],flush=True)
                if opts.once:
                    raise
                delay=60
            if opts.once or len(read(ROOT/"accepted.json",[]))>=TARGET:
                break
            if delay==180 or delay==45:
                deadline=time.monotonic()+delay
                while queue_revision()==revision and time.monotonic()<deadline:
                    time.sleep(min(3,max(0,deadline-time.monotonic())))
            else:
                time.sleep(delay)
