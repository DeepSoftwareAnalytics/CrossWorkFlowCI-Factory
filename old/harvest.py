"""Harvest new recent upstream run pairs from inexpensive, replayable workflows."""
from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
import base64
import gzip
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlencode

from campaign import CACHE, Ineligible, cached, github_range, local_range, read, vet
from commit_range import OLD_RANGE_REASON, POLICY, file_reason
from patch_size import MIN_EFFECTIVE_LINES, effective_lines
from job_matching import descriptors, pair_failed_job
import yaml
from failure_signatures import signature, silenced_type_error
from replay import ROOT, SOURCE, api as github_api, clean, save

from patch_size import patch_summary, SKIP

REPOS="""narwhals-dev/narwhals python-attrs/attrs pypa/packaging pypa/wheel pydantic/pydantic-core
pallets/click pallets/werkzeug pallets/flask pytest-dev/pluggy pytest-dev/pytest httpie/cli
encode/httpx encode/httpcore encode/starlette aio-libs/aiohttp python-jsonschema/jsonschema
python-trio/trio agronholm/anyio jmespath/jmespath.py asg017/sqlite-vec
more-itertools/more-itertools dateutil/dateutil python-hyper/h11 python-hyper/h2
python-semver/python-semver python-poetry/poetry-core hynek/structlog prompt-toolkit/python-prompt-toolkit
PyCQA/astroid PyCQA/isort pyparsing/pyparsing sqlfluff/sqlfluff sqlglot/sqlglot
go-yaml/yaml go-git/go-billy go-git/go-git BurntSushi/toml pelletier/go-toml
stretchr/testify gorilla/mux gorilla/schema spf13/pflag spf13/cobra spf13/viper
Masterminds/semver tidwall/gjson tidwall/btree klauspost/compress
hashicorp/go-version hashicorp/golang-lru hashicorp/go-multierror joho/godotenv
benbjohnson/clock prometheus/client_golang rs/zerolog go-chi/chi etcd-io/bbolt
apache/arrow-go parquet-go/parquet-go google/go-cmp go-sql-driver/mysql
tokio-rs/bytes tokio-rs/slab tokio-rs/tracing rust-lang/regex rust-lang/glob
rust-lang/flate2-rs rust-lang/semver rust-lang/log rust-lang/cfg-if
serde-rs/json serde-rs/serde dtolnay/syn clap-rs/clap rayon-rs/rayon
indexmap-rs/indexmap rust-itertools/itertools time-rs/time chronotope/chrono
getredash/sqlparse ruby/bigdecimal ruby/strscan ruby/csv ruby/psych rspec/rspec-core
ruby-concurrency/concurrent-ruby guzzle/psr7 doctrine/collections doctrine/lexer
symfony/console sebastianbergmann/phpunit phpstan/phpdoc-parser
chalk/chalk sindresorhus/execa sindresorhus/globby isaacs/node-semver minimatch/minimatch
ljharb/qs postcss/postcss npm/node-semver webpack/enhanced-resolve
date-fns/date-fns colinhacks/zod immerjs/immer vuejs/core zloirock/core-js
munificent/craftinginterpreters unicode-org/icu4x json-c/json-c catchorg/Catch2
lark-parser/lark pydantic/pydantic numpy/numpy scipy/scipy sympy/sympy""".split()
STORE=ROOT/"harvest"
STOP_WORDS=re.compile(r"coverage|codeql|deploy|release|dependabot|doc[s-]|label|fuzz|publish|stale|benchmark|codecov",re.I)
LOG_LIMIT=12_000_000
SCREEN_POLICY = f"{POLICY}-lines-{MIN_EFFECTIVE_LINES}-renames-v1"
RECHECK_REASONS = {OLD_RANGE_REASON, "insufficient substantive changes", "missing actionable matching failure"}
def archived_response(endpoint):
    # Immutable commits and numbered attempts share the same identity across collectors.
    if re.fullmatch(r"repos/[\w.-]+/[\w.-]+/(?:compare/[0-9a-f]{40}\.\.\.[0-9a-f]{40}|actions/runs/\d+/attempts/\d+/jobs\?per_page=100)",endpoint):
        paths=(SOURCE/"data/api"/(hashlib.sha256(endpoint.encode()).hexdigest()+".json"),
               (SOURCE / "rest")/(endpoint.replace("/","--").replace("?","__")+".json"))
        for path in paths:
            if path.is_file():
                value=json.loads(path.read_bytes())
                required=("status","files") if "/compare/" in endpoint else ("jobs","total_count")
                if isinstance(value,dict) and all(k in value for k in required):
                    return value
        attempt=re.fullmatch(r"(repos/[\w.-]+/[\w.-]+/actions/runs/(\d+))/attempts/(\d+)/jobs\?per_page=100",endpoint)
        if attempt:
            for query in ("per_page=100","per_page=100&page=1","page=1&per_page=100"):
                prior=attempt[1]+"/jobs?"+query
                for path in (SOURCE/"data/api"/(hashlib.sha256(prior.encode()).hexdigest()+".json"),
                             (SOURCE / "rest")/(prior.replace("/","--").replace("?","__")+".json")):
                    if not path.is_file():
                        continue
                    value=json.loads(path.read_bytes())
                    jobs=value.get("jobs",[])
                    if (jobs and len(jobs)==value.get("total_count") and
                            all(j.get("run_id")==int(attempt[2]) and j.get("run_attempt")==int(attempt[3])
                                and j.get("status")=="completed" for j in jobs)):
                        return value


