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
from commit_range import MAX_COMMITS_DEFAULT, MAX_COMMITS_STREAK, OLD_RANGE_REASON, POLICY, file_reason
from patch_size import MIN_EFFECTIVE_LINES, effective_lines, line_minimum
from harbor_jobs import archived_jobs, attempt_jobs
from job_matching import descriptors, pair_failed_job
import yaml
from workflow_yaml import load_workflow
from failure_signatures import signature, silenced_type_error
from replay import ROOT, SOURCE, api as github_api, clean, save

from patch_size import patch_summary, patch_line_ceiling, SKIP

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
STORE=ROOT/"harvest"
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
    path=STORE/"repositories.json"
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
            invalid = STORE / "unparseable-workflows" / (c["sha"] + ".json")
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
    dest=STORE/"pairs"/repo.replace("/","__")/(a+"_"+b+"_"+str(w["id"]))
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
        (STORE/"queue-updated").touch()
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
