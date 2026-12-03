"""Build per-repository leads from existing Actions run pages without network I/O."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode

from replay import ROOT, SOURCE, save
from harvest import STOP_WORDS, archived_response, inspect_pair

WINDOWS=SOURCE/"history/discovery"
REST=SOURCE/"rest"
OUT=ROOT/"harvest/cached-pairs"


def archived_runs(repo, windows):
    for window in windows:
        for page in range(1,(window["runs_read"]+99)//100+1):
            endpoint=f"repos/{repo}/actions/runs?"+urlencode(dict(created=window["window"],per_page=100,page=page))
            path=REST/(endpoint.replace("/","--").replace("?","__")+".json")
            if not path.is_file():
                continue
            yield from json.loads(path.read_bytes()).get("workflow_runs",[])


DEFAULT_BRANCHES = {"main", "master", "trunk", "develop", "dev", "staging", "production", "next", "canary", "gh-pages"}


def is_path_a_run(r, default_branch=""):
    ev = r.get("event")
    br = r.get("head_branch") or ""
    if not br or ev not in ("pull_request", "push"):
        return False
    is_def = br in DEFAULT_BRANCHES or (default_branch and br == default_branch) or br.startswith(("release/", "hotfix/"))
    if ev == "push" and is_def:
        return False
    if ev == "pull_request" and is_def and not r.get("pull_requests"):
        return False
    return True


def add_run(groups, repo, cutoff, r):
    default_branch = (r.get("repository") or {}).get("default_branch", "")
    if (r["created_at"][:10]<cutoff or not is_path_a_run(r, default_branch)
            or not r["path"].startswith(".github/workflows/")
            or (r.get("repository") or {}).get("full_name","").lower()!=repo.lower()):
        return
    origin=(r.get("head_repository") or {}).get("id")
    if not origin:
        return
    pr_numbers=tuple(sorted(pr["number"] for pr in r.get("pull_requests",[])))
    key=(r["workflow_id"],r["path"],r["event"],origin,r["head_branch"],pr_numbers)
    group=groups[key]
    previous=group.get(r["head_sha"])
    if previous and previous["id"]!=r["id"]:
        previous["ambiguous"]=True
    elif not previous or (not previous.get("ambiguous") and previous["updated_at"]<r["updated_at"]):
        group[r["head_sha"]]={k:r[k] for k in ("id","head_sha","updated_at","created_at","html_url",
            "conclusion","display_title","run_attempt","event","head_branch","path")}
        group[r["head_sha"]].update(repository={"full_name":repo}, pull_requests=[
            {"number": pr["number"], "base": {"ref": pr["base"]["ref"]}} for pr in r.get("pull_requests", [])
            if pr.get("base",{}).get("ref")])


def append_leads(repo,groups):
    leads=[]
    by_branch = defaultdict(lambda: defaultdict(dict))
    for (wid,wpath,event,origin,branch,prs),group in groups.items():
        rows=sorted(group.values(),key=lambda r:(r["created_at"],r["id"]))
        streak=[]
        for r in rows:
            if not r.get("ambiguous"):
                by_branch[(origin,branch,prs)][r["head_sha"]][(wid,wpath)] = r
            if r.get("ambiguous"):
                streak=[]
            elif r["conclusion"]=="failure":
                streak.append(r)
            elif r["conclusion"]=="success" and streak:
                if int(r.get("run_attempt") or 1) != 1:
                    # Passing run required manual re-run (run_attempt > 1) -> flaky workflow!
                    streak=[]
                    continue
                # Path A: immediate failure -> success transition
                last_f = streak[-1]
                leads.append(dict(workflow=dict(id=wid,path=wpath),wrong=last_f,right=r,
                                  fail_streak=len(streak),mining_path="path_a_pr_step"))
                # Path B: full multi-failure streak span F_1 -> S when developer struggled >= 2 attempts
                if len(streak) >= 2 and streak[0]["head_sha"] != last_f["head_sha"]:
                    leads.append(dict(workflow=dict(id=wid,path=wpath),wrong=streak[0],right=r,
                                      fail_streak=len(streak),mining_path="path_b_streak_span"))
                streak=[]
            else:
                streak=[]
    # Path C: Cross-Workflow Seesaw (c1: W1 fail & W2 pass -> c2: W1 pass & W2 fail -> c3: both pass)
    for _bkey, sha_map in by_branch.items():
        ordered_shas = sorted(sha_map.keys(), key=lambda s: min(r["created_at"] for r in sha_map[s].values()))
        for idx in range(len(ordered_shas) - 2):
            s1, s2, s3 = ordered_shas[idx], ordered_shas[idx + 1], ordered_shas[idx + 2]
            m1, m2, m3 = sha_map[s1], sha_map[s2], sha_map[s3]
            common = set(m1).intersection(m2).intersection(m3)
            if len(common) < 2:
                continue
            f1 = [w for w in common if m1[w]["conclusion"] == "failure" and m2[w]["conclusion"] == "success" and m3[w]["conclusion"] == "success" and int(m3[w].get("run_attempt") or 1) == 1]
            f2 = [w for w in common if m1[w]["conclusion"] == "success" and m2[w]["conclusion"] == "failure" and m3[w]["conclusion"] == "success" and int(m3[w].get("run_attempt") or 1) == 1]
            if f1 and f2:
                for w in f1:
                    leads.append(dict(workflow=dict(id=w[0],path=w[1]),wrong=m1[w],right=m3[w],
                                      seesaw=True,mining_path="path_c_seesaw"))
                for w in f2:
                    leads.append(dict(workflow=dict(id=w[0],path=w[1]),wrong=m2[w],right=m3[w],
                                      seesaw=True,mining_path="path_c_seesaw"))
    path=OUT/(repo.replace("/","__")+".json")
    existing=json.loads(path.read_bytes())["leads"] if path.is_file() else []
    def identity(row):
        return (row["workflow"]["id"],row["wrong"]["id"],row["right"]["id"])
    seen={identity(row) for row in existing}
    new=sorted((row for row in leads if identity(row) not in seen),key=lambda row:row["right"]["created_at"],reverse=True)
    if new:
        # Workers checkpoint a numeric cursor. Keep its existing prefix byte-for-byte equivalent.
        save(path,dict(repository=repo,leads=existing+new))
    return len(new)


def build(include_live=False):
    repos=defaultdict(list)
    for p in WINDOWS.glob("*.json"):
        doc=json.loads(p.read_bytes())
        if isinstance(doc,dict) and all(key in doc for key in ("repository","window","runs_read")):
            repos[doc["repository"]].append(doc)
    cutoff=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat()[:10]
    recent=defaultdict(lambda:defaultdict(dict))
    names={name.lower():name for name in repos}
    if include_live:
        for directory in (ROOT/"upstream",SOURCE/"data/api"):
            for path in directory.glob("*.json"):
                with path.open("rb") as stream:
                    if b'"workflow_runs"' not in stream.read(350):
                        continue
                    stream.seek(0)
                    doc=json.load(stream)
                for row in doc.get("workflow_runs",[]) if isinstance(doc,dict) else ():
                    name=(row.get("repository") or {}).get("full_name","")
                    if not re.fullmatch(r"[\w.-]+/[\w.-]+",name):
                        continue
                    repo=names.setdefault(name.lower(),name)
                    add_run(recent[repo],repo,cutoff,row)
    def index_repo(repo):
        groups=recent.get(repo,defaultdict(dict))
        for row in archived_runs(repo,repos.get(repo,())):
            add_run(groups,repo,cutoff,row)
        return append_leads(repo,groups)
    with ThreadPoolExecutor(max_workers=8) as pool:
        counts=list(pool.map(index_repo,set(repos)|set(recent)))
    print("new cached failure/success observations:",sum(counts),"repositories with new observations:",sum(bool(n) for n in counts),flush=True)


def prefilter(indexes=None, workers=6):
    logs={}
    from campaign import read
    paths={Path(t["source"]) for t in read(SOURCE/"data/candidates.json", []) if t.get("logs")}
    paths.update((WINDOWS.parent.parent/"tasks").glob("*/task.json"))
    for source in paths:
        if not source.is_file():
            continue
        task=json.loads(source.read_bytes())
        meta=task.get("repository",{})
        repo=meta.get("repo") if isinstance(meta,dict) else meta
        if not repo:
            continue
        for row in task.get("execution_logs",[]):
            if row.get("source")=="github_failed_job" and row.get("job_id") and row.get("file"):
                path=source.parent/row["file"]
                if path.is_file():
                    logs[(repo.lower(),str(row["job_id"]))]=path

    def local(endpoint,raw=False):
        if raw:
            m=re.fullmatch(r"repos/([^/]+/[^/]+)/actions/jobs/(\d+)/logs",endpoint)
            path=logs.get((m[1].lower(),m[2])) if m else None
            if path:
                with (gzip.open(path,"rb") if path.suffix==".gz" else path.open("rb")) as stream:
                    return stream.read()
        else:
            value=archived_response(endpoint)
            if value is not None:
                return value
        raise LookupError(endpoint)

    def process(path):
        doc=json.loads(path.read_bytes())
        for row in doc["leads"]:
            if STOP_WORDS.search(row["workflow"]["path"]):
                continue
            try:
                inspect_pair(doc["repository"],row["workflow"],row["wrong"],row["right"],fetch=local,meta=row)
            except LookupError:
                continue

    with ThreadPoolExecutor(max_workers=workers) as pool:
        list(pool.map(process, OUT.glob("*.json") if indexes is None else indexes))


def follow_scanned_repositories():
    import fcntl
    import time
    from campaign import VERIFY_WORKERS
    store = ROOT / "harvest" / "readonly-scan"
    progress = store / "evidence-progress.json"
    store.mkdir(parents=True, exist_ok=True)
    with (store / "evidence.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seen = json.loads(progress.read_bytes()) if progress.exists() else {}
        from harbor_intake import campaign_target_reached
        while True:
            if campaign_target_reached():
                return
            try:
                from campaign import read
                accepted = read(ROOT / "accepted.json", [])
                repos = sorted({task["repository"] for task in accepted})
                indexes = [OUT / (repo.replace("/", "__") + ".json") for repo in repos]
                stamps = {p: p.stat().st_mtime_ns for p in indexes if p.exists()}
                changed = [p for p, stamp in stamps.items() if seen.get(p.name) != stamp]
                if changed:
                    prefilter(indexes=changed, workers=VERIFY_WORKERS)
                    seen.update({p.name: stamps[p] for p in changed})
                    save(progress, seen)
                    print(f"Checked cached historical evidence for {len(changed)} repositories "
                          f"with up to {VERIFY_WORKERS} workers", flush=True)
            except Exception as exc:
                print(f"Local historical verification needs retry: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(30)


if __name__=="__main__":
    if "--follow-scanned" in sys.argv:
        follow_scanned_repositories()
    else:
        if "--prefilter-only" not in sys.argv:
            build(include_live="--include-live" in sys.argv)
        prefilter()
