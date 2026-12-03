"""Tier-1 real GitHub Actions multi-workflow history scanner, pair indexer, and quota supervisor."""
from __future__ import annotations

import base64
from collections import Counter, defaultdict, deque
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
import fcntl
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from urllib.parse import urlencode
import yaml

import cwci.core as core
from cwci.core import (
    MAX_COMMITS_DEFAULT,
    MAX_COMMITS_STREAK,
    MIN_EFFECTIVE_LINES,
    OLD_RANGE_REASON,
    OWNER,
    POLICY,
    ROOT,
    SKIP,
    SOURCE,
    STATE,
    api as github_api,
    archived_jobs,
    assess,
    attempt_jobs,
    blocked_repos,
    clean,
    collected_before_change,
    compare_reason,
    deliver,
    descriptors,
    effective_lines,
    file_reason,
    freeze,
    inspect,
    line_minimum,
    load_workflow,
    next_submission,
    pair_failed_job,
    patch_line_ceiling,
    patch_summary,
    record_backoff,
    save,
    signature,
    silenced_type_error,
    submission_recipe,
    submit,
)


def _campaign_target_reached() -> bool:
    from cwci.auditor import campaign_target_reached
    return campaign_target_reached()


# --- [campaign] ---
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
    meta=cached(t["repository"],lambda:github_api("repos/"+t["repository"]))
    slug=meta["full_name"]
    if meta.get("private") or meta.get("archived") or meta.get("stargazers_count",0)<=100:
        raise Ineligible("requires an active public repository with over 100 stars")
    if t["right"] in explicit:
        return explicit[t["right"]]
    snap=cached(slug+"/snapshot",lambda:github_api("repos/"+slug+"/commits/"+meta["default_branch"])["sha"])
    content=cached(slug+snap+wf,lambda:github_api(f"repos/{slug}/contents/{wf}?ref={snap}"))
    cost=vet(base64.b64decode(content["content"]).decode())
    owner,name=slug.lower().split("/")
    existing=github_api(f"repos/{OWNER}/cwci-{name}",missing=True)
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
    meta=github_api("repos/"+fork,missing=True)
    if not meta:
        assert fork.startswith(OWNER+"/hardci-")
        meta=github_api("repos/"+t["repository"]+"/forks",{"name":fork.split("/")[1],"default_branch_only":True})
        if meta["full_name"].lower()!=fork.lower():
            raise Ineligible("another fork exists, do not change it")
    if not meta["fork"] or (meta.get("parent") or {}).get("full_name","").lower()!=t["repository"].lower():
        raise Ineligible("fork parent mismatch")
    if not github_api("repos/"+fork+"/actions/permissions")["enabled"]:
        github_api("repos/"+fork+"/actions/permissions",{"enabled":True},method="PUT")
        if not github_api("repos/"+fork+"/actions/permissions")["enabled"]:
            raise Ineligible("fork Actions are disabled")
    if github_api("repos/"+fork+"/actions/secrets")["total_count"]!=0:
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
    pass
    if (STORE / "pause.json").exists() or (ROOT / "harbor-intake" / "policy.json").exists():
        return 60
    if github_api("user")["login"].casefold() != OWNER.casefold():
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
    budget=github_api("rate_limit")["resources"]["core"]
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
                rows=github_api(f"repos/{fork}/actions/runs?event=push&per_page=100")["workflow_runs"]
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


# --- [harvest] ---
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

import yaml