def api(endpoint,*args,**kwargs):
    if not args and not kwargs:
        value=archived_response(endpoint)
        if value is not None:
            return value
    return github_api(endpoint,*args,**kwargs)
LANGUAGES=["Rust","Go","Python","TypeScript","Java","C++","Ruby","PHP","JavaScript","C#","Kotlin","Scala","C","Swift","R"]


def expand():
    path=STORE/"repositories.json"
    state=read(path,{"repos":[],"cursor":0})
    cursor=state["cursor"]
    # Separate language and star buckets so the search endpoint's 1,000-row cap
    # never limits the entire campaign to one dominant ecosystem.
    stars=["1001..10000","101..1000",">10000"]
    if cursor>=len(LANGUAGES)*len(stars)*10:
        return False
    lang=LANGUAGES[cursor%len(LANGUAGES)]
    bucket=stars[(cursor//len(LANGUAGES))%len(stars)]
    page=1+cursor//(len(LANGUAGES)*len(stars))
    active=(datetime.now(timezone.utc).date()-timedelta(days=21)).isoformat()
    query=f'language:"{lang}" stars:{bucket} pushed:>={active} fork:false archived:false is:public'
    ep="search/repositories?"+urlencode(dict(q=query,sort="updated",order="desc",per_page=60,page=page))
    found=api(ep)
    for r in found["items"]:
        if not r.get("disabled") and not re.search(r"exploit|pentest|malware|offensive|cve-\d",r["full_name"],re.I):
            state["repos"].append(r["full_name"])
    state["repos"]=list(dict.fromkeys(state["repos"]))
    state["cursor"]+=1
    save(path,state)
    return True


def batched_workflows(repo,snapshot,workflows):
    owner,name=repo.split("/")
    for start in range(0,len(workflows),8):
        group=workflows[start:start+8]
        missing={}
        for workflow in group:
            path=workflow["path"]
            dest=CACHE/(hashlib.sha256((repo+snapshot+path).encode()).hexdigest()+".json")
            if not dest.is_file():
                missing[path]=dest
        if len(missing)>1:
            fields=" ".join(f'w{i}:object(expression:{json.dumps(snapshot+":"+path)}){{... on Blob{{oid text}}}}' for i,path in enumerate(missing))
            query="query($owner:String!,$name:String!){repository(owner:$owner,name:$name){"+fields+"}}"
            data=api("graphql",{"query":query,"variables":{"owner":owner,"name":name}})
            result=data["data"]["repository"]
            for i,(path,dest) in enumerate(missing.items()):
                blob=result.get(f"w{i}")
                if not blob or not isinstance(blob.get("text"),str):
                    continue
                raw=blob["text"].encode()
                digest=hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
                if digest==blob["oid"]:
                    save(dest,dict(path=path,sha=digest,encoding="base64",content=base64.b64encode(raw).decode()))
        yield from group


def workflows(repo,wanted=None):
    md=cached(repo,lambda:api("repos/"+repo))
    if md["archived"] or md["fork"] or md["stargazers_count"]<=100:
        return []
    repo=md["full_name"]
    snap=cached(repo+"/snapshot",lambda:api("repos/"+repo+"/commits/"+md["default_branch"])["sha"])
    workflows=cached(repo+snap+"/workflows",lambda:api(f"repos/{repo}/actions/workflows?per_page=100")["workflows"])
    def rank(w):
        return (not re.search("test|^ci$|verify|build",w["name"],re.I),w["path"])
    out=[]
    known={t["workflows"][0]["workflow"] for t in read(ROOT/"inventory.json",[])
           if t["repository"].lower()==repo.lower()}
    eligible=[w for w in workflows if w["state"]=="active" and w["path"].startswith(".github/workflows/")
              and not STOP_WORDS.search(w["path"]) and (wanted is None or (w["id"],w["path"]) in wanted)]
    ordered=sorted(eligible,key=lambda v:(v["path"] not in known,rank(v)))
    for w in batched_workflows(repo,snap,ordered):
        try:
            c=cached(repo+snap+w["path"],lambda:api(f"repos/{repo}/contents/{w['path']}?ref={snap}"))
            cost=vet(base64.b64decode(c["content"]).decode())
        except Ineligible:
            continue
        except RuntimeError as e:
            if "HTTP 404" in str(e):
                continue
            raise
        out.append((cost,w))
        if wanted is None and len(out)>=(6 if known else 3):
            break
    return [w for _,w in sorted(out,key=lambda p:p[0])]


def inspect_pair(repo,w,bad,good,fetch=api):
    a,b=bad["head_sha"],good["head_sha"]
    if a==b:
        return
    dest=STORE/"pairs"/repo.replace("/","__")/(a+"_"+b+"_"+str(w["id"]))
    previous = read(dest/"assessment.json", {})
    if previous and previous.get("reason") not in RECHECK_REASONS:
        return
    def skip(reason):
        save(dest/"assessment.json",dict(eligible=False,reason=reason))
    source, record = local_range(repo, a, b)
    if record and (file_reason(record["files"], record["has_merge"]) or record.get("diff_sha256")):
        reason = file_reason(record["files"], record["has_merge"])
        if reason:
            return skip(reason)
        raw_patch=(source/"developer.diff").read_bytes()
        if hashlib.sha256(raw_patch).hexdigest()!=record["diff_sha256"]:
            raise ValueError("local Git diff digest mismatch")
        patch=raw_patch.decode(errors="replace")
    else:
        compare, reason = github_range(repo, a, b, fetch)
        if reason:
            return skip(reason)
        files=compare["files"]
        patch="".join("diff --git a/{0} b/{0}\n{1}\n".format(f["filename"],f.get("patch","")) for f in files)
    changed=patch_summary(patch)
    if SKIP.search(patch) or re.search(r"^\+[^+].*(?:pytest\.skip\(|\bmark\.xfail\b|\bit\.skip\(|\btest\.skip\(|\bmarkTestSkipped\()",patch,re.M):
        return skip("patch adds a skip or failure-suppression marker")
    if effective_lines(changed) < MIN_EFFECTIVE_LINES:
        return skip(f"fewer than {MIN_EFFECTIVE_LINES} effective lines")
    workflow_changed = any(line.startswith("diff --git ") and line.partition(" b/")[2] == w["path"]
                           for line in patch.splitlines())
    if previous.get("reason") == "missing actionable matching failure" and not workflow_changed:
        return skip("prior evidence check failed; workflow unchanged across commits")
    def jobs(r):
        endpoint=f"repos/{repo}/actions/runs/{r['id']}/attempts/{r['run_attempt']}/jobs?per_page=100"
        got=cached(endpoint,lambda:fetch(endpoint))
        rows = list(got["jobs"])
        for page in range(2, (got["total_count"] + 99) // 100 + 1):
            path = f"{endpoint}&page={page}"
            rows.extend(cached(path, lambda: fetch(path))["jobs"])
        if len({j["id"] for j in rows}) != got["total_count"]:
            raise ValueError("incomplete historical job list")
        return rows
    fault_jobs = jobs(bad)
    before = [j for j in fault_jobs if j["conclusion"] == "failure"]
    failures = [(j, [s["name"] for s in j["steps"] if s["conclusion"] == "failure"
                     and not re.search("upload|checkout|credentials|download artifact", s["name"], re.I)]) for j in before]
    if not any(steps for _, steps in failures):
        return skip("no actionable historical failed step")
    good_jobs = jobs(good)
    name_counts = Counter(j["name"] for j in good_jobs)
    after = [j for j in good_jobs if j["conclusion"] == "success" and name_counts[j["name"]] == 1]
    definitions = []
    def historical_definitions():
        if not workflow_changed:
            return None
        if not definitions:
            for sha in (a, b):
                path = w["path"]
                try:
                    content = cached(repo+sha+path, lambda: fetch(f"repos/{repo}/contents/{path}?ref={sha}"))
                except RuntimeError as exc:
                    if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
                        return None
                    raise
                raw = base64.b64decode(content["content"])
                oid = hashlib.sha1(b"blob "+str(len(raw)).encode()+b"\0"+raw).hexdigest()
                if oid != content["sha"]:
                    raise ValueError("historical workflow blob mismatch")
                definitions.append(descriptors(yaml.load(raw, Loader=yaml.BaseLoader)))
        return definitions
    matches = []
    for j, steps in failures:
        if not steps:
            continue
        if sum(peer["name"] == j["name"] for peer in fault_jobs) != 1:
            return skip("ambiguous historical failed job")
        match = pair_failed_job(j, steps, after, historical_definitions) if after else None
        if not match or any(peer["right_job"] == match["right_job"] for peer in matches):
            return skip("failed job or verification step has no unique successful counterpart")
        matches.append(match)
    for job in matches:
        try:
            raw=fetch(f"repos/{repo}/actions/jobs/{job['wrong_job']}/logs",raw=True)
        except RuntimeError as e:
            if "HTTP 410" in str(e) or "HTTP 404" in str(e):
                continue
            raise
        if len(raw)>LOG_LIMIT:
            continue
        log_text=clean(raw.decode(errors="replace"))
        sig=signature(log_text,changed)
        if not sig or silenced_type_error(log_text,sig,patch):
            continue
        dest.mkdir(parents=True,exist_ok=True)
        log=dest/"wrong-job.log.gz"
        log.write_bytes(gzip.compress(raw,mtime=0))
        (dest/"comparison-excerpts.diff").write_text(patch)
        hist=dict(workflow=w["path"],wrong_run=bad["html_url"],right_run=good["html_url"],jobs=matches,
                  wrong_attempt=bad["run_attempt"],right_attempt=good["run_attempt"])
        task=dict(repository=repo,wrong=a,right=b,title=good["display_title"],changed=changed,
                  level="difficulty_review_required",signatures=sig,target_job=job,workflows=[hist],
                  original_log=str(log),patch=str(dest/"comparison-excerpts.diff"),source_type="new_upstream_actions")
        save(dest/"candidate.json",task)
        (STORE/"queue-updated").touch()
        save(dest/"assessment.json",dict(eligible=True,reason="queued for live replay"))
        return
    skip("historical failed job lacks a usable diagnostic")


def window(repo,week):
    out=workflows(repo)
    now=datetime.now(timezone.utc).date()
    end=now-timedelta(days=7*week)
    start=max(now-timedelta(days=89),end-timedelta(days=6))
    for w in out:
        groups=defaultdict(dict)
        for page in range(1,5):
            ep=f"repos/{repo}/actions/workflows/{w['id']}/runs?status=completed&created={start}..{end}&per_page=100&page={page}"
            batch=cached(ep,lambda:api(ep))["workflow_runs"]
            for r in batch:
                origin=(r.get("head_repository") or {}).get("full_name")
                if r.get("event") not in ("pull_request","push") or not origin or not r.get("head_branch"):
                    continue
                k=(r["event"],origin,r["head_branch"],tuple(sorted(p["number"] for p in r.get("pull_requests",[]))))
                groups[k].setdefault(r["head_sha"],r)
            if len(batch)<100:
                break
        for group in groups.values():
            runs=sorted(group.values(),key=lambda x:(x["created_at"],x["id"]))
            for a,b in zip(runs,runs[1:]):
                if a["conclusion"]=="failure" and b["conclusion"]=="success":
                    inspect_pair(repo,w,a,b)
    return len(out)


def work(item):
    repo,week=item
    dest=STORE/"windows"/(repo.replace("/","__")+f"-{week}.json")
    try:
        eligibility=STORE/"coverage"/(repo.replace("/","__")+".json")
        prior=read(eligibility,{})
        if prior.get("policy")==3 and prior.get("workflows")==0:
            save(dest,dict(done=True,policy=3,replayable_workflows=0))
            return
        if week==-1:
            data=read(STORE/"cached-pairs"/(repo.replace("/","__")+".json"))
            progress=read(dest,{})
            start=progress.get("cursor",0) if progress.get("range_policy")==SCREEN_POLICY else 0
            rows=data["leads"][start:start+12]
            wanted={(v["workflow"]["id"],v["workflow"]["path"]) for v in rows}
            permitted={w["id"]:w["path"] for w in workflows(repo,wanted)}
            cutoff=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat()[:10]
            for i,row in enumerate(rows,start):
                w=row["workflow"]
                if permitted.get(w["id"])==w["path"] and row["wrong"]["created_at"][:10]>=cutoff:
                    try:
                        inspect_pair(repo,w,row["wrong"],row["right"])
                    except RuntimeError as e:
                        if "HTTP 404" not in str(e) and "HTTP 410" not in str(e):
                            raise
                save(dest,dict(done=i+1==len(data["leads"]),policy=3,range_policy=SCREEN_POLICY,cursor=i+1))
            return
        n=window(repo,week)
        save(eligibility,dict(policy=3,workflows=n))
        save(dest,dict(done=True,policy=3,replayable_workflows=n))
    except Exception as exc:
        txt=str(exc)
        progress=read(dest,{})
        save(dest,dict(progress,done=week!=-1 and "HTTP 404" in txt,error=txt[:350],retry=time.time()+600))