REPOS="""bytecodealliance/wasmtime wasmerio/wasmer tetratelabs/wazero extism/extism
apache/datafusion pola-rs/polars duckdb/duckdb swc-project/swc oxc-project/oxc biomejs/biome
open-policy-agent/opa cue-lang/cue google/cel-go bufbuild/buf bufbuild/protovalidate
fluent/fluent-bit simdjson/simdjson fmtlib/fmt nlohmann/json facebook/zstd google/googletest libuv/libuv
PyO3/pyo3 PyO3/maturin pybind/pybind11 wjakob/nanobind napi-rs/napi-rs apache/arrow-rs apache/arrow-go
nats-io/nats-server nats-io/nats.go rabbitmq/amqp091-go etcd-io/raft hashicorp/raft tikv/raft-rs
HypothesisWorks/hypothesis AltSysRq/proptest dubzzz/fast-check
launchbadge/sqlx python/mypy go-gorm/gorm ClickHouse/clickhouse-go temporalio/sdk-go
rollup/rollup promptfoo/promptfoo sqlalchemy/sqlalchemy astral-sh/ruff tokio-rs/tokio
BerriAI/litellm DataDog/dd-trace-py open-telemetry/opentelemetry-go open-telemetry/opentelemetry-python
prisma/prisma vitejs/vite grafana/k6 hashicorp/terraform-plugin-framework
vectordotdev/vector BoundaryML/baml tiangolo/sqlmodel encode/django-rest-framework celery/celery
psycopg/psycopg redis/go-redis jackc/pgx ent/ent golang-migrate/migrate pressly/goose
seaql/sea-orm diesel-rs/diesel tonic-rs/tonic hyperium/tonic actix/actix-web tower-rs/tower
cython/cython mypy/mypyc-wheels pydantic/pydantic pydantic/pydantic-core
narwhals-dev/narwhals python-attrs/attrs pypa/packaging pypa/wheel""".split() + """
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
HARVEST_STORE = ROOT / "harvest"
STOP_WORDS=re.compile(r"coverage|dependabot|doc[s-]|label|oss-fuzz|publish|stale|benchmark|codecov|codespell|typos|changelog|commitlint|markdownlint",re.I)
DEFAULT_BRANCHES={"main","master","trunk","develop","dev","staging","production","next","canary","gh-pages"}
SUBSTANTIVE_CHECK_RE=re.compile(
    r"\b(?:test|tests|pytest|unittest|jest|vitest|mocha|ava|cargo\s+test|go\s+test|mvn\s+test|"
    r"gradle\s+test|phpunit|rspec|ctest|build|compile|package|bundle|docker|migration|migrate|"
    r"schema|architecture|integration|e2e|codegen|proto|mypyc|cibuildwheel)\b",
    re.I,
)
TRIVIAL_CHECK_RE=re.compile(
    r"\b(?:lint(?:er|ing)?|format(?:ter|ting)?|style(?:-?check)?|prettier|black|isort|flake8|ruff|"
    r"pylint|eslint|stylelint|biome|gofmt|gofumpt|golangci-lint|rustfmt|clippy|clang-format|clang-tidy|"
    r"checkstyle|spotless|pmd|php-cs-fixer|phpcs|rubocop|codespell|cspell|typos|spell(?:-?check)?|"
    r"markdownlint|remark|commitlint|pr-title|semantic-pr|label(?:er)?|changelog|changeset|"
    r"docs?(?:-?check|-?lint|-?build)?|codecov|coverage|coveralls|alls[- ]green|ci[- ]gate|all[- ]checks)\b",
    re.I,
)
HARD_INFRA_LOG_RE=re.compile(
    r"Failed to (?:DeleteArtifact|CreateArtifact|UploadArtifact)|"
    r"The hosted runner[: ]+.*lost communication|"
    r"The runner has received a shutdown signal|"
    r"Runner\.Worker.*terminated unexpectedly|"
    r"No space left on device|"
    r"API rate limit exceeded|You have exceeded a secondary rate limit|"
    r"Could not resolve host: (?:github\.com|pypi\.org|registry\.npmjs\.org|crates\.io|index\.crates\.io)|"
    r"TLS handshake timeout",
    re.I,
)
TRANSIENT_NET_LOG_RE=re.compile(
    r"HTTP/\d(?:\.\d)? 50[234]\b|\b50[234] (?:Bad Gateway|Service Unavailable|Gateway Time-?out)\b|"
    r"\b(?:ETIMEDOUT|ECONNRESET|EAI_AGAIN)\b|Temporary failure in name resolution|"
    r"dial tcp .*: i/o timeout|read: connection reset by peer|"
    r"CypressError: Timed out retrying|TimeoutError: (?:page\.|Waiting for )|"
    r"Playwright.*Timeout \d+ms exceeded|EADDRINUSE: address already in use|"
    r"SQLITE_BUSY: database is locked|test timed out after \d+[ms]",
    re.I,
)
GENERIC_STEMS = {
    "index", "main", "init", "__init__", "utils", "util", "common", "types",
    "config", "mod", "lib", "app", "base", "core", "test", "tests", "spec", "helper", "helpers",
}
GENERIC_DIRS = {
    "src", "lib", "app", "pkg", "cmd", "internal", "test", "tests", "__tests__",
    "spec", "specs", "packages", "crates", "modules", "python", "java", "rust",
}
GENERIC_CODE_WORDS = {
    "return", "import", "export", "const", "async", "await", "function", "class",
    "struct", "public", "private", "protected", "static", "string", "number",
    "boolean", "false", "true", "assert", "expect", "error", "value", "result",
    "default", "interface", "object", "context", "options", "params",
}
CI_BUILD_CONFIG_RE=re.compile(
    r"(?:^\.github/workflows/|Dockerfile|docker-compose|Makefile|CMakeLists\.txt|\.cmake$|"
    r"Cargo\.toml$|pyproject\.toml$|setup\.(?:py|cfg)$|package\.json$|pnpm-workspace\.yaml$|"
    r"tsconfig.*\.json$|go\.mod$|pom\.xml$|build\.gradle|meson\.build|WORKSPACE|BUILD(?:\.bazel)?$|"
    r"\.sql$|/migrations?/|/schema/)",
    re.I,
)
LOG_LIMIT=12_000_000
SCREEN_POLICY = f"{POLICY}-lines-{MIN_EFFECTIVE_LINES}-renames-v1"
# Tightening the size threshold does not reopen any previously rejected range.
CURSOR_POLICIES = {SCREEN_POLICY, f"{POLICY}-lines-3-renames-v1"}
RECHECK_REASONS = {OLD_RANGE_REASON, "insufficient substantive changes", "missing actionable matching failure"}


def is_trivial_only_failure(job_name, step_names):
    steps_text = " ".join(step_names or ())
    if steps_text and TRIVIAL_CHECK_RE.search(steps_text) and not SUBSTANTIVE_CHECK_RE.search(steps_text):
        return True
    combined = f"{job_name} {steps_text}"
    return bool(TRIVIAL_CHECK_RE.search(combined) and not SUBSTANTIVE_CHECK_RE.search(combined))


def is_transient_infra_log(log_text, patch_text=""):
    if HARD_INFRA_LOG_RE.search(log_text):
        return True
    m = TRANSIENT_NET_LOG_RE.search(log_text)
    if m and m.group(0) not in (patch_text or ""):
        return True
    return False


def has_causal_diff_overlap(log_text, changed, patch_text, workflow_changed=False):
    """Reject intra-PR flaky failures whose error log has zero module/file/symbol overlap with the repair diff."""
    if workflow_changed:
        return True
    lower_log = (log_text or "").lower()
    for raw_path in (changed or {}):
        p = Path(raw_path)
        if p.name in lower_log:
            return True
        stem = re.sub(r"^(?:test_|spec_)|(?:_test|_spec|\.test|\.spec)$", "", p.stem, flags=re.I).lower()
        if len(stem) >= 3 and stem not in GENERIC_STEMS and stem in lower_log:
            return True
        for part in p.parts[:-1]:
            pl = part.lower()
            if len(pl) >= 4 and pl not in GENERIC_DIRS and pl in lower_log:
                return True
    changed_lines = "\n".join(
        line[1:] for line in (patch_text or "").splitlines()
        if (line.startswith("+") and not line.startswith("+++")) or (line.startswith("-") and not line.startswith("---"))
    )
    idents = {
        tok for tok in re.findall(r"\b[A-Za-z_][A-Za-z0-9_]{4,}\b", changed_lines)
        if tok.lower() not in GENERIC_CODE_WORDS
    }
    return any(tok in log_text for tok in idents)


def classify_difficulty_signals(changed, fault_jobs, before, meta=None):
    info = meta or {}
    paths = list((changed or {}).keys())
    has_ci_or_build = any(CI_BUILD_CONFIG_RE.search(p) for p in paths)
    has_code = any(not CI_BUILD_CONFIG_RE.search(p) for p in paths)
    return dict(
        mining_path=info.get("mining_path", "path_a_pr_step"),
        fail_streak=max(1, int(info.get("fail_streak", 1))),
        seesaw=bool(info.get("seesaw", False)),
        cross_layer_edit=bool(has_ci_or_build and has_code),
        partial_matrix_failure=bool(before and any(j.get("conclusion") == "success" for j in fault_jobs)),
    )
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
    path=HARVEST_STORE/"repositories.json"
    state=read(path,{"repos":[],"cursor":0})
    cursor=state["cursor"]
    # Separate language and star buckets so the search endpoint's 1,000-row cap
    # never limits the entire campaign to one dominant ecosystem.
    stars=[">10000","2000..10000","500..1999"]
    if cursor>=len(LANGUAGES)*len(stars)*10:
        return False
    lang=LANGUAGES[cursor%len(LANGUAGES)]
    bucket=stars[(cursor//len(LANGUAGES))%len(stars)]
    page=1+cursor//(len(LANGUAGES)*len(stars))
    active=(datetime.now(timezone.utc).date()-timedelta(days=21)).isoformat()
    query=f'language:"{lang}" stars:{bucket} size:>=2000 pushed:>={active} fork:false archived:false is:public'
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
    if md["archived"] or md["fork"] or md["stargazers_count"]<300 or int(md.get("size", 2000) or 0)<1500:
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
            invalid = HARVEST_STORE / "unparseable-workflows" / (c["sha"] + ".json")
            if invalid.is_file():
                continue
            try:
                cost=vet(base64.b64decode(c["content"]).decode())
            except yaml.YAMLError as exc:
                save(invalid, dict(repository=repo, path=w["path"], sha=c["sha"], reason=str(exc)))
                continue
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


def inspect_pair(repo,w,bad,good,fetch=api,meta=None):
    a,b=bad["head_sha"],good["head_sha"]
    if a==b:
        return
    dest=HARVEST_STORE/"pairs"/repo.replace("/","__")/(a+"_"+b+"_"+str(w["id"]))
    previous = read(dest/"assessment.json", {})
    if previous and previous.get("reason") not in RECHECK_REASONS:
        return
    def skip(reason):
        save(dest/"assessment.json",dict(eligible=False,reason=reason))
    if int(good.get("run_attempt") or 1) != 1:
        return skip("passing run required re-run attempt > 1 (flaky)")
    for run_side in (bad, good):
        ev = run_side.get("event")
        br = run_side.get("head_branch") or ""
        if ev == "push" and (br in DEFAULT_BRANCHES or br.startswith(("release/", "hotfix/"))):
            return skip("default-branch push excluded under Path A")
    max_commits = MAX_COMMITS_STREAK if ((meta or {}).get("fail_streak", 1) >= 2 or (meta or {}).get("seesaw")) else MAX_COMMITS_DEFAULT
    files = None
    source, record = local_range(repo, a, b)
    if record and (file_reason(record["files"], record["has_merge"], total_changes=record.get("total_changes"), total_commits=record.get("total_commits"), max_commits=max_commits) or record.get("diff_sha256")):
        reason = file_reason(record["files"], record["has_merge"], total_changes=record.get("total_changes"), total_commits=record.get("total_commits"), max_commits=max_commits)
        if reason:
            return skip(reason)
        raw_patch=(source/"developer.diff").read_bytes()
        if hashlib.sha256(raw_patch).hexdigest()!=record["diff_sha256"]:
            raise ValueError("local Git diff digest mismatch")
        patch=raw_patch.decode(errors="replace")
    else:
        compare, reason = github_range(repo, a, b, fetch, max_commits=max_commits)
        if reason:
            return skip(reason)
        files=compare["files"]
        patch="".join("diff --git a/{0} b/{0}\n{1}\n".format(f["filename"],f.get("patch","")) for f in files)
    changed=patch_summary(patch)
    if SKIP.search(patch) or re.search(r"^\+[^+].*(?:pytest\.skip\(|\bmark\.xfail\b|\bit\.skip\(|\btest\.skip\(|\bmarkTestSkipped\()",patch,re.M):
        return skip("patch adds a skip or failure-suppression marker")
    policy = read(ROOT/"harbor-intake/policy.json", {})
    pair_id = f"{repo.casefold()}@{a}..{b}"
    ceiling = patch_line_ceiling(changed, files)
    if policy and (pair_id not in policy["existing_pairs"] or pair_id in policy.get("reopened_pairs", [])):
        minimum = policy["minimum_developer_effective_lines"]
    else:
        prior_pairs = read(ROOT/"collection-policy-history.json", {}).get("prior_pairs", [])
        minimum = line_minimum(repo, a, b, prior_pairs)
    if ceiling is not None and ceiling < minimum:
        return skip(f"fewer than {minimum} effective lines")
    workflow_changed = any(line.startswith("diff --git ") and line.partition(" b/")[2] == w["path"]
                           for line in patch.splitlines())
    if previous.get("reason") == "missing actionable matching failure" and not workflow_changed:
        return skip("prior evidence check failed; workflow unchanged across commits")
    def jobs(r):
        return attempt_jobs(repo, r["id"], r["run_attempt"],
                            lambda ep: cached(ep, lambda: fetch(ep)))
    fault_jobs = jobs(bad)
    before = [j for j in fault_jobs if j["conclusion"] == "failure"]
    failures = [(j, [s["name"] for s in j["steps"] if s["conclusion"] == "failure"
                     and not re.search("upload|checkout|credentials|download artifact", s["name"], re.I)]) for j in before]
    actionable_failures = [(j, steps) for j, steps in failures if steps]
    if not actionable_failures:
        return skip("no actionable historical failed step")
    if all(is_trivial_only_failure(j["name"], steps) for j, steps in actionable_failures):
        return skip("trivial static/format/doc/spell/gate-only failure")
    good_jobs = jobs(good)
    name_counts = Counter(j["name"] for j in good_jobs)
    after = [j for j in good_jobs if j["conclusion"] == "success" and name_counts[j["name"]] == 1]
    definitions = []
    def historical_definitions():
        if not workflow_changed:
            return None
        if not definitions:
            pair_definitions = []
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
                try:
                    pair_definitions.append(descriptors(load_workflow(raw)))
                except yaml.YAMLError:
                    return None
            definitions.extend(pair_definitions)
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
    saw_transient_infra = False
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
        if is_transient_infra_log(log_text, patch):
            saw_transient_infra = True
            continue
        if not has_causal_diff_overlap(log_text, changed, patch, workflow_changed):
            continue
        sig=signature(log_text,changed)
        if not sig or silenced_type_error(log_text,sig,patch):
            continue
        dest.mkdir(parents=True,exist_ok=True)
        target_id = job["wrong_job"]
        def log_fetch(endpoint, raw=False):
            if endpoint == f"repos/{repo}/actions/jobs/{target_id}/logs":
                return target_raw
            return fetch(endpoint, raw=raw)
        target_raw = raw
        try:
            fault_archive = archived_jobs(dest, repo, fault_jobs, log_fetch)
            repair_archive = archived_jobs(dest, repo, good_jobs, log_fetch)
        except RuntimeError as exc:
            if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
                return skip("incomplete historical failed job logs")
            raise
        log = next(Path(item["log"]) for item in fault_archive if item["id"] == target_id)
        (dest/"comparison-excerpts.diff").write_text(patch)
        hist=dict(workflow=w["path"],wrong_run=bad["html_url"],right_run=good["html_url"],jobs=matches,
                  wrong_attempt=bad["run_attempt"],right_attempt=good["run_attempt"],
                  fault_jobs=fault_archive,repair_jobs=repair_archive)
        for side, run in (("wrong", bad), ("right", good)):
            if run.get("path", w["path"]) == w["path"] and run.get("event") and run.get("head_branch"):
                hist[side+"_context"] = {"id": run.get("id"), "head_sha": run.get("head_sha"),
                                         "event": run.get("event"), "head_branch": run.get("head_branch"),
                                         "path": w["path"]}
                hist[side+"_context"].update(repository={"full_name": (run.get("repository") or {}).get("full_name") or repo},
                    pull_requests=[{"base":{"ref": pr["base"]["ref"]}} for pr in run.get("pull_requests", [])
                                   if pr.get("base",{}).get("ref")])
        signals = classify_difficulty_signals(changed, fault_jobs, before, meta)
        task=dict(repository=repo,wrong=a,right=b,title=good["display_title"],changed=changed,
                  level="difficulty_review_required",signatures=sig,target_job=job,workflows=[hist],
                  developer_effective_line_ceiling=ceiling,original_log=str(log),patch=str(dest/"comparison-excerpts.diff"),
                  source_type="new_upstream_actions",**signals)
        save(dest/"candidate.json",task)
        (HARVEST_STORE/"queue-updated").touch()
        save(dest/"assessment.json",dict(eligible=True,reason="queued for live replay"))
        return
    skip("transient runner or infrastructure failure" if saw_transient_infra else "historical failed job lacks a usable diagnostic")


def window(repo,week):
    out=workflows(repo)
    if not out:
        return 0
    default_branch = cached(repo, lambda: api("repos/"+repo)).get("default_branch", "")
    now=datetime.now(timezone.utc).date()
    end=now-timedelta(days=7*week)
    start=max(now-timedelta(days=89),end-timedelta(days=6))
    by_branch = defaultdict(lambda: defaultdict(dict))
    w_by_id = {w["id"]: w for w in out}
    for w in out:
        groups=defaultdict(dict)
        for page in range(1,5):
            ep=f"repos/{repo}/actions/workflows/{w['id']}/runs?event=pull_request&status=completed&created={start}..{end}&per_page=100&page={page}"
            batch=cached(ep,lambda:api(ep))["workflow_runs"]
            for r in batch:
                origin=(r.get("head_repository") or {}).get("full_name")
                branch=r.get("head_branch")
                if r.get("event") != "pull_request" or not origin or not branch:
                    continue
                if (branch in DEFAULT_BRANCHES or branch == default_branch) and not r.get("pull_requests"):
                    continue
                prs=tuple(sorted(p["number"] for p in r.get("pull_requests",[])))
                k=(r["event"],origin,branch,prs)
                groups[k].setdefault(r["head_sha"],r)
            if len(batch)<100:
                break
        for k, group in groups.items():
            runs=sorted(group.values(),key=lambda x:(x["created_at"],x["id"]))
            streak=[]
            for r in runs:
                by_branch[(k[1], k[2], k[3])][r["head_sha"]][w["id"]] = r
                if r["conclusion"] == "failure":
                    streak.append(r)
                elif r["conclusion"] == "success" and streak:
                    if int(r.get("run_attempt") or 1) != 1:
                        streak=[]
                        continue
                    last_f = streak[-1]
                    inspect_pair(repo, w, last_f, r, meta=dict(fail_streak=len(streak), mining_path="path_a_pr_step"))
                    if len(streak) >= 2 and streak[0]["head_sha"] != last_f["head_sha"]:
                        inspect_pair(repo, w, streak[0], r, meta=dict(fail_streak=len(streak), mining_path="path_b_streak_span"))
                    streak=[]
                else:
                    streak=[]
    for sha_map in by_branch.values():
        ordered_shas = sorted(sha_map.keys(), key=lambda s: min(r["created_at"] for r in sha_map[s].values()))
        for idx in range(len(ordered_shas) - 2):
            s1, s2, s3 = ordered_shas[idx], ordered_shas[idx + 1], ordered_shas[idx + 2]
            m1, m2, m3 = sha_map[s1], sha_map[s2], sha_map[s3]
            common = set(m1).intersection(m2).intersection(m3)
            if len(common) < 2:
                continue
            f1 = [wid for wid in common if m1[wid]["conclusion"] == "failure" and m2[wid]["conclusion"] == "success" and m3[wid]["conclusion"] == "success"]
            f2 = [wid for wid in common if m1[wid]["conclusion"] == "success" and m2[wid]["conclusion"] == "failure" and m3[wid]["conclusion"] == "success"]
            if f1 and f2:
                for wid in f1:
                    inspect_pair(repo, w_by_id[wid], m1[wid], m3[wid], meta=dict(seesaw=True, mining_path="path_c_seesaw"))
                for wid in f2:
                    inspect_pair(repo, w_by_id[wid], m2[wid], m3[wid], meta=dict(seesaw=True, mining_path="path_c_seesaw"))
    return len(out)


def work(item):
    repo,week=item
    dest=HARVEST_STORE/"windows"/(repo.replace("/","__")+f"-{week}.json")
    try:
        eligibility=HARVEST_STORE/"coverage"/(repo.replace("/","__")+".json")
        prior=read(eligibility,{})
        if prior.get("policy")==3 and prior.get("workflows")==0:
            save(dest,dict(done=True,policy=3,replayable_workflows=0))
            return
        if week==-1:
            data=read(HARVEST_STORE/"cached-pairs"/(repo.replace("/","__")+".json"))
            progress=read(dest,{})
            start=progress.get("cursor",0) if progress.get("range_policy") in CURSOR_POLICIES else 0
            rows=data["leads"][start:start+12]
            wanted={(v["workflow"]["id"],v["workflow"]["path"]) for v in rows}
            permitted={w["id"]:w["path"] for w in workflows(repo,wanted)}
            cutoff=(datetime.now(timezone.utc)-timedelta(days=90)).isoformat()[:10]
            for i,row in enumerate(rows,start):
                w=row["workflow"]
                if permitted.get(w["id"])==w["path"] and row["wrong"]["created_at"][:10]>=cutoff:
                    try:
                        inspect_pair(repo,w,row["wrong"],row["right"],meta=row)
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


# --- [index_history] ---
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import gzip
import json
from pathlib import Path
import re
import sys
from urllib.parse import urlencode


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


def build_history_index(include_live=False):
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


def prefilter_history(indexes=None, workers=6):
    logs={}
    pass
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
    pass
    store = ROOT / "harvest" / "readonly-scan"
    progress = store / "evidence-progress.json"
    store.mkdir(parents=True, exist_ok=True)
    with (store / "evidence.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        seen = json.loads(progress.read_bytes()) if progress.exists() else {}
        pass
        while True:
            if _campaign_target_reached():
                return
            try:
                pass
                accepted = read(ROOT / "accepted.json", [])
                repos = sorted({task["repository"] for task in accepted})
                indexes = [OUT / (repo.replace("/", "__") + ".json") for repo in repos]
                stamps = {p: p.stat().st_mtime_ns for p in indexes if p.exists()}
                changed = [p for p, stamp in stamps.items() if seen.get(p.name) != stamp]
                if changed:
                    prefilter_history(indexes=changed, workers=VERIFY_WORKERS)
                    seen.update({p.name: stamps[p] for p in changed})
                    save(progress, seen)
                    print(f"Checked cached historical evidence for {len(changed)} repositories "
                          f"with up to {VERIFY_WORKERS} workers", flush=True)
            except Exception as exc:
                print(f"Local historical verification needs retry: {type(exc).__name__}: {exc}", flush=True)
            time.sleep(30)


# --- [scan_workflow_runs] ---
from collections import defaultdict
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from datetime import datetime, timedelta, timezone
from collections import deque
import fcntl
import json
import os
from pathlib import Path
import subprocess
import time
from urllib.parse import urlencode


STORE = ROOT / "harvest" / "readonly-scan"
ACCOUNT = OWNER
RESERVE = 100
WORKERS = max(1, min(16, int(os.environ.get("HARDCI_SCAN_WORKERS", "6"))))
REFRESH = 15 * 60
BALANCE_CHECK = 120


class AccessDenied(Exception):
    pass


def request(endpoint, *, diff=False):
    args = ["gh", "api", "--include", endpoint]
    if diff:
        args += ["-H", "Accept: application/vnd.github.diff"]
    proc = subprocess.run(args, capture_output=True,
                          timeout=40)
    raw = proc.stdout.replace(b"\r\n", b"\n")
    header, _, body = raw.partition(b"\n\n")
    fields = dict(line.split(": ", 1) for line in header.decode(errors="replace").lower().splitlines()
                  if ": " in line)
    remaining = fields.get("x-ratelimit-remaining")
    remaining = int(remaining) if remaining is not None else None
    if proc.returncode:
        status = header.splitlines()[0][:80].decode(errors="replace") if header else ""
        if remaining is not None and remaining <= RESERVE:
            raise AccessDenied(f"核心 API 余额 {remaining} 次，已到 {RESERVE} 次预留线。")
        message = (body + proc.stderr).lower()
        if "429" in status or ("403" in status and
                any(term in message for term in (b"rate limit", b"abuse detection"))):
            retry = fields.get("retry-after", "")
            record_backoff(int(retry) if retry.isdigit() else 300)
            raise RuntimeError("GitHub requested temporary rate-limit backoff")
        if any(code in status for code in ("401", "403", "429")):
            raise AccessDenied(f"GitHub 返回 {status}，请查看账号状态或限流提示。")
        raise RuntimeError(status or "GitHub connection failed")
    return (body if diff else json.loads(body)), remaining


def pause(reason, remaining, session):
    record = dict(account=ACCOUNT, timestamp=time.time(), remaining=remaining,
                  reserve=RESERVE, reason=reason, state="paused")
    save(STORE / "pause.json", record)
    save(STORE / "status.json", record)
    message = f"HardCI 只读扫描已暂停。{reason}"
    print(message, flush=True)
    pass
    deliver(session, message)


def capacity(remaining):
    return max(0, min(WORKERS, remaining - RESERVE))


def scan(target, cutoff):
    repo, workflow = target
    endpoint = f"repos/{repo}/actions/workflows/{Path(workflow).name}/runs?"
    reserve_request(endpoint)
    page, remaining = request(endpoint + urlencode({"event": "pull_request", "status": "completed", "per_page": 100, "created": ">=" + cutoff}))
    rows = page["workflow_runs"]
    if any(r["repository"]["full_name"].casefold() != repo.casefold() or
           r["path"] != workflow for r in rows):
        raise ValueError("unexpected workflow identity")
    return rows, remaining


def reserve_request(endpoint):
    """Coordinate core quota reservations across the scanner and verifier."""
    pass
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "budget.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if read(ROOT / "api-backoff.json", {}).get("until", 0) > time.time():
            raise RuntimeError("GitHub requested temporary rate-limit backoff")
        if (STORE / "pause.json").exists():
            raise AccessDenied("额度或账户暂停标记已生效")
        path = STORE / "budget.json"
        budget = read(path, {})
        now = time.time()
        # Near the floor, reconcile every reservation with GitHub. The account
        # can also be used by clients outside our cross-process ledger.
        near_floor = budget.get("remaining", 0) <= RESERVE + 64
        if near_floor or now - budget.get("sampled", 0) >= 15 or now >= budget.get("reset", 0):
            try:
                fresh = request("rate_limit")[0]["resources"]["core"]
            except AccessDenied as exc:
                pause(str(exc), None, os.environ.get("HARDCI_NOTIFY_SESSION"))
                raise
            remaining = fresh["remaining"]
            if budget.get("reset") == fresh["reset"]:
                remaining = min(remaining, budget["remaining"])
            budget = dict(remaining=remaining, reset=fresh["reset"], sampled=now)
        if budget["remaining"] <= RESERVE:
            save(path, budget)
            pause(f"远程采集已到 {RESERVE} 次核心 API 预留线，本地工作继续。",
                  budget["remaining"], os.environ.get("HARDCI_NOTIFY_SESSION"))
            raise AccessDenied("核心 API 额度到达预留线")
        if endpoint not in ("rate_limit", "graphql") and not endpoint.startswith("search/"):
            budget["remaining"] -= 1
        save(path, budget)


def head_poll_interval(previous, rows, found):
    # A new run or an updated attempt restores the fast cadence even if no pair formed.
    revision = [[r["id"], r.get("run_attempt"), r["updated_at"], r.get("conclusion")] for r in rows]
    unchanged = not found and previous.get("revision") == revision
    interval = min(4 * REFRESH, previous.get("interval", REFRESH) * 2) if unchanged else REFRESH
    return {"revision": revision, "interval": interval}


def schedule(progress, now, polling):
    pass
    pass
    tasks = read(ROOT / "accepted.json", [])
    heads = sorted({(t["repository"], w["workflow"]) for t in tasks for w in t["workflows"]})
    jobs = [("head", repo, workflow) for repo, workflow in heads
            if now - progress.get(repo + "/" + workflow, 0) >= polling.get(repo + "/" + workflow, {}).get("interval", REFRESH)]
    repos = {repo for repo, _ in heads}
    recipes = read(ROOT / "recipes.json", {})
    for path in (ROOT / "plans").glob("*.json"):
        if path.stem in recipes:
            repos.add(read(path)["repository"])
    def work_for(repo):
        slug = repo.replace("/", "__", 1)
        indexed = HARVEST_STORE / "cached-pairs" / (slug + ".json")
        mark = read(HARVEST_STORE / "windows" / (slug + "--1.json"), {})
        if indexed.exists() and mark.get("retry", 0) <= now:
            cursor = mark.get("cursor", 0) if mark.get("range_policy") in CURSOR_POLICIES else 0
            if cursor < len(read(indexed)["leads"]):
                yield ("archive", repo, -1)
        for week in range(13):
            mark_path = HARVEST_STORE / "windows" / (slug + "-" + str(week) + ".json")
            mark = read(mark_path, {})
            if mark.get("retry", 0) <= now and (
                    not mark.get("done") or now - mark_path.stat().st_mtime >= 7 * 86400):
                yield ("window", repo, week)

    pass
    pass
    flaky_blocked = blocked_repos(ROOT)
    curated_set = {r.casefold() for r in REPOS}
    harbor_acc_dir = ROOT / "harbor-intake" / "campaign-100" / "accepted"
    harbor_accepted = {p.parent.name.replace("__", "/", 1).casefold()
                       for p in harbor_acc_dir.glob("*/*.json")} if harbor_acc_dir.is_dir() else set()

    primary = []
    for repo in sorted(repos):
        if repo.casefold() in flaky_blocked:
            continue
        coverage = read(HARVEST_STORE / "coverage" / (repo.replace("/", "__") + ".json"), {})
        if coverage.get("policy") != 3 or coverage.get("workflows") != 0:
            primary.extend(work_for(repo))
    jobs.extend(sorted(primary, key=lambda job: job[2]))

    # Keep spare repositories in the queue before a worker finishes its last primary job.
    # Skip circuit-broken flaky repos and prioritize curated/proven-good repos.
    known = {repo.casefold() for repo in repos}
    coverage_files = sorted((HARVEST_STORE / "coverage").glob("*.json"))
    if coverage_files:
        offset = (int(now // 30) * WORKERS) % len(coverage_files)
        rotated = coverage_files[offset:] + coverage_files[:offset]
        rotated.sort(key=lambda p: not (p.stem.replace("__", "/", 1).casefold() in (harbor_accepted | curated_set)))
        spare = 0
        for path in rotated:
            repo = path.stem.replace("__", "/", 1)
            if repo.casefold() in known or repo.casefold() in flaky_blocked:
                continue
            coverage = read(path, {})
            if coverage.get("policy") != 3 or not coverage.get("workflows"):
                continue
            job = next(work_for(repo), None)
            if job:
                jobs.append(job)
                known.add(repo.casefold())
                spare += 1
                if spare >= WORKERS * 4:
                    break
    # A fresh checkout has no learned coverage. Probe established public CI repositories
    # through the same eligibility checks, and give learned work priority on later scans.
    if len({job[1] for job in jobs}) < WORKERS * 4:
        sources = list(dict.fromkeys(REPOS + read(HARVEST_STORE / "repositories.json", {}).get("repos", [])))
        busy = {j[1].casefold() for j in jobs}
        for repo in sources:
            coverage = HARVEST_STORE / "coverage" / (repo.replace("/", "__", 1) + ".json")
            if repo.casefold() in busy or repo.casefold() in flaky_blocked or coverage.exists():
                continue
            job = next(work_for(repo), None)
            if job:
                jobs.append(job)
                busy.add(repo.casefold())
            if len(busy) >= WORKERS * 4:
                break
    return heads, deque(jobs)


def run_scanner():
    pass
    pass
    pass
    session = os.environ.get("HARDCI_NOTIFY_SESSION")
    progress_file = STORE / "progress.json"
    progress = read(progress_file, {})
    polling_file = STORE / "head-polling.json"
    polling = read(polling_file, {})
    core.before_api_request = reserve_request
    refresh_at = 0
    search_at = 0
    discovery_job = ("discover", "", None)
    outstanding = {}
    retry_at = {}
    heads, queue = [], deque()
    pass
    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        while not (STORE / "pause.json").exists():
            if _campaign_target_reached():
                return
            try:
                now = time.time()
                backoff = read(ROOT / "api-backoff.json", {}).get("until", 0) - now
                if backoff > 0:
                    time.sleep(min(30, backoff))
                    continue
                if now >= refresh_at:
                    login = subprocess.check_output(["gh", "config", "get", "user", "--host", "github.com"],
                                                    text=True, timeout=10).strip()
                    if login != ACCOUNT:
                        raise AccessDenied("当前 CLI 账号与指定账号不符")
                    if not refresh_at:
                        reserve_request("user")
                        if request("user")[0]["login"] != ACCOUNT:
                            raise AccessDenied("GitHub API 身份与指定账号不符")
                    heads, queue = schedule(progress, now, polling)
                    active_jobs = set(outstanding.values())
                    queue = deque(job for job in queue if job not in active_jobs)
                    refresh_at = now + 30
                cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).date().isoformat()
                for future in [f for f in outstanding if f.done()]:
                    kind, repo, item = outstanding.pop(future)
                    try:
                        result = future.result()
                        if kind == "discover":
                            if result:
                                refresh_at = now
                            else:
                                search_at = now + REFRESH
                        elif kind == "head":
                            rows, _ = result
                            groups = defaultdict(dict)
                            for row in rows:
                                add_run(groups, repo, cutoff, row)
                            found = append_leads(repo, groups)
                            key = repo + "/" + item
                            polling[key] = head_poll_interval(polling.get(key, {}), rows, found)
                            save(polling_file, polling)
                            progress[key] = now
                            save(progress_file, progress)
                            print(f"head {repo} {item}; new run pairs {found}", flush=True)
                    except AccessDenied:
                        raise
                    except Exception as exc:
                        retry_at[(kind, repo, item)] = now + 60
                        print("Retry after one minute:", kind, repo, str(exc)[:150], flush=True)
                busy = {job[1] for job in outstanding.values()}
                for _ in range(len(queue)):
                    if len(outstanding) >= WORKERS:
                        break
                    job = queue.popleft()
                    kind, repo, item = job
                    if repo in busy:
                        queue.append(job)
                        continue
                    if retry_at.get(job, 0) > now:
                        continue
                    if kind == "head" and now - progress.get(repo + "/" + item, 0) < polling.get(repo + "/" + item, {}).get("interval", REFRESH):
                        continue
                    future = (pool.submit(scan, (repo, item), cutoff) if kind == "head"
                              else pool.submit(work, (repo, item)))
                    outstanding[future] = job
                    busy.add(repo)
                # Existing repo work has priority. A single search may use one spare slot.
                if (len(outstanding) < WORKERS and discovery_job not in outstanding.values()
                        and now >= max(search_at, retry_at.get(discovery_job, 0))):
                    outstanding[pool.submit(expand)] = discovery_job
                    search_at = now + 60
                budget = read(STORE / "budget.json", {})
                if not (STORE / "pause.json").exists():
                    save(STORE / "status.json", dict(account=ACCOUNT, state="running", workers=WORKERS,
                         active=len(outstanding), tasks=[list(t) for t in outstanding.values()],
                         timestamp=now, remaining=budget.get("remaining"), reserve=RESERVE,
                         targets=len(heads), scanned_targets=len(progress), refresh_seconds=REFRESH))
                if outstanding:
                    wait(outstanding, timeout=5, return_when=FIRST_COMPLETED)
                else:
                    reserve_request("rate_limit")
                    time.sleep(5)
            except AccessDenied as exc:
                if not (STORE / "pause.json").exists():
                    pause(str(exc), None, session)
                return
            except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                print("Transient scan error:", str(exc)[:150], flush=True)
                time.sleep(10)


# --- [resume_quota_scan] ---
import argparse
import fcntl
import json
import os
import subprocess
import sys
import time



def release_pause(reset):
    pause = STORE / "pause.json"
    snapshot = pause.read_bytes()
    record = json.loads(snapshot)
    if (record.get("account") != ACCOUNT or not isinstance(record.get("remaining"), int)
            or record["remaining"] > record.get("reserve", RESERVE) or "预留线" not in record.get("reason", "")):
        raise SystemExit("Pause requires separate review")
    if record["remaining"] > RESERVE:
        live = json.loads(subprocess.check_output(["gh","api","rate_limit"],timeout=40))["resources"]["core"]
        reset = 0 if live["remaining"] > RESERVE else live["reset"]
    for attempt in range(3):
        time.sleep(max(0, reset + 5 - time.time()))
        if not pause.exists() or pause.read_bytes() != snapshot:
            return
        backoff = ROOT / "api-backoff.json"
        if backoff.exists():
            until = json.loads(backoff.read_bytes()).get("until", 0)
            if until > time.time():
                reset = max(reset, until)
                continue
        raw = subprocess.check_output(["gh", "api", "--include", "user"], timeout=40)
        head, _, body = raw.replace(b"\r\n", b"\n").partition(b"\n\n")
        headers = dict(line.lower().split(b": ", 1) for line in head.splitlines() if b": " in line)
        if json.loads(body)["login"] != ACCOUNT or headers.get(b"x-ratelimit-resource") != b"core":
            return
        remaining = int(headers[b"x-ratelimit-remaining"])
        reset = int(headers[b"x-ratelimit-reset"])
        if remaining <= RESERVE:
            if reset <= time.time():
                return
            continue
        with (STORE / "budget.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not pause.exists() or pause.read_bytes() != snapshot:
                return
            save(STORE / "budget.json", dict(remaining=remaining, reset=reset, sampled=time.time()))
            pause.rename(STORE / f"quota-pause-{time.time_ns()}.record")
        print(f"Resuming {ACCOUNT}, {remaining} core requests at last check", flush=True)
        return True


def supervise(reset=None):
    if not ACCOUNT:
        raise SystemExit("Set HARDCI_OWNER to the authenticated GitHub account.")
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "scanner.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        pass
        while True:
            if _campaign_target_reached():
                return
            pause = STORE / "pause.json"
            if pause.exists():
                if reset is None:
                    budget = json.loads((STORE / "budget.json").read_bytes())
                    reset = budget["reset"]
                if not release_pause(reset):
                    return
            reset = None
            run_scanner()
            if not pause.exists():
                return

