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
import random
import re
import shutil
import subprocess
import sys
import threading
import time
from urllib.parse import urlencode
import yaml

import cwci.core as core
from cwci.config import (
    EXCLUDE_REPOS,
    FILTERS,
    MINING_CONFIG,
    category_discovery_queries,
    compute_priority_score,
    effective_min_stars,
    match_categories,
)
from cwci.core import (
    CAMPAIGN_NAME,
    MAX_COMMITS_DEFAULT,
    MAX_COMMITS_STREAK,
    MIN_EFFECTIVE_LINES,
    MIN_TOTAL_CHANGES,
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
    classify_runner_labels,
    clean,
    collected_before_change,
    compare_reason,
    deliver,
    descriptors,
    effective_lines,
    file_reason,
    freeze,
    inspect,
    is_gate_only_job,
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
    substantive_line_ceiling,
    substantive_patch_summary,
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


_BLOBLESS_MIRROR_LOCKS: dict[str, threading.Lock] = {}
_BLOBLESS_MIRROR_LOCKS_GUARD = threading.Lock()
_BLOBLESS_MIRROR_REFRESH_SEC = 14400.0


def _mirror_lock(repo: str) -> threading.Lock:
    k = repo.casefold()
    with _BLOBLESS_MIRROR_LOCKS_GUARD:
        lk = _BLOBLESS_MIRROR_LOCKS.get(k)
        if lk is None:
            lk = threading.Lock()
            _BLOBLESS_MIRROR_LOCKS[k] = lk
        return lk


def _ensure_blobless_mirror(repo: str) -> Path | None:
    """Maintain a tiny bare blobless mirror (`--filter=blob:none`, 0 GitHub API calls) per repo."""
    mdir = HARVEST_STORE / "git-mirrors" / (repo.replace("/", "__") + ".git")
    stamp = mdir / ".cwci_fetched_at"
    with _mirror_lock(repo):
        now = time.time()
        if (mdir / "HEAD").is_file():
            if stamp.is_file() and (now - stamp.stat().st_mtime) < _BLOBLESS_MIRROR_REFRESH_SEC:
                return mdir
            try:
                subprocess.run(
                    ["git", "-C", str(mdir), "fetch", "--filter=blob:none", "--no-tags", "--quiet", "origin"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=15,
                    check=True,
                )
                stamp.write_text(str(int(now)))
                return mdir
            except Exception:
                return mdir
        mdir.parent.mkdir(parents=True, exist_ok=True)
        tmp = mdir.with_suffix(".git.tmp")
        shutil.rmtree(tmp, ignore_errors=True)
        try:
            subprocess.run(
                [
                    "git", "clone", "--bare", "--filter=blob:none", "--no-tags", "--quiet",
                    f"https://github.com/{repo}.git", str(tmp),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=20,
                check=True,
            )
            tmp.rename(mdir)
            stamp.write_text(str(int(now)))
            return mdir
        except Exception:
            shutil.rmtree(tmp, ignore_errors=True)
            return None


def _blobless_git_range(repo, wrong, right, *, max_commits=MAX_COMMITS_DEFAULT, head_repo=None, allow_same_base_amend=False):
    """Zero-API local git ancestry/diff/size check using blobless mirror; returns (compare_dict, reason) or None on fallback."""
    mdir = _ensure_blobless_mirror(repo)
    if mdir is None:
        return None
    env = dict(os.environ, GIT_TERMINAL_PROMPT="0")

    def _has_commit(sha: str) -> bool:
        try:
            return subprocess.run(
                ["git", "-C", str(mdir), "-c", "remote.origin.promisor=false", "cat-file", "-e", f"{sha}^{{commit}}"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=10,
            ).returncode == 0
        except (OSError, subprocess.SubprocessError):
            return False

    try:
        missing_shas = [s for s in (wrong, right) if not _has_commit(s)]
        if missing_shas:
            with _mirror_lock(repo):
                missing_shas = [s for s in (wrong, right) if not _has_commit(s)]
                if missing_shas:
                    remotes = ["origin"]
                    if head_repo and head_repo.casefold() != repo.casefold():
                        remotes.append(f"https://github.com/{head_repo}.git")
                    for rem in remotes:
                        subprocess.run(
                            ["git", "-C", str(mdir), "-c", "credential.helper=", "fetch", "--filter=blob:none", "--no-tags", "--depth=64", "--quiet", rem, *missing_shas],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=45,
                        )
                        missing_shas = [s for s in (wrong, right) if not _has_commit(s)]
                        if not missing_shas:
                            break
    except (OSError, subprocess.SubprocessError):
        return None
    if missing_shas:
        return None

    anc = subprocess.run(
        ["git", "-C", str(mdir), "merge-base", "--is-ancestor", wrong, right],
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env, timeout=15,
    )
    rev_range = f"{wrong}..{right}"
    if anc.returncode != 0:
        if not allow_same_base_amend:
            return None, "repair commit is not ahead of failing commit"
        mb_res = subprocess.run(
            ["git", "-C", str(mdir), "merge-base", wrong, right],
            capture_output=True, text=True, env=env, timeout=15,
        )
        mb = (mb_res.stdout or "").strip() if mb_res.returncode == 0 else ""
        if not mb:
            return None, "repair commit is not ahead of failing commit"
        behind_res = subprocess.run(
            ["git", "-C", str(mdir), "rev-list", "--count", f"{mb}..{wrong}"],
            capture_output=True, text=True, env=env, timeout=15,
        )
        ahead_res = subprocess.run(
            ["git", "-C", str(mdir), "rev-list", "--count", f"{mb}..{right}"],
            capture_output=True, text=True, env=env, timeout=15,
        )
        if behind_res.returncode != 0 or ahead_res.returncode != 0:
            return None, "repair commit is not ahead of failing commit"
        behind_cnt = int((behind_res.stdout or "0").strip() or 0)
        ahead_cnt = int((ahead_res.stdout or "0").strip() or 0)
        if not (1 <= behind_cnt <= 4 and 1 <= ahead_cnt <= max_commits):
            return None, "repair commit is not ahead of failing commit"
        mb_w = subprocess.run(
            ["git", "-C", str(mdir), "merge-base", wrong, "HEAD"],
            capture_output=True, text=True, env=env, timeout=15,
        )
        mb_r = subprocess.run(
            ["git", "-C", str(mdir), "merge-base", right, "HEAD"],
            capture_output=True, text=True, env=env, timeout=15,
        )
        if mb_w.returncode == 0 and mb_r.returncode == 0 and mb_w.stdout.strip() != mb_r.stdout.strip():
            return None, "repair commit is not ahead of failing commit"
        rev_range = f"{mb}..{right}"

    cnt_res = subprocess.run(
        ["git", "-C", str(mdir), "rev-list", "--count", rev_range],
        capture_output=True, text=True, env=env, timeout=15,
    )
    if cnt_res.returncode != 0:
        return None
    total_commits = int((cnt_res.stdout or "0").strip() or 0)
    merges_res = subprocess.run(
        ["git", "-C", str(mdir), "rev-list", "--merges", "--count", rev_range],
        capture_output=True, text=True, env=env, timeout=15,
    )
    has_merge = int((merges_res.stdout or "0").strip() or 0) > 0

    subj_res = subprocess.run(
        ["git", "-C", str(mdir), "log", "--format=%s", rev_range],
        capture_output=True, text=True, env=env, timeout=15,
    )
    commit_msgs = [ln.strip() for ln in (subj_res.stdout or "").splitlines() if ln.strip()]

    stat_res = subprocess.run(
        ["git", "-C", str(mdir), "diff", "--numstat", wrong, right],
        capture_output=True, text=True, env=env, timeout=45,
    )
    if stat_res.returncode != 0:
        return None
    files_list = []
    total_changes = 0
    for ln in (stat_res.stdout or "").splitlines():
        parts = ln.split("\t", 2)
        if len(parts) != 3:
            continue
        add_s, del_s, fname = parts
        adds = int(add_s) if add_s.isdigit() else 0
        dels = int(del_s) if del_s.isdigit() else 0
        ch = adds + dels
        total_changes += ch
        files_list.append({"filename": fname, "additions": adds, "deletions": dels, "changes": ch})

    reason = file_reason(
        len(files_list),
        has_merge,
        total_changes=total_changes,
        total_commits=total_commits,
        max_commits=max_commits,
    )
    if reason:
        return None, reason
    if commit_msgs and all(TRIVIAL_COMMIT_RE.search(m) for m in commit_msgs):
        return None, "trivial lint/format/docs/merge-only commits"

    diff_res = subprocess.run(
        ["git", "-C", str(mdir), "diff", "--no-ext-diff", "-U3", wrong, right],
        capture_output=True, env=env, timeout=60,
    )
    if diff_res.returncode != 0:
        return None
    raw_patch = diff_res.stdout.decode("utf-8", errors="replace")
    return {
        "status": "ahead",
        "total_commits": total_commits,
        "commits": [{"commit": {"message": m}} for m in commit_msgs],
        "files": files_list,
        "_raw_patch": raw_patch,
        "_source": "local_blobless_git",
    }, None


def github_range(repo, wrong, right, fetch, *, max_commits=MAX_COMMITS_DEFAULT, head_repo=None):
    endpoint = f"repos/{repo}/compare/{wrong}...{right}"
    key = repo+wrong+right+"/files"
    try:
        compare = cached(key, lambda: fetch(endpoint))
        active_endpoint = endpoint
    except RuntimeError as exc:
        if "HTTP 404" in str(exc) and head_repo and head_repo.casefold() != repo.casefold():
            active_endpoint = f"repos/{head_repo}/compare/{wrong}...{right}"
            compare = cached(head_repo+wrong+right+"/files", lambda: fetch(active_endpoint))
        else:
            raise
    def page(n):
        path = f"{active_endpoint}?per_page=100&page={n}"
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


def vet_workflow_offline(text: str) -> int:
    """Offline-Linux workflow screen aligned with ci-bench-test.

    Unlike legacy online-fork `vet()`, this does NOT reject mixed-OS matrices
    (ubuntu + macos/windows), Docker/Buildx/Gradle/local actions, >12-job
    matrices, or sibling jobs mentioning GITHUB_TOKEN/github.event. It only
    requires valid YAML, a CI trigger, and at least one job targeting hosted Ubuntu.
    """
    cfg = load_workflow(text)
    if not isinstance(cfg, dict) or not cfg.get("jobs"):
        raise Ineligible("unusable workflow")
    events = cfg.get("on", [])
    if isinstance(events, str):
        events = [events]
    elif isinstance(events, dict):
        events = list(events.keys())
    if not set(events).intersection({"pull_request", "push", "workflow_call"}):
        raise Ineligible("no program CI trigger")

    from cwci.gha_engine.normalizer import check_workflow_offline_infeasible
    ubuntu_re = FILTERS["allowed_ubuntu"]
    self_hosted = FILTERS["self_hosted"]
    linux_jobs = 0
    for job_name, job in cfg["jobs"].items():
        if not isinstance(job, dict) or not job.get("steps"):
            continue
        raw_os = job.get("runs-on")
        runners: list[str] = []
        if isinstance(raw_os, str):
            val = raw_os.strip()
            m_mat = re.fullmatch(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", val)
            if m_mat:
                strat = job.get("strategy")
                mat = (strat.get("matrix") if isinstance(strat, dict) else None) or {}
                if isinstance(mat, dict):
                    dim = mat.get(m_mat.group(1))
                    if isinstance(dim, list):
                        runners.extend(str(v) for v in dim if isinstance(v, str))
                    for inc in mat.get("include") or ():
                        if isinstance(inc, dict) and isinstance(inc.get(m_mat.group(1)), str):
                            runners.append(inc[m_mat.group(1)])
                    if not runners and "ubuntu" in json.dumps(mat).lower():
                        runners.append("ubuntu-latest")
                elif isinstance(mat, str) and ("ubuntu" in mat.lower() or "linux" in mat.lower()):
                    runners.append("ubuntu-latest")
            elif "${{" in val:
                if "ubuntu" in val.lower() or "linux" in val.lower():
                    runners.append("ubuntu-latest")
            else:
                runners.append(val)
        elif isinstance(raw_os, list):
            runners.extend(str(v) for v in raw_os if isinstance(v, str))
        else:
            continue

        has_ubuntu = any(
            ubuntu_re.match(r.strip())
            and not any(p in r.lower() for p in self_hosted)
            for r in runners
        )
        if has_ubuntu:
            mini_wf = yaml.safe_dump({"on": "push", "jobs": {job_name: job}}, sort_keys=False)
            if not check_workflow_offline_infeasible(mini_wf):
                linux_jobs += 1

    if linux_jobs == 0:
        raise Ineligible("no offline-feasible hosted Ubuntu Linux jobs in workflow")
    return linux_jobs


def prepare(t,explicit):
    wf=t["workflows"][0]["workflow"]
    meta=cached(t["repository"],lambda:github_api("repos/"+t["repository"]))
    slug=meta["full_name"]
    req_stars=effective_min_stars(slug)
    if meta.get("private") or meta.get("archived") or meta.get("stargazers_count",0)<req_stars:
        raise Ineligible(f"requires an active public repository with at least {req_stars} stars")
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


REPOS = list(dict.fromkeys((MINING_CONFIG.get("repo_selection") or {}).get("seed_repos") or []))
COVERAGE_POLICY = 6
HARVEST_STORE = ROOT / "harvest"
STOP_WORDS = FILTERS["trivial_wf"]
DEFAULT_BRANCHES = FILTERS["default_branches"]
SUBSTANTIVE_CHECK_RE = re.compile(
    r"\b(?:test|tests|pytest|unittest|jest|vitest|mocha|ava|cargo\s+test|go\s+test|mvn\s+test|"
    r"gradle\s+test|phpunit|rspec|ctest|build|compile|package|bundle|docker|migration|migrate|"
    r"schema|architecture|integration|e2e|codegen|proto|mypyc|cibuildwheel)\b",
    re.I,
)
TRIVIAL_CHECK_RE = FILTERS["trivial_job"]
TRIVIAL_COMMIT_RE = FILTERS["trivial_commit"]
HARD_INFRA_LOG_RE = FILTERS["flake_log"]
TRANSIENT_NET_LOG_RE = FILTERS["transient_net"]
SECRET_LOG_RE = FILTERS["secret_log"]
RUNTIME_DEP_UPGRADE_RE = FILTERS["runtime_dep_upgrade"]
DIND_OR_HEAVY_GUI_RE = FILTERS["dind_or_heavy_gui"]
DIND_BYPASS_RE = FILTERS["dind_bypass"]
TEST_FILE_RE = re.compile(
    r"(?:^|/)tests?/|__tests__|_test\.go$|\.test\.[cm]?[jt]sx?$|\.spec\.[cm]?[jt]sx?$|test-data/",
    re.I,
)
EXPLICIT_SKIP_EXTRA_RE = re.compile(
    r"^\+(?!\+\+).*(?:pytest\.skip\(|\bmark\.xfail\b|\bit\.skip\(|\btest\.skip\(|\bmarkTestSkipped\(|skip\s+the\s+test)",
    re.I | re.M,
)
CONDITIONAL_SKIP_RETURN_RE = re.compile(
    r"^\+(?!\+\+).*(?:if\b[^\n]*(?:legacy|skip|flaky|disable|workaround|ci_only|skip_test)[^\n]*\breturn\b|\breturn\s*;\s*(?://.*)?$)",
    re.I | re.M,
)
_LINE_IF_KW_RE = re.compile(r"\bif\b", re.I)
_LINE_COND_SKIP_KW_RE = re.compile(r"(?:legacy|skip|flaky|disable|workaround|ci_only|skip_test)", re.I)
_LINE_RETURN_KW_RE = re.compile(r"\breturn\b", re.I)
_LINE_BARE_RETURN_RE = re.compile(r"\breturn\s*;\s*(?://.*)?$", re.I)
_LINE_EARLY_SKIP_KW_RE = re.compile(r"(?:legacy_indexer|skip_test|skip_ci|flaky)", re.I)
_LINE_BLOCK_RETURN_RE = re.compile(r"(?:\{\s*return\b|:\s*return\b)", re.I)
_MAX_SKIP_CHECK_LINE_LEN = 2000
SERVICE_HINT_RE = re.compile(
    r"(?:postgres|pg_|psql|redis|valkey|mysql|mariadb|mongo|kafka|nats|minio|clickhouse|elastic|opensearch|rabbitmq|memcached|compose|service|migration)",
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
CI_BUILD_CONFIG_RE = FILTERS["ci_build"]
LOG_LIMIT = 12_000_000
SCREEN_POLICY = f"{POLICY}-lines-{MIN_EFFECTIVE_LINES}-renames-v2"
CURSOR_POLICIES = {SCREEN_POLICY, f"{POLICY}-lines-3-renames-v1", f"{POLICY}-lines-{MIN_EFFECTIVE_LINES}-renames-v1"}
RECHECK_REASONS = {
    OLD_RANGE_REASON,
    "insufficient substantive changes",
    "missing actionable matching failure",
    "commit range changes zero or more than 25 files",
    "commit range exceeds 4 commits",
    "historical failed job lacks a usable diagnostic",
}
FIX_PR_TITLE_RE = re.compile(
    r"(?:^fix\s*\((?:ci|build|docker|workflow|actions|test|deps)\)|"
    r"\bfix(?:es|ed)?\b.*\b(?:ci|build|docker|workflow|actions|pipeline|matrix|migration|compile)\b)",
    re.I,
)


def is_trivial_only_failure(job_name, step_names):
    if is_gate_only_job(job_name, step_names):
        return True
    steps_text = " ".join(step_names or ())
    if steps_text and TRIVIAL_CHECK_RE.search(steps_text) and not SUBSTANTIVE_CHECK_RE.search(steps_text):
        return True
    combined = f"{job_name} {steps_text}"
    return bool(TRIVIAL_CHECK_RE.search(combined) and not SUBSTANTIVE_CHECK_RE.search(combined))


TIMING_ASSERT_FLAKE_LOG_RE = re.compile(
    r"(?:\.elapsed\(\)\s*<=?\s*Duration::from_(?:millis|micros)\s*\(\s*\d+\s*\)|"
    r"performance\.now\(\)[^\n]{0,80}toBeLessThan|"
    r"Date\.now\(\)[^\n]{0,80}toBeLessThan|"
    r"AssertionError:[^\n]{0,80}\btook\s+\d+(?:\.\d+)?\s*ms\b[^\n]{0,40}\bexpected\s*<)",
    re.I,
)


def is_transient_infra_log(log_text, patch_text=""):
    if not log_text:
        return False
    safe_log = "\n".join(line[:2000] for line in log_text.splitlines())
    if HARD_INFRA_LOG_RE.search(safe_log) or SECRET_LOG_RE.search(safe_log):
        return True
    m = TRANSIENT_NET_LOG_RE.search(safe_log)
    if m and m.group(0) not in (patch_text or ""):
        return True
    mt = TIMING_ASSERT_FLAKE_LOG_RE.search(safe_log)
    if mt and mt.group(0) not in (patch_text or ""):
        return True
    return False


def is_suspected_test_skip_patch(patch_text, paths=()):
    """Reject patches that make CI green by skipping/disabling tests (including early-return bypasses).

    Uses strictly linear O(N) per-line checks (skipping minified >2000-char lines) to prevent
    catastrophic regex backtracking (ReDoS) from holding the Python GIL across scanner workers.
    """
    if not patch_text:
        return False
    added_lines = [
        line for line in patch_text.splitlines()
        if line.startswith("+") and not line.startswith("+++") and len(line) <= _MAX_SKIP_CHECK_LINE_LEN
    ]
    if not added_lines:
        return False
    short_added = "\n".join(added_lines)
    if SKIP.search(short_added) or EXPLICIT_SKIP_EXTRA_RE.search(short_added):
        return True
    test_only = bool(paths) and all(TEST_FILE_RE.search(p) for p in paths)
    for line in added_lines:
        if test_only:
            if _LINE_BARE_RETURN_RE.search(line):
                return True
            m_if = _LINE_IF_KW_RE.search(line)
            if m_if:
                m_kw = _LINE_COND_SKIP_KW_RE.search(line, m_if.end())
                if m_kw and _LINE_RETURN_KW_RE.search(line, m_kw.end()):
                    return True
        m_if = _LINE_IF_KW_RE.search(line)
        if m_if:
            m_kw = _LINE_EARLY_SKIP_KW_RE.search(line, m_if.end())
            if m_kw and _LINE_BLOCK_RETURN_RE.search(line, m_kw.end()):
                return True
    return False


def is_unrunnable_dind_or_gui_log(log_text, job_name="", step_names=()):
    """Detect DinD / testcontainers / Android SDK / heavy browser E2E unless sidecar bypass is configured."""
    safe_log = "\n".join(line[:2000] for line in (log_text or "").splitlines())
    combined = f"{job_name}\n{' '.join(step_names or ())}\n{safe_log}"
    if DIND_BYPASS_RE.search(combined):
        return False
    return bool(DIND_OR_HEAVY_GUI_RE.search(combined))


def fetch_workflow_yaml_cached(repo, snapshot_sha, wf_path, fetch=None):
    """Fetch and parse a historical workflow YAML at snapshot_sha using the shared disk cache."""
    if not (repo and snapshot_sha and wf_path):
        return None
    fetcher = fetch or api
    key = repo + snapshot_sha + wf_path
    try:
        payload = cached(key, lambda: fetcher(f"repos/{repo}/contents/{wf_path}?ref={snapshot_sha}"))
    except RuntimeError as exc:
        if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
            return None
        raise
    try:
        raw = base64.b64decode(payload["content"])
        return load_workflow(raw)
    except Exception:
        return None


def _scan_target_unrunnable_reason(wf_def, failed_job_names):
    """Run compiler's target_unrunnable_reason early at scan time to avoid wasting audit/build cycles."""
    if not isinstance(wf_def, dict) or not isinstance(wf_def.get("jobs"), dict):
        return None
    from . import compiler as _compiler
    prot_ids = _compiler.fault_job_ids(wf_def, list(failed_job_names))
    if not prot_ids:
        return None
    return _compiler.target_unrunnable_reason(wf_def, prot_ids)


def cached_workflow_services(repo, snapshot_sha, wf_path):
    """Inspect cached workflow YAML for declared `services:` images without issuing extra API requests."""
    if not (repo and snapshot_sha and wf_path):
        return []
    key = repo + snapshot_sha + wf_path
    cache_path = CACHE / (hashlib.sha256(key.encode()).hexdigest() + ".json")
    if not cache_path.is_file():
        return []
    try:
        payload = json.loads(cache_path.read_bytes())
        raw = base64.b64decode(payload["content"]).decode(errors="replace")
        wf = yaml.safe_load(raw)
    except Exception:
        return []
    if not isinstance(wf, dict) or not isinstance(wf.get("jobs"), dict):
        return []
    found = []
    for job in wf["jobs"].values():
        if not isinstance(job, dict) or not isinstance(job.get("services"), dict):
            continue
        for svc_name, svc_spec in job["services"].items():
            if isinstance(svc_spec, dict) and svc_spec.get("image"):
                found.append(f"{svc_name}:{svc_spec['image']}")
            else:
                found.append(str(svc_name))
    return sorted(set(found))


def has_causal_diff_overlap(log_text, changed, patch_text, workflow_changed=False):
    """Reject intra-PR flaky failures whose error log has zero module/file/symbol overlap with the repair diff."""
    if workflow_changed or any(CI_BUILD_CONFIG_RE.search(p) for p in (changed or {})):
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


def classify_difficulty_signals(
    changed,
    fault_jobs,
    before,
    meta=None,
    raw_paths=(),
    log_text="",
    *,
    workflow_name="",
    non_trivial_failures=(),
    runner_types=None,
    total_changes=None,
    num_commits=1,
    services=(),
):
    info = meta or {}
    paths = list(dict.fromkeys([*(changed or {}).keys(), *(raw_paths or ())]))
    has_ci_or_build = any(CI_BUILD_CONFIG_RE.search(p) for p in paths)
    has_code = any(not CI_BUILD_CONFIG_RE.search(p) for p in (changed or {}).keys())
    basenames = {Path(p).name for p in paths if len(Path(p).name) >= 4}
    direct_hit = bool(log_text and any(bn in log_text for bn in basenames))
    failed_jobs_count = len(non_trivial_failures) if non_trivial_failures else len(before or ())
    multi_failed_jobs = failed_jobs_count >= 2
    runner_vals = list((runner_types or {}).values())
    all_linux_failed = bool(runner_vals) and all(rt == "hosted_ubuntu" for rt in runner_vals)
    wf_and_job_names = [workflow_name] + [j.get("name", "") for j, _ in (non_trivial_failures or ())]
    wf_and_job_names = [s for s in wf_and_job_names if s]
    service_blob = " ".join([*wf_and_job_names, *services])
    has_service_sidecar = bool(services) or bool(SERVICE_HINT_RE.search(service_blob))
    pure_test_only = bool(paths) and not has_ci_or_build and all(TEST_FILE_RE.search(p) for p in paths)
    used_first_fail = bool(info.get("mining_path") == "path_b_streak_span")
    runtime_dep_upgrade = bool(log_text and RUNTIME_DEP_UPGRADE_RE.search(log_text))

    inferred_changes = sum(
        int(v) if isinstance(v, (int, float)) else len(v)
        for v in (changed or {}).values()
    )
    base_signals = dict(
        mining_path=info.get("mining_path", "path_a_pr_step"),
        fail_streak=max(1, int(info.get("fail_streak", 1))),
        seesaw=bool(info.get("seesaw", False)),
        cross_layer_edit=bool(has_ci_or_build and has_code),
        partial_matrix_failure=bool(before and any(j.get("conclusion") == "success" for j in fault_jobs)),
        multi_failed_jobs=multi_failed_jobs,
        failed_jobs_count=failed_jobs_count,
        has_service_sidecar=has_service_sidecar,
        services=list(services or ()),
        all_linux_failed=all_linux_failed,
        used_first_fail=used_first_fail,
        num_files=len(paths),
        total_changes=int(total_changes if total_changes is not None else inferred_changes),
        num_commits=max(1, int(num_commits or 1)),
        pure_test_only=pure_test_only,
        runtime_dep_upgrade_detected=runtime_dep_upgrade,
        signal_indirection="indirect_high_value" if (log_text and not direct_hit) else "direct_file_mentioned",
    )
    cat_ctx = dict(
        base_signals,
        paths=paths,
        workflows_or_jobs=wf_and_job_names,
        log_text=log_text,
        workflows_count=1,
    )
    matched_cats = match_categories(cat_ctx)
    score, breakdown = compute_priority_score(
        dict(base_signals, paths=paths),
        matched_cats,
    )
    base_signals["hard_categories"] = matched_cats
    base_signals["complexity_score"] = score
    base_signals["score_breakdown"] = breakdown
    return base_signals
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
_RAW_LANGUAGES = list((MINING_CONFIG.get("repo_selection") or {}).get("discovery_languages") or [
    "Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby",
    "Rust", "Java", "C#", "Kotlin", "Scala", "C++", "C", "Swift", "R",
])
if os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no"):
    _SMALL_FIRST_LANGS = ["Go", "Python", "TypeScript", "JavaScript", "PHP", "Ruby"]
    LANGUAGES = [l for l in _SMALL_FIRST_LANGS if l in _RAW_LANGUAGES] + [l for l in _RAW_LANGUAGES if l not in _SMALL_FIRST_LANGS]
else:
    LANGUAGES = _RAW_LANGUAGES
_SMALL_000_QUERIES = [
    'language:"Go" topic:postgresql stars:250..45000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:fastapi stars:300..50000 size:1500..150000 fork:false archived:false',
    'language:"Go" topic:distributed-systems stars:250..45000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:asyncio stars:250..50000 size:1500..150000 fork:false archived:false',
    'language:"Go" topic:grpc stars:250..45000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:sqlalchemy stars:250..50000 size:1500..150000 fork:false archived:false',
    'language:"Go" topic:redis stars:250..45000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:mcp stars:250..50000 size:1500..140000 fork:false archived:false',
    'language:"TypeScript" topic:mcp stars:250..50000 size:1500..80000 fork:false archived:false',
    'language:"Go" topic:proxy stars:250..40000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:redis stars:250..50000 size:1500..150000 fork:false archived:false',
    'language:"Go" topic:oauth2 stars:250..45000 size:1500..160000 fork:false archived:false',
    'language:"Python" topic:pydantic stars:250..50000 size:1500..140000 fork:false archived:false',
    'language:"TypeScript" topic:graphql stars:300..50000 size:1500..80000 fork:false archived:false',
    'language:"Go" topic:kubernetes stars:300..35000 size:1500..150000 fork:false archived:false',
    'language:"Python" topic:pytest stars:250..50000 size:1500..140000 fork:false archived:false',
]
DISCOVERY_QUERIES = (
    _SMALL_000_QUERIES + list((MINING_CONFIG.get("repo_selection") or {}).get("discovery_queries") or [])
    if os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
    else list((MINING_CONFIG.get("repo_selection") or {}).get("discovery_queries") or [])
)


def _accepted_category_counts():
    counts = Counter()
    accepted_dir = ROOT / "harbor-intake" / CAMPAIGN_NAME / "accepted"
    if not accepted_dir.is_dir():
        return counts
    for p in accepted_dir.glob("*/*.json"):
        try:
            doc = json.loads(p.read_bytes())
        except Exception:
            continue
        for cid in doc.get("hard_categories") or ():
            counts[cid] += 1
    return counts


_GHARCHIVE_SYSTEMS_RE = re.compile(
    r"(?:compiler|interp|vm\b|bytecode|wasm|parser|linter|lsp|typecheck|sql|db\b|database|storage|lsm|raft|crdt|vector|index|query|orm|migrat|bundler|monorepo|runtime|engine|kernel|proxy|broker|cache|kv|grpc|rpc|sync|tokio|async|polars|duck|arrow|postgres|redis|kafka|nats|mysql|sqlite)",
    re.I,
)


def _expand_from_gharchive(state: dict) -> list[str]:
    """Zero-API continuous repo discovery from public hourly GH Archive snapshots (data.gharchive.org)."""
    import urllib.request

    now_utc = datetime.now(timezone.utc)
    hour_offset = 2 + (int(state.get("gharchive_cursor", 0) or 0) % 72)
    target = now_utc - timedelta(hours=hour_offset)
    url = f"https://data.gharchive.org/{target.strftime('%Y-%m-%d')}-{target.hour}.json.gz"
    state["gharchive_cursor"] = int(state.get("gharchive_cursor", 0) or 0) + 1
    req = urllib.request.Request(url, headers={"User-Agent": "CrossWorkFlowCI-Research-Collector/1.0"})
    pr_counts: Counter = Counter()
    push_counts: Counter = Counter()
    try:
        with urllib.request.urlopen(req, timeout=45) as resp:
            with gzip.GzipFile(fileobj=resp) as gz:
                for raw_line in gz:
                    try:
                        ev = json.loads(raw_line)
                    except Exception:
                        continue
                    etype = ev.get("type")
                    if etype not in ("PullRequestEvent", "PushEvent"):
                        continue
                    rname = (ev.get("repo") or {}).get("name") or ""
                    if not rname or "/" not in rname or rname.casefold() in EXCLUDE_REPOS:
                        continue
                    if re.search(r"exploit|pentest|malware|offensive|cve-\d", rname, re.I):
                        continue
                    if etype == "PullRequestEvent":
                        pr_counts[rname] += 1
                    else:
                        push_counts[rname] += 1
    except Exception:
        return []
    discovered = []
    for rname, pcnt in pr_counts.most_common(400):
        if pcnt >= 3 or (pcnt >= 1 and _GHARCHIVE_SYSTEMS_RE.search(rname)):
            discovered.append(rname)
    for rname, scnt in push_counts.most_common(300):
        if scnt >= 4 and _GHARCHIVE_SYSTEMS_RE.search(rname) and rname not in pr_counts:
            discovered.append(rname)
    return list(dict.fromkeys(discovered))[:120]


def expand():
    path = HARVEST_STORE / "repositories.json"
    state = read(path, {"repos": [], "cursor": 0})
    if os.environ.get("CWCI_GHARCHIVE_DISCOVERY") == "1":
        gha_repos = _expand_from_gharchive(state)
        if gha_repos:
            existing_cf = {r.casefold() for r in state.get("repos") or []}
            for r in gha_repos:
                if r.casefold() not in existing_cf:
                    state["repos"].append(r)
                    existing_cf.add(r.casefold())
            save(path, state)
            return state["repos"]
    cursor = state["cursor"]
    active = (datetime.now(timezone.utc).date() - timedelta(days=21)).isoformat()
    # First prioritize under-quota category queries + topic-based heavy CI queries
    # (from configs/categories.json + configs/mining.default.json), then interleave language x star buckets.
    merged_queries = list(dict.fromkeys([
        *category_discovery_queries(_accepted_category_counts()),
        *DISCOVERY_QUERIES,
    ]))
    sel_cfg = MINING_CONFIG.get("repo_selection") or {}
    base_min_stars = int(sel_cfg.get("min_stars", 1000))
    stars = [">10000", "2000..10000", "1000..1999"]
    if base_min_stars < 1000:
        stars.append(f"{base_min_stars}..999")
    topic_slots = len(merged_queries) * 2
    max_lang_slots = len(LANGUAGES) * len(stars) * 10
    if cursor >= topic_slots + max_lang_slots:
        # Wrap cleanly into a new discovery epoch so new category queries & freshly active
        # high-star repos continue to be discovered instead of stalling permanently.
        cursor = 0
        state["cursor"] = 0
        state["epoch"] = int(state.get("epoch", 0) or 0) + 1
    if cursor < topic_slots:
        q_idx = cursor % len(merged_queries)
        page = 1 + cursor // len(merged_queries)
        query = f"{merged_queries[q_idx]} pushed:>={active}"
        ep = "search/repositories?" + urlencode(dict(q=query, sort="stars", order="desc", per_page=30, page=page))
    else:
        lang_cursor = cursor - topic_slots
        lang = LANGUAGES[lang_cursor % len(LANGUAGES)]
        bucket = stars[(lang_cursor // len(LANGUAGES)) % len(stars)]
        page = 1 + lang_cursor // (len(LANGUAGES) * len(stars))
        size_q = (
            "size:2000..180000"
            if os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
            else "size:>=2000"
        )
        query = f'language:"{lang}" stars:{bucket} {size_q} pushed:>={active} fork:false archived:false is:public'
        ep = "search/repositories?" + urlencode(dict(q=query, sort="updated", order="desc", per_page=60, page=page))
    found = api(ep)
    fresh_found = []
    for r in found.get("items") or []:
        full_name = r.get("full_name") or ""
        desc_blob = " ".join([
            full_name,
            str(r.get("description") or ""),
            " ".join(str(t) for t in (r.get("topics") or ()) if t),
        ])
        if (
            full_name
            and full_name.casefold() not in EXCLUDE_REPOS
            and not r.get("disabled")
            and not r.get("fork")
            and not r.get("archived")
            and int(r.get("stargazers_count", 0) or 0) >= effective_min_stars(full_name)
            and not re.search(r"exploit|pentest|malware|offensive|cve-\d", full_name, re.I)
            and not _GUI_OR_HEAVY_TRAP_META_RE.search(desc_blob)
        ):
            md_cache_path = CACHE / (hashlib.sha256(full_name.encode()).hexdigest() + ".json")
            if not md_cache_path.is_file():
                try:
                    save(md_cache_path, r)
                except Exception:
                    pass
            fresh_found.append(full_name)
    existing_repos = list(state.get("repos") or [])
    seen_cf = set()
    merged_repos = []
    for rn in [*fresh_found, *existing_repos]:
        if isinstance(rn, str) and rn.casefold() not in seen_cf:
            seen_cf.add(rn.casefold())
            merged_repos.append(rn)
    state["repos"] = merged_repos
    state["cursor"] += 1
    save(path, state)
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


def workflows(repo, wanted=None):
    if repo.casefold() in EXCLUDE_REPOS:
        return []
    sel_cfg = MINING_CONFIG.get("repo_selection") or {}
    min_stars = effective_min_stars(repo)
    min_size_kb = int(sel_cfg.get("min_size_kb", 1500))
    max_wfs = int((MINING_CONFIG.get("mining") or {}).get("max_workflows_per_repo", 10))
    md = cached(repo, lambda: api("repos/" + repo))
    min_stars = effective_min_stars(md.get("full_name") or repo)
    if (
        md["archived"]
        or md["fork"]
        or int(md.get("stargazers_count", 0) or 0) < min_stars
        or int(md.get("size", 2000) or 0) < min_size_kb
    ):
        return []
    repo = md["full_name"]
    if repo.casefold() in EXCLUDE_REPOS:
        return []
    snap = cached(repo + "/snapshot", lambda: api("repos/" + repo + "/commits/" + md["default_branch"])["sha"])
    all_workflows = cached(repo + snap + "/workflows", lambda: api(f"repos/{repo}/actions/workflows?per_page=100")["workflows"])
    def rank(w):
        return (not re.search("test|^ci$|verify|build|integ|docker|e2e", w["name"], re.I), w["path"])
    out = []
    known = {t["workflows"][0]["workflow"] for t in read(ROOT / "inventory.json", [])
             if t["repository"].lower() == repo.lower()}
    eligible = [
        w for w in all_workflows
        if w["state"] == "active"
        and w["path"].startswith(".github/workflows/")
        and not STOP_WORDS.search(w["path"])
        and not STOP_WORDS.search(w.get("name") or "")
        and (wanted is None or (w["id"], w["path"]) in wanted)
    ]
    ordered = sorted(eligible, key=lambda v: (v["path"] not in known, rank(v)))
    for w in batched_workflows(repo, snap, ordered):
        try:
            c = cached(repo + snap + w["path"], lambda: api(f"repos/{repo}/contents/{w['path']}?ref={snap}"))
            invalid = HARVEST_STORE / "unparseable-workflows" / (c["sha"] + ".json")
            if invalid.is_file():
                continue
            try:
                cost = vet_workflow_offline(base64.b64decode(c["content"]).decode())
            except yaml.YAMLError as exc:
                save(invalid, dict(repository=repo, path=w["path"], sha=c["sha"], reason=str(exc)))
                continue
        except Ineligible:
            continue
        except RuntimeError as e:
            if "HTTP 404" in str(e):
                continue
            raise
        out.append((cost, w))
        if wanted is None and len(out) >= max_wfs:
            break
    return [w for _, w in sorted(out, key=lambda p: p[0])]


def inspect_pair(repo, w, bad, good, fetch=api, meta=None):
    if repo.casefold() in EXCLUDE_REPOS:
        return False
    a, b = bad["head_sha"], good["head_sha"]
    if a == b:
        return False
    dest = HARVEST_STORE / "pairs" / repo.replace("/", "__") / (a + "_" + b + "_" + str(w["id"]))
    previous = read(dest / "assessment.json", {})
    same_pr_amend_ok = bool(
        os.environ.get("CWCI_ALLOW_PR_AMEND_PAIRS", "1") == "1"
        and (
            (bad.get("pull_requests") and bad.get("pull_requests") == good.get("pull_requests"))
            or (
                bad.get("event") == "pull_request"
                and good.get("event") == "pull_request"
                and bad.get("head_branch")
                and bad.get("head_branch") == good.get("head_branch")
                and str(bad.get("head_branch")).lower() not in DEFAULT_BRANCHES
            )
        )
    )
    prev_reason = str(previous.get("reason") or "") if previous else ""
    cur_policy = read(ROOT / "harbor-intake/policy.json", {}) if previous else {}
    cur_hf_v2 = bool(cur_policy.get("hard_funnel_v2")) if cur_policy else bool(read(ROOT / "harbor-intake/policy.json", {}).get("hard_funnel_v2"))
    if previous and prev_reason not in RECHECK_REASONS and not (
        same_pr_amend_ok
        and not previous.get("amend_checked")
        and prev_reason in ("wrong commit is not an ancestor", "repair commit is not ahead of failing commit")
    ):
        if cur_hf_v2 and not previous.get("hf_v2_checked") and prev_reason == "insufficient independent core source edits":
            pass
        else:
            m_rng = re.match(r"commit range total line changes outside \[(\d+),", prev_reason)
            m_prev = re.match(r"fewer than (\d+) (?:non-test )?effective lines", prev_reason)
            if m_rng and int(m_rng.group(1)) > MIN_TOTAL_CHANGES:
                pass
            elif m_prev:
                cur_min = int(cur_policy.get("minimum_developer_effective_lines", MIN_EFFECTIVE_LINES))
                if int(m_prev.group(1)) <= cur_min:
                    return False
            else:
                return bool(previous.get("eligible"))
    amend_checked = False
    def skip(reason):
        rec = dict(eligible=False, reason=reason)
        if amend_checked:
            rec["amend_checked"] = True
        if cur_hf_v2:
            rec["hf_v2_checked"] = True
        save(dest / "assessment.json", rec)
        return False
    if int(good.get("run_attempt") or 1) != 1:
        return skip("passing run required re-run attempt > 1 (flaky)")
    is_fix_pr_path_b = (meta or {}).get("mining_path") == "path_b_fix_pr"
    if not is_fix_pr_path_b:
        for run_side in (bad, good):
            ev = run_side.get("event")
            br = run_side.get("head_branch") or ""
            if ev == "push" and (br.lower() in DEFAULT_BRANCHES or br.startswith(("release/", "hotfix/"))):
                return skip("default-branch push excluded under Path A")
    max_commits = MAX_COMMITS_STREAK if ((meta or {}).get("fail_streak", 1) >= 2 or (meta or {}).get("seesaw")) else MAX_COMMITS_DEFAULT
    files = None
    compare = None
    head_repo = ((good.get("head_repository") or {}).get("full_name")) or ((bad.get("head_repository") or {}).get("full_name"))
    source, record = local_range(repo, a, b)
    if record and (file_reason(record["files"], record["has_merge"], total_changes=record.get("total_changes"), total_commits=record.get("total_commits"), max_commits=max_commits) or record.get("diff_sha256")):
        reason = file_reason(record["files"], record["has_merge"], total_changes=record.get("total_changes"), total_commits=record.get("total_commits"), max_commits=max_commits)
        if reason:
            return skip(reason)
        raw_patch = (source / "developer.diff").read_bytes()
        if hashlib.sha256(raw_patch).hexdigest() != record["diff_sha256"]:
            raise ValueError("local Git diff digest mismatch")
        patch = raw_patch.decode(errors="replace")
    else:
        local_cmp = None
        if os.environ.get("CWCI_LOCAL_GIT_COMPARE") == "1":
            if same_pr_amend_ok:
                amend_checked = True
            local_cmp = _blobless_git_range(
                repo, a, b, max_commits=max_commits, head_repo=head_repo, allow_same_base_amend=same_pr_amend_ok
            )
        if local_cmp is not None:
            compare, reason = local_cmp
            if reason:
                return skip(reason)
            files = compare["files"]
            patch = compare["_raw_patch"]
        else:
            compare, reason = github_range(repo, a, b, fetch, max_commits=max_commits, head_repo=head_repo)
            if reason == "wrong commit is not an ancestor" and same_pr_amend_ok:
                _md_sz = int((read(CACHE / (hashlib.sha256(repo.encode()).hexdigest() + ".json"), {}) or {}).get("size") or 0)
                if _md_sz <= 150000:
                    amend_checked = True
                    amend_cmp = _blobless_git_range(
                        repo, a, b, max_commits=max_commits, head_repo=head_repo, allow_same_base_amend=True
                    )
                else:
                    amend_cmp = None
                if amend_cmp is not None:
                    compare_am, reason_am = amend_cmp
                    if not reason_am:
                        compare, reason = compare_am, None
                        files = compare["files"]
                        patch = compare["_raw_patch"]
            if reason:
                return skip(reason)
            if files is None:
                commits = compare.get("commits") or []
                commit_msgs = [((c.get("commit") or {}).get("message") or "").splitlines()[0].strip() for c in commits]
                if commit_msgs and all(TRIVIAL_COMMIT_RE.search(m) for m in commit_msgs if m):
                    return skip("trivial lint/format/docs/merge-only commits")
                files = compare["files"]
                patch = "".join("diff --git a/{0} b/{0}\n{1}\n".format(f["filename"], f.get("patch", "")) for f in files)
    raw_changed_files = list(dict.fromkeys(
        line.partition(" b/")[2].strip()
        for line in patch.splitlines()
        if line.startswith("diff --git ") and line.partition(" b/")[2].strip()
    ))
    changed = substantive_patch_summary(patch)
    if is_suspected_test_skip_patch(patch, raw_changed_files or list(changed.keys())):
        return skip("patch adds a skip, early-return bypass, or failure-suppression marker")
    policy = read(ROOT / "harbor-intake/policy.json", {})
    pair_id = f"{repo.casefold()}@{a}..{b}"
    ceiling = substantive_line_ceiling(changed, files)
    if policy and (pair_id not in policy["existing_pairs"] or pair_id in policy.get("reopened_pairs", [])):
        minimum = policy["minimum_developer_effective_lines"]
    else:
        prior_pairs = read(ROOT / "collection-policy-history.json", {}).get("prior_pairs", [])
        minimum = line_minimum(repo, a, b, prior_pairs)
    if minimum > 0 and ceiling is not None and ceiling < minimum:
        return skip(f"fewer than {minimum} effective lines")
    if (
        policy
        and (pair_id not in policy.get("existing_pairs", []) or pair_id in policy.get("reopened_pairs", []))
        and changed
    ):
        min_nt_files = int(policy.get("minimum_non_test_files", 0) or 0)
        min_nt_lines = int(policy.get("minimum_non_test_lines", 0) or 0)
        hf_v2_scan = bool(policy.get("hard_funnel_v2"))
        if min_nt_files >= 2 and min_nt_lines >= (35 if hf_v2_scan else 60):
            from cwci.auditor import hard_source_gate, non_test_changed_files
            if policy.get("hard_source_gate") and not hard_source_gate(repo, changed, patch, hard_funnel_v2=hf_v2_scan):
                return skip("insufficient independent core source edits")
            nt_files = non_test_changed_files({"changed": changed, "raw_changed_files": raw_changed_files})
            nt_lines = sum(int(changed.get(p, 0) or 0) for p in nt_files)
            if not nt_files:
                return skip("test-only or non-substantive patch")
            if len(nt_files) < 2:
                return skip(f"fewer than 2 non-test substantive files ({len(nt_files)})")
            eff_floor = min(35 if hf_v2_scan else 80, min_nt_lines)
            if nt_lines < eff_floor:
                return skip(f"fewer than {eff_floor} non-test effective lines ({nt_lines})")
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
    non_trivial_failures = [(j, steps) for j, steps in actionable_failures if not is_trivial_only_failure(j["name"], steps)]
    if not non_trivial_failures:
        return skip("trivial static/format/doc/spell/gate-only failure")

    # Enforce hosted-Ubuntu Linux runner gate directly at scan time (aligned with ci-bench-test).
    mining_cfg = MINING_CONFIG.get("mining") or {}
    require_linux = bool(mining_cfg.get("require_linux_reproducible", True))
    exclude_self_hosted = bool(mining_cfg.get("exclude_non_linux_only_failures", True))
    runner_types = {}
    for j, _steps in non_trivial_failures:
        labels = j.get("labels")
        if labels:
            runner_types[j["id"]] = classify_runner_labels(labels)
        else:
            # Backward-compatible fallback for archived test fixtures lacking job labels.
            jname = (j.get("name") or "").lower()
            if re.search(r"\b(?:windows|macos|darwin|ios|android|cuda|gpu|self-hosted)\b", jname):
                runner_types[j["id"]] = "non_linux_by_name"
            else:
                runner_types[j["id"]] = "hosted_ubuntu"
    if exclude_self_hosted and any(rt.startswith("self_hosted") for rt in runner_types.values()):
        return skip("failed job requires self-hosted or GPU runner")
    linux_failures = [(j, steps) for j, steps in non_trivial_failures if runner_types.get(j["id"]) == "hosted_ubuntu"]
    if require_linux and not linux_failures:
        return skip("no non-trivial failed job on hosted Ubuntu runner")
    target_failures = linux_failures if linux_failures else non_trivial_failures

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
                    content = cached(repo + sha + path, lambda: fetch(f"repos/{repo}/contents/{path}?ref={sha}"))
                except RuntimeError as exc:
                    if "HTTP 404" in str(exc) or "HTTP 410" in str(exc):
                        return None
                    raise
                raw = base64.b64decode(content["content"])
                oid = hashlib.sha1(b"blob " + str(len(raw)).encode() + b"\0" + raw).hexdigest()
                if oid != content["sha"]:
                    raise ValueError("historical workflow blob mismatch")
                try:
                    pair_definitions.append(descriptors(load_workflow(raw)))
                except yaml.YAMLError:
                    return None
            definitions.extend(pair_definitions)
        return definitions
    matches = []
    for j, steps in target_failures:
        if sum(peer["name"] == j["name"] for peer in fault_jobs) != 1:
            return skip("ambiguous historical failed job")
        match = pair_failed_job(j, steps, after, historical_definitions) if after else None
        if not match or any(peer["right_job"] == match["right_job"] for peer in matches):
            return skip("failed job or verification step has no unique successful counterpart")
        matches.append(match)
    max_ci_dur_limit = float((policy or {}).get("maximum_ci_job_duration_sec", 0) or 0)
    if max_ci_dur_limit > 0:
        fj_by_id = {j.get("id"): j for j in fault_jobs if isinstance(j, dict)}
        rj_by_id = {j.get("id"): j for j in (after or ()) if isinstance(j, dict)}
        pair_dur = max(
            [
                max(
                    core.job_duration_sec(fj_by_id.get(m["wrong_job"])),
                    core.job_duration_sec(rj_by_id.get(m["right_job"])),
                )
                for m in matches
            ]
            or [0.0]
        )
        if pair_dur > max_ci_dur_limit:
            return skip(f"historical CI job duration {int(pair_dur)}s exceeds {int(max_ci_dur_limit)}s")
    saw_transient_infra = False
    saw_unrunnable_env = False
    job_steps_by_id = {j["id"]: (j.get("name") or "", steps) for j, steps in target_failures}
    total_changes_val = (
        record.get("total_changes")
        if record and record.get("total_changes") is not None
        else (
            sum(int(f.get("changes", int(f.get("additions", 0)) + int(f.get("deletions", 0)))) for f in files)
            if files is not None
            else sum(changed.values())
        )
    )
    num_commits_val = (
        record.get("total_commits", 1)
        if record
        else int((compare or {}).get("total_commits", 1) or 1)
    )
    min_score_keep = float((MINING_CONFIG.get("scoring") or {}).get("min_score_to_keep", 0) or 0)
    for job in matches:
        try:
            raw = fetch(f"repos/{repo}/actions/jobs/{job['wrong_job']}/logs", raw=True)
        except RuntimeError as e:
            if "HTTP 410" in str(e) or "HTTP 404" in str(e):
                continue
            raise
        if len(raw) > LOG_LIMIT:
            continue
        log_text = clean("\n".join(ln[:3500] for ln in raw.decode(errors="replace").splitlines()))
        if is_transient_infra_log(log_text, patch):
            saw_transient_infra = True
            continue
        j_name, j_steps = job_steps_by_id.get(job["wrong_job"], ("", ()))
        if is_unrunnable_dind_or_gui_log(log_text, j_name, j_steps):
            saw_unrunnable_env = True
            continue
        # Do NOT hard-drop on `not has_causal_diff_overlap`: low-signal-locality multi-hop bugs
        # frequently fail in downstream modules whose filename doesn't literally appear in the diff.
        # Full causal verification is performed with verbatim citations by Codex.
        sig = signature(log_text, changed)
        if not sig or silenced_type_error(log_text, sig, patch):
            continue
        wf_services = cached_workflow_services(repo, a, w["path"]) or cached_workflow_services(repo, b, w["path"])
        signals = classify_difficulty_signals(
            changed,
            fault_jobs,
            before,
            meta,
            raw_paths=raw_changed_files,
            log_text=log_text,
            workflow_name=w.get("name") or w["path"],
            non_trivial_failures=non_trivial_failures,
            runner_types=runner_types,
            total_changes=total_changes_val,
            num_commits=num_commits_val,
            services=wf_services,
        )
        if min_score_keep > 0 and signals["complexity_score"] < min_score_keep:
            return skip(f"complexity score {signals['complexity_score']} below threshold {min_score_keep}")
        # Early scan-time unrunnable check (GPU/custom container, non-Linux-only, DinD, live URL, dep auto-upgrade).
        # Runs only on pairs that passed all diff/log/score gates and uses the shared workflow cache.
        try:
            wf_def = fetch_workflow_yaml_cached(repo, a, w["path"], fetch=fetch)
        except Exception:
            wf_def = None
        if wf_def:
            unrunnable = _scan_target_unrunnable_reason(wf_def, [m["name"] for m in matches if m.get("name")])
            if unrunnable:
                return skip(f"unrunnable target workflow at scan time: {unrunnable}")
        dest.mkdir(parents=True, exist_ok=True)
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
        (dest / "comparison-excerpts.diff").write_text(patch)
        hist = dict(workflow=w["path"], wrong_run=bad["html_url"], right_run=good["html_url"], jobs=matches,
                    wrong_attempt=bad["run_attempt"], right_attempt=good["run_attempt"],
                    fault_jobs=fault_archive, repair_jobs=repair_archive)
        for side, run in (("wrong", bad), ("right", good)):
            if run.get("path", w["path"]) == w["path"] and run.get("event") and run.get("head_branch"):
                hist[side + "_context"] = {"id": run.get("id"), "head_sha": run.get("head_sha"),
                                           "event": run.get("event"), "head_branch": run.get("head_branch"),
                                           "path": w["path"]}
                hist[side + "_context"].update(repository={"full_name": (run.get("repository") or {}).get("full_name") or repo},
                    pull_requests=[{"base": {"ref": pr["base"]["ref"]}} for pr in run.get("pull_requests", [])
                                   if pr.get("base", {}).get("ref")])
        repo_stars_val = 0
        for _rk in (repo, repo.lower()):
            _mp = CACHE / (hashlib.sha256(_rk.encode()).hexdigest() + ".json")
            if _mp.is_file():
                try:
                    _md = read(_mp)
                    if isinstance(_md, dict) and _md.get("stargazers_count") is not None:
                        repo_stars_val = int(_md.get("stargazers_count") or 0)
                        break
                except Exception:
                    pass
        task = dict(repository=repo, wrong=a, right=b, title=good.get("display_title") or (meta or {}).get("pr_title") or "",
                    stars=repo_stars_val,
                    changed=changed, raw_changed_files=raw_changed_files,
                    runner_types=sorted(set(runner_types.values())),
                    level="difficulty_review_required", signatures=sig, target_job=job, workflows=[hist],
                    developer_effective_line_ceiling=ceiling, original_log=str(log), patch=str(dest / "comparison-excerpts.diff"),
                    source_type="new_upstream_actions", **signals)
        save(dest / "candidate.json", task)
        (HARVEST_STORE / "queue-updated").touch()
        save(dest / "assessment.json", dict(eligible=True, reason="queued for live replay"))
        return True
    if saw_unrunnable_env:
        return skip("failed job requires DinD, Android SDK, or heavy browser GUI")
    return skip("transient runner or infrastructure failure" if saw_transient_infra else "historical failed job lacks a usable diagnostic")


def _graphql_batch_fix_prs(repo: str, cutoff_date: str) -> list[dict] | None:
    """Single GraphQL call fetching 30 recently merged PRs + rollup CI state (replaces ~15-60 REST calls)."""
    if "/" not in repo:
        return None
    owner, name = repo.split("/", 1)
    query = """
    query($owner:String!, $name:String!) {
      repository(owner:$owner, name:$name) {
        pullRequests(states:[MERGED], first:30, orderBy:{field:UPDATED_AT, direction:DESC}) {
          nodes {
            title
            mergedAt
            baseRefOid
            headRefOid
            commits(last:1) {
              nodes {
                commit {
                  statusCheckRollup { state }
                }
              }
            }
          }
        }
      }
    }"""
    try:
        data = cached(
            f"gql:fix_prs:{repo}:{cutoff_date}",
            lambda: api("graphql", {"query": query, "variables": {"owner": owner, "name": name}}),
        )
    except Exception:
        return None
    nodes = (((data or {}).get("data") or {}).get("repository") or {}).get("pullRequests", {}).get("nodes")
    if not isinstance(nodes, list):
        return None
    out = []
    for n in nodes:
        if not isinstance(n, dict):
            continue
        merged_at = n.get("mergedAt") or ""
        if not merged_at or merged_at[:10] < cutoff_date:
            continue
        title = n.get("title") or ""
        if not FIX_PR_TITLE_RE.search(title):
            continue
        c_nodes = ((n.get("commits") or {}).get("nodes") or [])
        rollup = (((c_nodes[-1].get("commit") or {}).get("statusCheckRollup") or {}).get("state") if c_nodes else None)
        if rollup and rollup != "SUCCESS":
            continue
        out.append({
            "title": title,
            "merged_at": merged_at,
            "base": {"sha": n.get("baseRefOid") or ""},
            "head": {"sha": n.get("headRefOid") or ""},
        })
    return out


def mine_fix_prs(repo, allowed_workflows, cutoff_date):
    """Path B: recently merged fix(ci)/fix(build)/fix(docker)/fix(workflow) PRs whose base.sha failed on Ubuntu and head.sha passed."""
    if not (MINING_CONFIG.get("mining") or {}).get("enable_fix_pr_path_b", True):
        return
    if not allowed_workflows:
        return
    w_by_id = {w["id"]: w for w in allowed_workflows}
    prs = None
    if os.environ.get("CWCI_GRAPHQL_FIX_PRS", "1") == "1":
        prs = _graphql_batch_fix_prs(repo, cutoff_date)
    if prs is None:
        try:
            ep = f"repos/{repo}/pulls?state=closed&sort=updated&direction=desc&per_page=30"
            prs = cached(ep, lambda: api(ep))
        except RuntimeError:
            return
    if not isinstance(prs, list):
        return
    inspected = 0
    for pr in prs:
        if inspected >= 6:
            break
        merged_at = pr.get("merged_at") or ""
        if not merged_at or merged_at[:10] < cutoff_date:
            continue
        title = pr.get("title") or ""
        if not FIX_PR_TITLE_RE.search(title):
            continue
        base_sha = (pr.get("base") or {}).get("sha")
        head_sha = (pr.get("head") or {}).get("sha")
        if not base_sha or not head_sha or base_sha == head_sha:
            continue
        inspected += 1
        try:
            base_runs = cached(
                f"repos/{repo}/actions/runs?head_sha={base_sha}&status=completed&per_page=30",
                lambda bs=base_sha: api(f"repos/{repo}/actions/runs?head_sha={bs}&status=completed&per_page=30"),
            ).get("workflow_runs") or []
            head_runs = cached(
                f"repos/{repo}/actions/runs?head_sha={head_sha}&status=completed&per_page=30",
                lambda hs=head_sha: api(f"repos/{repo}/actions/runs?head_sha={hs}&status=completed&per_page=30"),
            ).get("workflow_runs") or []
        except RuntimeError:
            continue
        failed_by_wf = {r["workflow_id"]: r for r in base_runs if r.get("conclusion") == "failure" and r.get("workflow_id") in w_by_id}
        passed_by_wf = {
            r["workflow_id"]: r for r in head_runs
            if r.get("conclusion") == "success" and int(r.get("run_attempt") or 1) == 1 and r.get("workflow_id") in failed_by_wf
        }
        for wid, good_run in passed_by_wf.items():
            inspect_pair(
                repo,
                w_by_id[wid],
                failed_by_wf[wid],
                good_run,
                meta=dict(fail_streak=1, mining_path="path_b_fix_pr", pr_title=title),
            )


def window(repo, week, *, include_push=None):
    out = workflows(repo)
    if not out:
        return 0
    default_branch = cached(repo, lambda: api("repos/" + repo)).get("default_branch", "")
    rolling_days = int((MINING_CONFIG.get("window") or {}).get("rolling_days", 90))
    now = datetime.now(timezone.utc).date()
    end = now - timedelta(days=7 * week)
    start = max(now - timedelta(days=max(1, rolling_days - 1)), end - timedelta(days=6))
    mining_cfg = MINING_CONFIG.get("mining") or {}
    prefer_first = bool(mining_cfg.get("prefer_first_fail_on_streak", True))
    events = list(mining_cfg.get("events") or ["pull_request"])
    want_push = mining_cfg.get("include_non_default_branch_push", True) if include_push is None else bool(include_push)
    if want_push and "push" not in events:
        events.append("push")
    by_branch = defaultdict(lambda: defaultdict(dict))
    w_by_id = {w["id"]: w for w in out}
    for w in out:
        groups = defaultdict(dict)
        for ev in events:
            max_pages = 1 if ev == "push" else 4
            for page in range(1, max_pages + 1):
                ep = f"repos/{repo}/actions/workflows/{w['id']}/runs?event={ev}&status=completed&created={start}..{end}&per_page=100&page={page}"
                batch = cached(ep, lambda e=ep: api(e))["workflow_runs"]
                for r in batch:
                    origin = (r.get("head_repository") or {}).get("full_name") or repo
                    branch = r.get("head_branch") or ""
                    if r.get("event") != ev or not branch:
                        continue
                    is_def = branch.lower() in DEFAULT_BRANCHES or (default_branch and branch == default_branch) or branch.startswith(("release/", "hotfix/"))
                    if ev == "push" and is_def:
                        continue
                    if ev == "pull_request" and is_def and not r.get("pull_requests"):
                        continue
                    prs = tuple(sorted(p["number"] for p in r.get("pull_requests", [])))
                    k = (r["event"], origin, branch, prs)
                    groups[k].setdefault(r["head_sha"], r)
                if len(batch) < 100:
                    break
        for k, group in groups.items():
            runs = sorted(group.values(), key=lambda x: (x["created_at"], x["id"]))
            streak = []
            for r in runs:
                by_branch[(k[1], k[2], k[3])][r["head_sha"]][w["id"]] = r
                if r["conclusion"] == "failure":
                    streak.append(r)
                elif r["conclusion"] == "success" and streak:
                    if int(r.get("run_attempt") or 1) != 1:
                        streak = []
                        continue
                    last_f = streak[-1]
                    if prefer_first and len(streak) >= 2 and streak[0]["head_sha"] != last_f["head_sha"]:
                        ok_span = inspect_pair(repo, w, streak[0], r, meta=dict(fail_streak=len(streak), mining_path="path_b_streak_span"))
                        if not ok_span:
                            inspect_pair(repo, w, last_f, r, meta=dict(fail_streak=len(streak), mining_path="path_a_pr_step"))
                    else:
                        inspect_pair(repo, w, last_f, r, meta=dict(fail_streak=len(streak), mining_path="path_a_pr_step"))
                        if len(streak) >= 2 and streak[0]["head_sha"] != last_f["head_sha"]:
                            inspect_pair(repo, w, streak[0], r, meta=dict(fail_streak=len(streak), mining_path="path_b_streak_span"))
                    streak = []
                else:
                    streak = []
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
    if week == 0:
        cutoff_date = (now - timedelta(days=max(1, rolling_days - 1))).isoformat()
        mine_fix_prs(repo, out, cutoff_date)
    return len(out)


def _vet_single_workflow(repo, ref, w_id, w_path, w_name):
    """Lazily fetch and offline-vet a single workflow YAML only after it yields a fail->pass pair."""
    if not w_path or not w_path.startswith(".github/workflows/"):
        return None
    if STOP_WORDS.search(w_path) or STOP_WORDS.search(w_name or ""):
        return None
    try:
        c = cached(repo + ref + w_path, lambda: api(f"repos/{repo}/contents/{w_path}?ref={ref}"))
        if not isinstance(c, dict) or not c.get("content") or not c.get("sha"):
            return None
        invalid = HARVEST_STORE / "unparseable-workflows" / (c["sha"] + ".json")
        if invalid.is_file():
            return None
        try:
            cost = vet_workflow_offline(base64.b64decode(c["content"]).decode())
        except yaml.YAMLError as exc:
            save(invalid, dict(repository=repo, path=w_path, sha=c["sha"], reason=str(exc)))
            return None
        return dict(id=w_id, path=w_path, name=w_name or w_path, cost=cost)
    except Ineligible:
        return None
    except RuntimeError as e:
        if "HTTP 404" in str(e):
            return None
        raise


def fast_repo_scan(repo, *, chunk=None, chunk_days=15, include_fix_prs=False, include_push=None, pages_per_event=None):
    """Runs-first repo-level fast scan using `/repos/{repo}/actions/runs`.

    Queries `/actions/runs` FIRST before fetching any `.github/workflows/*.yml` blobs so repos
    with zero fail->pass PR pairs in a 15-day slice cost only 2-3 API calls instead of 15-25.
    Workflow YAML files are fetched lazily ONLY for workflows that actually produced candidate pairs.
    """
    if repo.casefold() in EXCLUDE_REPOS:
        return 0
    sel_cfg = MINING_CONFIG.get("repo_selection") or {}
    min_size_kb = int(sel_cfg.get("min_size_kb", 1500))
    md = cached(repo, lambda: api("repos/" + repo))
    min_stars = effective_min_stars((md.get("full_name") if isinstance(md, dict) else None) or repo)
    if (
        not isinstance(md, dict)
        or md.get("archived")
        or md.get("fork")
        or int(md.get("stargazers_count", 0) or 0) < min_stars
        or int(md.get("size", 2000) or 0) < min_size_kb
    ):
        return 0
    repo = md["full_name"]
    if repo.casefold() in EXCLUDE_REPOS:
        return 0
    default_branch = md.get("default_branch", "") or "main"
    rolling_days = int((MINING_CONFIG.get("window") or {}).get("rolling_days", 90))
    now = datetime.now(timezone.utc).date()
    oldest = now - timedelta(days=max(1, rolling_days - 1))
    if chunk is None:
        start = oldest
        end = now
    else:
        end = now - timedelta(days=chunk * chunk_days)
        start = max(oldest, end - timedelta(days=chunk_days - 1))
        if end < oldest:
            return 1
    mining_cfg = MINING_CONFIG.get("mining") or {}
    prefer_first = bool(mining_cfg.get("prefer_first_fail_on_streak", True))
    repo_stars_cnt = int(md.get("stargazers_count", 0) or 0)
    base_max_inspect = int(mining_cfg.get("max_pairs_to_inspect_per_repo", 16) or 16)
    max_inspect = max(base_max_inspect, 48) if repo_stars_cnt >= 300 else (max(base_max_inspect, 32) if repo_stars_cnt >= 100 else base_max_inspect)
    events = list(mining_cfg.get("events") or ["pull_request"])
    want_push = mining_cfg.get("include_non_default_branch_push", True) if include_push is None else bool(include_push)
    if want_push and "push" not in events:
        events.append("push")

    default_pr_pages = 15 if repo_stars_cnt >= 300 else (10 if repo_stars_cnt >= 100 else max(5, int(mining_cfg.get("pages_per_event", 3) or 3)))
    max_pr_pages = max(
        1,
        int(pages_per_event if pages_per_event is not None else default_pr_pages),
    )
    groups = defaultdict(dict)
    by_branch = defaultdict(lambda: defaultdict(dict))
    wf_meta: dict[int, tuple[str, str]] = {}
    saw_any_run = False
    for ev in events:
        max_pages = 1 if ev == "push" else max_pr_pages
        for page in range(1, max_pages + 1):
            ep = f"repos/{repo}/actions/runs?event={ev}&status=completed&created={start}..{end}&per_page=100&page={page}"
            batch = cached(ep, lambda e=ep: api(e)).get("workflow_runs") or []
            if batch:
                saw_any_run = True
            for r in batch:
                wid = r.get("workflow_id")
                wpath = r.get("path") or ""
                wname = r.get("name") or ""
                if not wid or not wpath.startswith(".github/workflows/"):
                    continue
                if STOP_WORDS.search(wpath) or STOP_WORDS.search(wname):
                    continue
                wf_meta.setdefault(wid, (wpath, wname))
                origin = (r.get("head_repository") or {}).get("full_name") or repo
                branch = r.get("head_branch") or ""
                if r.get("event") != ev or not branch:
                    continue
                is_def = branch.lower() in DEFAULT_BRANCHES or (default_branch and branch == default_branch) or branch.startswith(("release/", "hotfix/"))
                if ev == "push" and is_def:
                    continue
                if ev == "pull_request" and is_def and not r.get("pull_requests"):
                    continue
                prs = tuple(sorted(p["number"] for p in r.get("pull_requests", [])))
                k = (wid, r["event"], origin, branch, prs)
                groups[k].setdefault(r["head_sha"], r)
            if len(batch) < 100:
                break

    raw_pairs = []
    for (wid, ev, origin, branch, prs), group in groups.items():
        runs = sorted(group.values(), key=lambda x: (x["created_at"], x["id"]))
        streak = []
        for r in runs:
            by_branch[(origin, branch, prs)][r["head_sha"]][wid] = r
            if r["conclusion"] == "failure":
                streak.append(r)
            elif r["conclusion"] == "success" and streak:
                if int(r.get("run_attempt") or 1) != 1:
                    streak = []
                    continue
                raw_pairs.append((len(streak), r.get("created_at") or "", wid, streak[0], streak[-1], r))
                streak = []
            else:
                streak = []

    seesaw_pairs = []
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
                    seesaw_pairs.append((wid, m1[wid], m3[wid]))
                for wid in f2:
                    seesaw_pairs.append((wid, m2[wid], m3[wid]))

    # Lazily fetch & vet ONLY the workflow YAML files that actually produced candidate pairs!
    vetted: dict[int, dict | None] = {}
    def get_vetted(wid):
        if wid not in vetted:
            wpath, wname = wf_meta[wid]
            vetted[wid] = _vet_single_workflow(repo, default_branch, wid, wpath, wname)
        return vetted[wid]

    raw_pairs.sort(key=lambda item: (item[0], item[1]), reverse=True)
    for streak_len, _ts, wid, first_f, last_f, good_r in raw_pairs[:max_inspect]:
        w = get_vetted(wid)
        if not w:
            continue
        if prefer_first and streak_len >= 2 and first_f["head_sha"] != last_f["head_sha"]:
            ok_span = inspect_pair(repo, w, first_f, good_r, meta=dict(fail_streak=streak_len, mining_path="path_b_streak_span"))
            if not ok_span:
                inspect_pair(repo, w, last_f, good_r, meta=dict(fail_streak=streak_len, mining_path="path_a_pr_step"))
        else:
            inspect_pair(repo, w, last_f, good_r, meta=dict(fail_streak=streak_len, mining_path="path_a_pr_step"))

    for wid, bad_r, good_r in seesaw_pairs:
        w = get_vetted(wid)
        if w:
            inspect_pair(repo, w, bad_r, good_r, meta=dict(seesaw=True, mining_path="path_c_seesaw"))

    if include_fix_prs:
        out = workflows(repo)
        if out:
            since_iso = oldest.isoformat() if chunk in (None, 0) else start.isoformat()
            mine_fix_prs(repo, out, since_iso)
            return len(out)
    # Return 0 only if the repo has zero Actions runs at all in chunk 0 (avoids scanning empty repos across 6 slices).
    if not saw_any_run and chunk in (None, 0):
        return 0
    return max(1, sum(1 for v in vetted.values() if v))


def work(item):
    repo, week = item
    dest = HARVEST_STORE / "windows" / (repo.replace("/", "__") + f"-{week}.json")
    try:
        eligibility = HARVEST_STORE / "coverage" / (repo.replace("/", "__") + ".json")
        prior = read(eligibility, {})
        if prior.get("policy") == COVERAGE_POLICY and prior.get("workflows") == 0:
            save(dest, dict(done=True, policy=COVERAGE_POLICY, replayable_workflows=0))
            return
        if week == "fast90":
            n = fast_repo_scan(repo)
            save(eligibility, dict(policy=COVERAGE_POLICY, workflows=n))
            save(dest, dict(done=True, policy=COVERAGE_POLICY, replayable_workflows=n))
            return
        if isinstance(week, str) and week.startswith("fast15-"):
            chunk_idx = int(week.split("-", 1)[1])
            n = fast_repo_scan(repo, chunk=chunk_idx, chunk_days=15, include_push=None)
            save(eligibility, dict(policy=COVERAGE_POLICY, workflows=n))
            save(dest, dict(done=True, policy=COVERAGE_POLICY, replayable_workflows=n))
            return
        if week == -1:
            data = read(HARVEST_STORE / "cached-pairs" / (repo.replace("/", "__") + ".json"))
            progress = read(dest, {})
            start = progress.get("cursor", 0) if progress.get("range_policy") in CURSOR_POLICIES else 0
            rows = data["leads"][start:start + 12]
            wanted = {(v["workflow"]["id"], v["workflow"]["path"]) for v in rows}
            permitted = {w["id"]: w["path"] for w in workflows(repo, wanted)}
            cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()[:10]
            for i, row in enumerate(rows, start):
                w = row["workflow"]
                if permitted.get(w["id"]) == w["path"] and row["wrong"]["created_at"][:10] >= cutoff:
                    try:
                        inspect_pair(repo, w, row["wrong"], row["right"], meta=row)
                    except RuntimeError as e:
                        if "HTTP 404" not in str(e) and "HTTP 410" not in str(e):
                            raise
                save(dest, dict(done=i + 1 == len(data["leads"]), policy=COVERAGE_POLICY, range_policy=SCREEN_POLICY, cursor=i + 1))
            return
        n = window(repo, week)
        save(eligibility, dict(policy=COVERAGE_POLICY, workflows=n))
        save(dest, dict(done=True, policy=COVERAGE_POLICY, replayable_workflows=n))
    except Exception as exc:
        txt = str(exc)
        progress = read(dest, {})
        save(dest, dict(progress, done=week != -1 and "HTTP 404" in txt, error=txt[:350], retry=time.time() + 600))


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
                last_f = streak[-1]
                prefer_first = bool((MINING_CONFIG.get("mining") or {}).get("prefer_first_fail_on_streak", True))
                # Prefer first failure on streak (`prefer_first_fail_on_streak`) before falling back to last hop.
                if prefer_first and len(streak) >= 2 and streak[0]["head_sha"] != last_f["head_sha"]:
                    leads.append(dict(workflow=dict(id=wid,path=wpath),wrong=streak[0],right=r,
                                      fail_streak=len(streak),mining_path="path_b_streak_span"))
                    leads.append(dict(workflow=dict(id=wid,path=wpath),wrong=last_f,right=r,
                                      fail_streak=len(streak),mining_path="path_a_pr_step"))
                else:
                    leads.append(dict(workflow=dict(id=wid,path=wpath),wrong=last_f,right=r,
                                      fail_streak=len(streak),mining_path="path_a_pr_step"))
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
                acc_indexes = [OUT / (task["repository"].replace("/", "__") + ".json") for task in accepted if isinstance(task, dict) and task.get("repository")]
                all_indexes = list(dict.fromkeys([*acc_indexes, *(OUT.glob("*.json") if OUT.is_dir() else ())]))
                stamps = {p: p.stat().st_mtime_ns for p in all_indexes if p.exists()}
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
import threading
import time
from urllib.parse import urlencode


STORE = ROOT / "harvest" / "readonly-scan"
ACCOUNT = OWNER
RESERVE = max(300, int(os.environ.get("HARDCI_API_RESERVE", "300")))
WORKERS = max(1, min(256, int(os.environ.get("HARDCI_SCAN_WORKERS", "6"))))
REFRESH = 15 * 60
BALANCE_CHECK = 120


class AccessDenied(Exception):
    pass


_UNSET = object()
_TOKEN_RE = re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]+|github_pat_[A-Za-z0-9_]+)")
_AMBIENT_TOKEN_LOADED = False
_AMBIENT_TOKEN_VALUE: str | None = None
_TOKEN_POOL_CACHE: tuple[tuple, list[tuple[str, str | None]]] | None = None


def _ambient_gh_token() -> str | None:
    """Read the ambient `gh auth token` once in memory for deduplication (never logged or persisted)."""
    global _AMBIENT_TOKEN_LOADED, _AMBIENT_TOKEN_VALUE
    if not _AMBIENT_TOKEN_LOADED:
        _AMBIENT_TOKEN_LOADED = True
        try:
            res = subprocess.run(["gh", "auth", "token"], capture_output=True, text=True, timeout=10)
            if res.returncode == 0 and res.stdout.strip():
                _AMBIENT_TOKEN_VALUE = res.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            _AMBIENT_TOKEN_VALUE = None
    return _AMBIENT_TOKEN_VALUE


def _extract_token(line: str) -> str | None:
    text = line.strip()
    if not text or text.startswith("#"):
        return None
    m = _TOKEN_RE.search(text)
    if m:
        return m.group(0)
    # Fallback for custom/test tokens: allow `name=token`, `name: token`, or bare token (no whitespace)
    for sep in ("=", ":"):
        if sep in text:
            text = text.split(sep, 1)[1].strip()
            break
    text = text.strip("\"' ")
    if not text or any(ch.isspace() for ch in text):
        return None
    return text


def _tokens_only_mode() -> bool:
    """When HARDCI_GH_TOKENS_ONLY=1, use ONLY configured extra tokens and never touch the ambient `gh` login."""
    return os.environ.get("HARDCI_GH_TOKENS_ONLY", "0").strip().lower() in ("1", "true", "yes")


def _load_token_pool() -> list[tuple[str, str | None]]:
    """Return [(token_id, token_or_None), ...] from ambient gh auth (unless tokens-only) + configured extra tokens.

    Supports hot-reloading whenever HARDCI_GH_TOKENS_FILE changes on disk.
    Never logs or persists raw token strings; IDs are 'default' or 'tok_<sha256[:10]>'.
    """
    global _TOKEN_POOL_CACHE
    tokens_file = os.environ.get("HARDCI_GH_TOKENS_FILE", "").strip()
    tokens_env = os.environ.get("HARDCI_GH_TOKENS", "").strip()
    tokens_only = _tokens_only_mode()
    file_stamp = None
    if tokens_file:
        p = Path(tokens_file).expanduser()
        try:
            st = p.stat()
            file_stamp = (str(p), st.st_mtime_ns, st.st_size)
        except OSError:
            file_stamp = (str(p), None, None)
    cache_key = (file_stamp, tokens_env, tokens_only)
    if _TOKEN_POOL_CACHE is not None and _TOKEN_POOL_CACHE[0] == cache_key:
        return _TOKEN_POOL_CACHE[1]

    pool: list[tuple[str, str | None]] = [] if tokens_only else [("default", None)]
    seen: set[str] = set()
    raw_extras: list[str] = []
    if tokens_env:
        for part in re.split(r"[\s,]+", tokens_env):
            tok = _extract_token(part)
            if tok:
                raw_extras.append(tok)
    if tokens_file:
        p = Path(tokens_file).expanduser()
        if p.is_file():
            try:
                for line in p.read_text(errors="replace").splitlines():
                    tok = _extract_token(line)
                    if tok:
                        raw_extras.append(tok)
            except OSError:
                pass
    if raw_extras:
        if not tokens_only:
            ambient = _ambient_gh_token()
            if ambient:
                seen.add(ambient)
        for tok in raw_extras:
            if tok in seen:
                continue
            seen.add(tok)
            tid = "tok_" + hashlib.sha256(tok.encode()).hexdigest()[:10]
            pool.append((tid, tok))
    if tokens_only and not pool:
        raise AccessDenied("HARDCI_GH_TOKENS_ONLY=1 已启用，但未从 HARDCI_GH_TOKENS_FILE / HARDCI_GH_TOKENS 读取到有效 token。")
    _TOKEN_POOL_CACHE = (cache_key, pool)
    return pool


def request(endpoint, *, diff=False, token=_UNSET):
    tok = core.get_active_gh_token() if token is _UNSET else token
    if tok is None and _tokens_only_mode():
        raise AccessDenied("HARDCI_GH_TOKENS_ONLY=1 已启用，禁止回退到默认 gh 账号。")
    if os.environ.get("CWCI_FAST_GH_HTTP") == "1" and tok:
        resp = core.fast_gh_http_request(
            endpoint,
            token=tok,
            accept="application/vnd.github.diff" if diff else None,
            timeout=60,
        )
        rem_hdr = resp.headers.get("x-ratelimit-remaining")
        remaining = int(rem_hdr) if rem_hdr is not None and str(rem_hdr).isdigit() else None
        if resp.status_code >= 400:
            status = f"HTTP {resp.status_code}"
            if remaining is not None and remaining <= RESERVE:
                raise AccessDenied(f"核心 API 余额 {remaining} 次，已到 {RESERVE} 次预留线。")
            msg_low = resp.text.lower()
            if resp.status_code == 429 or (resp.status_code == 403 and any(t in msg_low for t in ("rate limit", "abuse detection"))):
                ra = resp.headers.get("retry-after", "")
                record_backoff(int(ra) if ra.isdigit() else 300)
                raise RuntimeError("GitHub requested temporary rate-limit backoff")
            if resp.status_code in (401, 403, 429):
                if "suspended" in msg_low:
                    raise AccessDenied(f"GitHub account suspended ({status})")
                raise AccessDenied(f"GitHub 返回 {status}，请查看账号状态或限流提示。")
            raise RuntimeError(status)
        return (resp.content if diff else resp.json()), remaining
    args = ["gh", "api", "--include", endpoint]
    if diff:
        args += ["-H", "Accept: application/vnd.github.diff"]
    env = dict(os.environ, GH_TOKEN=tok) if tok else None
    proc = subprocess.run(args, capture_output=True, timeout=90, env=env)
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
    acct = "token-pool" if _tokens_only_mode() else ACCOUNT
    record = dict(account=acct, timestamp=time.time(), remaining=remaining,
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


def _is_full_reset(remaining: int, limit: int = 5000) -> bool:
    """Return True strictly when an account's hourly core quota has fully reset back to 5000 (limit)."""
    cap = max(RESERVE + 100, int(limit or 5000))
    return remaining >= cap


_MEM_BUDGET_LOCK = threading.Lock()
_MEM_BUDGET_STATE: dict[str, Any] = {"store": None, "tokens": None, "dirty": 0, "flushed": 0.0, "backoff_checked": 0.0}


def reserve_request(endpoint):
    """Coordinate core quota reservations across the scanner and verifier, with multi-token rotation.

    Safety invariant per account:
    - Never spend below RESERVE (200) on any account.
    - Once an account reaches <= RESERVE, lock it in cooldown until its hourly window resets
      back to full (~5000) before dispatching any further requests on that account.
    """
    if os.environ.get("CWCI_FAST_GH_HTTP") == "1":
        now_fast = time.time()
        store_key = str(STORE)
        fast_dispatched = False
        fast_wait_sec = 0.0
        with _MEM_BUDGET_LOCK:
            st = _MEM_BUDGET_STATE
            if (
                st["store"] == store_key
                and st["tokens"]
                and st["dirty"] < 25
                and (now_fast - st["flushed"]) < 2.0
            ):
                if now_fast - st["backoff_checked"] >= 1.0:
                    st["backoff_checked"] = now_fast
                    if read(ROOT / "api-backoff.json", {}).get("until", 0) > now_fast:
                        raise RuntimeError("GitHub requested temporary rate-limit backoff")
                    if (STORE / "pause.json").exists():
                        raise AccessDenied("额度或账户暂停标记已生效")
                pool = _load_token_pool()
                tmap = st["tokens"]
                ready = []
                needs_slow = False
                for tid, tok in pool:
                    tb = tmap.get(tid)
                    if not tb or tb.get("retry_after", 0) > now_fast or int(tb.get("cooldown_until") or 0) > now_fast:
                        continue
                    rem = int(tb.get("remaining", 0))
                    if rem <= RESERVE + 64 or now_fast >= tb.get("reset", 0) or (now_fast - tb.get("sampled", 0)) >= 120:
                        needs_slow = True
                        break
                    ready.append((float(tb.get("last_used") or 0.0), int(tb.get("reset") or 0), -rem, tid, tok))
                if not needs_slow and ready:
                    ready.sort()
                    _, _, _, best_tid, best_tok = ready[0]
                    min_iv = float(os.environ.get("CWCI_GH_PER_TOKEN_MIN_INTERVAL_SEC", "0") or 0.0)
                    if min_iv > 0.0:
                        jittered_iv = min_iv * random.uniform(0.85, 1.35)
                        elapsed = now_fast - float(tmap[best_tid].get("last_used") or 0.0)
                        if elapsed < jittered_iv:
                            fast_wait_sec = jittered_iv - elapsed
                    prev_max_lu = max((float(tmap.get(tid, {}).get("last_used") or 0.0) for tid, _ in pool), default=0.0)
                    tmap[best_tid]["last_used"] = max(float(now_fast + fast_wait_sec), prev_max_lu + 1e-3)
                    if endpoint not in ("rate_limit", "graphql") and not endpoint.startswith("search/"):
                        tmap[best_tid]["remaining"] -= 1
                    st["dirty"] += 1
                    core.set_active_gh_token(best_tok)
                    fast_dispatched = True
        if fast_dispatched:
            if fast_wait_sec > 0.0:
                time.sleep(min(fast_wait_sec, 5.0))
            return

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
        pool = _load_token_pool()
        token_budgets = dict(budget.get("tokens") or {})
        if os.environ.get("CWCI_FAST_GH_HTTP") == "1":
            with _MEM_BUDGET_LOCK:
                if _MEM_BUDGET_STATE["store"] == str(STORE) and _MEM_BUDGET_STATE["tokens"]:
                    for mtid, mtb in _MEM_BUDGET_STATE["tokens"].items():
                        if mtid in token_budgets and mtb.get("reset") == token_budgets[mtid].get("reset"):
                            token_budgets[mtid]["remaining"] = min(int(token_budgets[mtid].get("remaining", 0)), int(mtb.get("remaining", 0)))
                            token_budgets[mtid]["last_used"] = max(float(token_budgets[mtid].get("last_used") or 0.0), float(mtb.get("last_used") or 0.0))
        if not token_budgets and "remaining" in budget and not _tokens_only_mode():
            token_budgets["default"] = {
                "remaining": budget.get("remaining", 0),
                "reset": budget.get("reset", 0),
                "sampled": budget.get("sampled", 0),
                "limit": budget.get("limit", 5000),
            }

        candidates: list[tuple[int, int, str, str | None]] = []
        best_rem = 0
        best_any_tid = pool[0][0]
        prev_active = budget.get("active_token")
        refreshed_idle = False
        for tid, tok in pool:
            tb = dict(token_budgets.get(tid) or {})
            if tb.get("retry_after", 0) > now:
                token_budgets[tid] = tb
                continue
            cooldown_until = int(tb.get("cooldown_until") or 0)
            if cooldown_until > now:
                # Account hit RESERVE (200): strictly locked until hourly reset to 5000.
                token_budgets[tid] = tb
                continue
            near_floor = tb.get("remaining", 0) <= RESERVE + 64
            stale_limit = 60 if tid == prev_active else 600
            is_stale = (now - tb.get("sampled", 0)) >= stale_limit
            needs_refresh = (
                not tb
                or cooldown_until > 0
                or near_floor
                or now >= tb.get("reset", 0)
                or (is_stale and (tid == prev_active or not refreshed_idle))
            )
            if needs_refresh:
                if tb and tid != prev_active and not near_floor and cooldown_until <= 0 and now < tb.get("reset", 0):
                    refreshed_idle = True
                try:
                    fresh = request("rate_limit", token=tok)[0]["resources"]["core"]
                except AccessDenied as exc:
                    if len(pool) == 1:
                        pause(str(exc), None, os.environ.get("HARDCI_NOTIFY_SESSION"))
                        raise
                    tb["remaining"] = 0
                    if "suspended" in str(exc).lower():
                        tb["suspended"] = True
                        tb["retry_after"] = now + 86400
                    else:
                        tb["retry_after"] = now + 300
                    tb["error"] = str(exc)[:120]
                    token_budgets[tid] = tb
                    continue
                except Exception as exc:
                    if len(pool) == 1:
                        raise
                    tb["retry_after"] = now + 60
                    tb["error"] = str(exc)[:120]
                    token_budgets[tid] = tb
                    continue
                remaining = int(fresh["remaining"])
                limit = int(fresh.get("limit") or tb.get("limit") or 5000)
                reset_ts = int(fresh["reset"])
                if tb.get("reset") == reset_ts and "remaining" in tb and not cooldown_until:
                    remaining = min(remaining, int(tb["remaining"]))
                if cooldown_until > 0 and not _is_full_reset(remaining, limit):
                    # Still waiting for full reset to 5000; keep locked.
                    tb = dict(
                        remaining=remaining,
                        limit=limit,
                        reset=reset_ts,
                        sampled=now,
                        cooldown_until=max(reset_ts, int(now) + 15),
                    )
                    token_budgets[tid] = tb
                    continue
                tb = dict(remaining=remaining, limit=limit, reset=reset_ts, sampled=now, last_used=float(tb.get("last_used") or 0.0))

            if tb.get("remaining", 0) <= RESERVE:
                tb["cooldown_until"] = int(tb.get("reset") or (now + 60))
                token_budgets[tid] = tb
                if tb.get("remaining", 0) >= best_rem:
                    best_rem = tb.get("remaining", 0)
                    best_any_tid = tid
                continue

            token_budgets[tid] = tb
            if tb["remaining"] >= best_rem:
                best_rem = tb["remaining"]
                best_any_tid = tid
            # Round-robin across all ready tokens (least-recently-used first, tie-break by earliest reset & highest remaining)
            # so 32 concurrent workers & search queries spread evenly across all tokens without hitting single-token secondary limits.
            candidates.append((float(tb.get("last_used") or 0.0), int(tb.get("reset") or 0), -int(tb["remaining"]), tid, tok))

        active_ids = {tid for tid, _ in pool}
        active_entries = [token_budgets[tid] for tid in active_ids if tid in token_budgets and "reset" in token_budgets[tid]]
        earliest_reset = min((int(e["reset"]) for e in active_entries if e.get("reset", 0) > 0), default=int(now + 60))
        spendable_total = sum(
            max(0, int(e.get("remaining", 0)) - RESERVE)
            for e in active_entries
            if not e.get("cooldown_until")
        )

        if not candidates:
            has_transient_retry = any(
                int(token_budgets.get(tid, {}).get("retry_after") or 0) > now
                and not token_budgets.get(tid, {}).get("cooldown_until")
                for tid in active_ids
            )
            budget = dict(
                remaining=max(0, best_rem),
                reset=earliest_reset,
                sampled=now,
                active_token=best_any_tid,
                token_count=len(pool),
                tokens={tid: token_budgets[tid] for tid in active_ids if tid in token_budgets},
            )
            save(path, budget)
            if has_transient_retry:
                raise RuntimeError("GitHub rate_limit refresh transiently unavailable; retrying")
            pause(f"远程采集已到 {RESERVE} 次核心 API 预留线（全部 {len(pool)} 个账号均已锁定等待重置至 5000），本地工作继续。",
                  budget["remaining"], os.environ.get("HARDCI_NOTIFY_SESSION"))
            raise AccessDenied("核心 API 额度到达预留线")

        candidates.sort()
        _, _, _, best_tid, best_tok = candidates[0]
        prev_max_lu = max((float(token_budgets.get(tid, {}).get("last_used") or 0.0) for tid, _ in pool), default=0.0)
        token_budgets[best_tid]["last_used"] = max(float(now), prev_max_lu + 1e-3)
        if endpoint not in ("rate_limit", "graphql") and not endpoint.startswith("search/"):
            token_budgets[best_tid]["remaining"] -= 1
            spendable_total = max(0, spendable_total - 1)
            if token_budgets[best_tid]["remaining"] <= RESERVE:
                token_budgets[best_tid]["cooldown_until"] = int(token_budgets[best_tid].get("reset") or (now + 60))
        budget = dict(
            remaining=RESERVE + spendable_total if len(pool) > 1 else token_budgets[best_tid]["remaining"],
            reset=earliest_reset,
            sampled=now,
            active_token=best_tid,
            token_count=len(pool),
            tokens={tid: token_budgets[tid] for tid in active_ids if tid in token_budgets},
        )
        save(path, budget)
        if os.environ.get("CWCI_FAST_GH_HTTP") == "1":
            with _MEM_BUDGET_LOCK:
                _MEM_BUDGET_STATE["store"] = str(STORE)
                _MEM_BUDGET_STATE["tokens"] = {k: dict(v) for k, v in budget["tokens"].items()}
                _MEM_BUDGET_STATE["dirty"] = 0
                _MEM_BUDGET_STATE["flushed"] = now
        core.set_active_gh_token(best_tok)


def head_poll_interval(previous, rows, found):
    # A new run or an updated attempt restores the fast cadence even if no pair formed.
    revision = [[r["id"], r.get("run_attempt"), r["updated_at"], r.get("conclusion")] for r in rows]
    unchanged = not found and previous.get("revision") == revision
    interval = min(4 * REFRESH, previous.get("interval", REFRESH) * 2) if unchanged else REFRESH
    return {"revision": revision, "interval": interval}


def _load_flagship_repos():
    """Load flagship heavy repos declaratively from configs/mining.*.json (zero repo names hardcoded in Python).

    When the active mining config defines `repo_selection.flagship_repos` (e.g. our validated clean-env
    0/0/0 & 0/0/1 winners + direct sibling engines), put `cfg_flagships` exclusively into Priority 1 so
    all 6 x 15-day slices of proven 0/0/0-gene repos are excavated BEFORE the 500+ generic systems seeds.
    """
    cfg_flagships = list((MINING_CONFIG.get("repo_selection") or {}).get("flagship_repos") or [])
    if cfg_flagships:
        return [r for r in dict.fromkeys(cfg_flagships) if r.casefold() not in EXCLUDE_REPOS]
    sys_cfg_path = Path(__file__).resolve().parents[1] / "configs" / "mining.systems_60d.json"
    sys_seeds = []
    if sys_cfg_path.is_file():
        try:
            sys_seeds = list((json.loads(sys_cfg_path.read_text()).get("repo_selection") or {}).get("seed_repos") or [])
        except Exception:
            sys_seeds = []
    return [r for r in dict.fromkeys(sys_seeds) if r.casefold() not in EXCLUDE_REPOS]


FLAGSHIP_REPOS = _load_flagship_repos()


CLEAN_000_CORE_LANGUAGES = {"rust", "go"}
HIGH_CONVERT_LANGUAGES = {"go", "python", "rust", "typescript", "javascript", "java", "php"}
LOW_CONVERT_LANGUAGES = {"swift", "objective-c", "dart", "c#", "kotlin", "html", "css", "scss", "shell", "powershell", "jupyter notebook", "hcl", "tex"}


_SKIP_DISCOVERED_LANGUAGES = frozenset({
    "objective-c", "objective-c++", "swift",
    "markdown", "tex", "powershell", "batchfile", "vim script",
})

_GUI_OR_HEAVY_TRAP_META_RE = re.compile(
    r"\b(?:electron|electron-app|tauri|desktop-app|desktop-client|flutter|react-native|"
    r"android-app|ios-app|macos-app|windows-app|webview|jetbrains-plugin|intellij-plugin|"
    r"vscode-extension|chrome-extension|browser-extension|wordpress|woocommerce|shopify)\b",
    re.I,
)

_CLEAN_000_LOOKALIKE_META_RE = re.compile(
    r"\b(?:compiler|interpreter|vm|bytecode|wasm|webassembly|parser|lexer|ast|linter|"
    r"static-analysis|typechecker|type-checker|orm|query-engine|sql|raft|consensus|quic|"
    r"protocol|bundler|transpiler|storage-engine|lsm|vector-search|distributed|postgres|"
    r"postgresql|redis|grpc|oauth2|oidc|mcp|scheduler|queue|workflow|proxy|gateway)\b",
    re.I,
)

_HEAVY_COMPILE_SCAN_SKIP_LANGS = frozenset({
    "cuda", "fortran",
})

_HEAVY_COMPILE_SCAN_SKIP_REPO_RE = re.compile(
    r"(?:^|/)(?:duckdb|php-src|clickhouse|rocksdb|cockroach|tidb|tikv|polars|qdrant|kividb|"
    r"mautic|geoai|llvm|pytorch|tensorflow|servo|chromium|puppeteer|playwright|electron|"
    r"meshtastic|firmware|operating-system|iced|zellij|typst|nushell|gleam|rustpython|"
    r"oxc|biome|swc|ruff|tinymist|alloy|turso|tokio|litgpt|peft|vllm|sglang|s2n-tls|prism)(?:$|[-_])",
    re.I,
)


def _is_fast_pool_only_scan() -> bool:
    return (
        os.environ.get("CWCI_SMALL_IMAGE_000_PRIORITY", "1").strip().lower() not in ("0", "false", "no")
        and int(os.environ.get("CWCI_MAX_HEAVY_COMPILE_SLOTS", "0") or 0) <= 0
    )


def _skip_repo_for_fast_scan(repo: str, lang: str = "") -> bool:
    if not _is_fast_pool_only_scan():
        return False
    if _GUI_OR_HEAVY_TRAP_META_RE.search(repo) or _HEAVY_COMPILE_SCAN_SKIP_REPO_RE.search(repo):
        return True
    if lang and lang in _HEAVY_COMPILE_SCAN_SKIP_LANGS:
        return True
    return False


_RANK_MD_MEM_CACHE: dict[str, dict | None] = {}
_COV_WF0_MEM_SET: set[str] = set()
_COV_WF_POS_MEM_SET: set[str] = set()


def _rank_discovered_repos(repos_list):
    """Prioritize fast-buildable 0/0/0-lookalike Go/Python/TS repos & skip heavy compile / GUI traps (0 API calls)."""
    now_dt = datetime.now(timezone.utc)
    cutoff_120d = (now_dt - timedelta(days=120)).strftime("%Y-%m-%d")
    cutoff_30d = (now_dt - timedelta(days=30)).strftime("%Y-%m-%d")
    fast_only = _is_fast_pool_only_scan()
    fast_core_langs = {"go", "python", "typescript", "javascript"}
    ranked = []
    for idx, repo in enumerate(repos_list):
        if repo.casefold() in EXCLUDE_REPOS:
            continue
        if _skip_repo_for_fast_scan(repo):
            continue
        md = _RANK_MD_MEM_CACHE.get(repo)
        if md is None and repo not in _RANK_MD_MEM_CACHE:
            md_path = CACHE / (hashlib.sha256(repo.encode()).hexdigest() + ".json")
            if md_path.is_file():
                try:
                    _parsed = json.loads(md_path.read_bytes())
                    md = _parsed if isinstance(_parsed, dict) else None
                except Exception:
                    md = None
                _RANK_MD_MEM_CACHE[repo] = md
        if isinstance(md, dict):
            if md.get("archived") or md.get("fork"):
                continue
            lang = str(md.get("language") or "").strip().casefold()
            if lang in _SKIP_DISCOVERED_LANGUAGES or _skip_repo_for_fast_scan(repo, lang):
                continue
            meta_blob = " ".join([
                repo,
                str(md.get("description") or ""),
                " ".join(str(t) for t in (md.get("topics") or ()) if t),
            ])
            if _GUI_OR_HEAVY_TRAP_META_RE.search(meta_blob):
                continue
            pushed = str(md.get("pushed_at") or "")[:10]
            if pushed and pushed < cutoff_120d:
                continue
            stars = int(md.get("stargazers_count") or 0)
            if stars < effective_min_stars(repo):
                continue
            has_000_gene = bool(_CLEAN_000_LOOKALIKE_META_RE.search(meta_blob))
            if fast_only:
                if lang in fast_core_langs and has_000_gene:
                    tier = -2
                elif lang in fast_core_langs:
                    tier = -1
                elif lang == "rust" and has_000_gene and int(md.get("size") or 0) <= 35000:
                    tier = 0
                elif lang in LOW_CONVERT_LANGUAGES or lang == "rust":
                    tier = 2
                else:
                    tier = 1
            else:
                if lang in CLEAN_000_CORE_LANGUAGES or (lang in HIGH_CONVERT_LANGUAGES and has_000_gene):
                    tier = -1
                elif lang in HIGH_CONVERT_LANGUAGES:
                    tier = 0
                elif lang in LOW_CONVERT_LANGUAGES:
                    tier = 2
                else:
                    tier = 1
            recent_30d = 0 if (pushed and pushed >= cutoff_30d) else 1
            ranked.append((tier, 0 if has_000_gene else 1, recent_30d, -stars, idx, repo))
            continue
        if _GUI_OR_HEAVY_TRAP_META_RE.search(repo):
            continue
        ranked.append((2 if fast_only else 1, 1, 1, 0, idx, repo))
    ranked.sort()
    return [r for *_, r in ranked]


def schedule(progress, now, polling):
    """Schedule flagship heavy repos across 60 days (weeks 0..7) first, then remaining curated seed repos."""
    def work_for(repo, *, max_week=13):
        slug = repo.replace("/", "__", 1)
        indexed = HARVEST_STORE / "cached-pairs" / (slug + ".json")
        mark = read(HARVEST_STORE / "windows" / (slug + "--1.json"), {})
        if indexed.exists() and mark.get("retry", 0) <= now:
            cursor = mark.get("cursor", 0) if mark.get("range_policy") in CURSOR_POLICIES else 0
            if cursor < len(read(indexed)["leads"]):
                yield ("archive", repo, -1)
        for week in range(max_week):
            mark_path = HARVEST_STORE / "windows" / (slug + "-" + str(week) + ".json")
            mark = read(mark_path, {})
            if mark.get("retry", 0) <= now and (
                    not mark.get("done")
                    or mark.get("policy") != COVERAGE_POLICY
                    or now - mark_path.stat().st_mtime >= 7 * 86400):
                yield ("window", repo, week)

    flaky_blocked = blocked_repos(ROOT)
    flagship_repos = list(dict.fromkeys(FLAGSHIP_REPOS))
    flagship_set = {r.casefold() for r in flagship_repos}
    seed_repos = list(dict.fromkeys([*flagship_repos, *REPOS]))
    seed_set = {r.casefold() for r in seed_repos}
    other_seed_repos = [r for r in seed_repos if r.casefold() not in flagship_set]

    prioritized_jobs = []
    queued_repos = set()

    def _enqueue_tier(repos_list, weeks_range):
        for target_week in weeks_range:
            for repo in repos_list:
                if not core.repo_in_shard(repo):
                    continue
                rcf = repo.casefold()
                if rcf in queued_repos or rcf in flaky_blocked or rcf in EXCLUDE_REPOS:
                    continue
                cov_path = HARVEST_STORE / "coverage" / (repo.replace("/", "__", 1) + ".json")
                cov = read(cov_path, {})
                if cov.get("policy") == COVERAGE_POLICY and cov.get("workflows") == 0:
                    continue
                slug = repo.replace("/", "__", 1)
                mark_path = HARVEST_STORE / "windows" / (slug + "-" + str(target_week) + ".json")
                mark = read(mark_path, {})
                if mark.get("retry", 0) <= now and (
                        not mark.get("done")
                        or mark.get("policy") != COVERAGE_POLICY
                        or now - mark_path.stat().st_mtime >= 7 * 86400):
                    prioritized_jobs.append(("window", repo, target_week))
                    queued_repos.add(rcf)
                if len(prioritized_jobs) >= WORKERS * 6:
                    return

    fast_refresh_sec = max(3600, int((MINING_CONFIG.get("mining") or {}).get("fast_scan_refresh_sec", 14400) or 14400))

    today_utc = datetime.now(timezone.utc).date()
    _first_chunk_cache: dict[str, int] = {}

    def _repo_first_active_chunk(rname: str) -> int:
        if rname in _first_chunk_cache:
            return _first_chunk_cache[rname]
        fc = 0
        mp = CACHE / (hashlib.sha256(rname.encode()).hexdigest() + ".json")
        if mp.is_file():
            try:
                p_str = str((json.loads(mp.read_bytes()) or {}).get("pushed_at") or "")[:10]
                if len(p_str) == 10:
                    d_ago = max(0, (today_utc - datetime.strptime(p_str, "%Y-%m-%d").date()).days - 1)
                    fc = min(5, max(0, d_ago // 15))
            except Exception:
                fc = 0
        _first_chunk_cache[rname] = fc
        return fc

    def _enqueue_fast15(repos_list, chunks=range(6), refresh_sec=fast_refresh_sec):
        chunk_set = set(chunks)
        max_offset = max(chunk_set) + 1 if chunk_set else 6
        # Pass 1: Strictly prioritize NEVER-SCANNED 15-day slices BEFORE
        # spending worker slots re-polling already-done chunk-0 slices after 4h refresh!
        for allow_refresh in (False, True):
            for offset in range(max_offset):
                if allow_refresh and offset > 0:
                    break
                for repo in repos_list:
                    if not core.repo_in_shard(repo):
                        continue
                    rcf = repo.casefold()
                    if rcf in queued_repos or rcf in flaky_blocked or rcf in EXCLUDE_REPOS:
                        continue
                    chunk_idx = _repo_first_active_chunk(repo) + offset
                    if chunk_idx not in chunk_set:
                        continue
                    tag = f"fast15-{chunk_idx}"
                    eff_refresh = refresh_sec if offset == 0 else max(refresh_sec, 7 * 86400)
                    slug = repo.replace("/", "__", 1)
                    if slug in _COV_WF0_MEM_SET:
                        continue
                    if slug not in _COV_WF_POS_MEM_SET:
                        cov_path = HARVEST_STORE / "coverage" / (slug + ".json")
                        if cov_path.is_file():
                            cov = read(cov_path, {})
                            if cov.get("policy") == COVERAGE_POLICY and cov.get("workflows") == 0:
                                _COV_WF0_MEM_SET.add(slug)
                                continue
                            elif cov.get("workflows", 0):
                                _COV_WF_POS_MEM_SET.add(slug)
                    mark_path = HARVEST_STORE / "windows" / (slug + f"-{tag}.json")
                    if not mark_path.is_file():
                        prioritized_jobs.append(("window", repo, tag))
                        queued_repos.add(rcf)
                        if len(prioritized_jobs) >= WORKERS * 10:
                            return
                        continue
                    if not allow_refresh:
                        continue
                    mark = read(mark_path, {})
                    if mark.get("retry", 0) > now:
                        continue
                    needs_first_scan = (not mark.get("done")) or (mark.get("policy") != COVERAGE_POLICY)
                    needs_refresh = allow_refresh and (not needs_first_scan) and (now - mark_path.stat().st_mtime >= eff_refresh)
                    if needs_first_scan or needs_refresh:
                        prioritized_jobs.append(("window", repo, tag))
                        queued_repos.add(rcf)
                    if len(prioritized_jobs) >= WORKERS * 10:
                        return

    def _repo_cached_lang(rname: str) -> str:
        mp = CACHE / (hashlib.sha256(rname.encode()).hexdigest() + ".json")
        if mp.is_file():
            try:
                return str((json.loads(mp.read_bytes()) or {}).get("language") or "").strip().casefold()
            except Exception:
                return ""
        return ""

    if _is_fast_pool_only_scan():
        flagship_repos = [r for r in flagship_repos if not _skip_repo_for_fast_scan(r, _repo_cached_lang(r))]
        other_seed_repos = [r for r in other_seed_repos if not _skip_repo_for_fast_scan(r, _repo_cached_lang(r))]

    # Priority 1: Full 180-day repo-level excavation across fast-buildable flagship 0/0/0-gene repos.
    _enqueue_fast15(flagship_repos, chunks=range(12))

    # Priority 2 (when fast-pool mode active): Search-discovered active Go/Python/TS 0/0/0-gene repos
    # BEFORE generic systems_60d fallback seeds so newly discovered repos enter intake immediately!
    discovered_limit = max(0, int(os.environ.get("HARDCI_DISCOVERED_LIMIT", "25000")))
    if _is_fast_pool_only_scan() and discovered_limit and len(prioritized_jobs) < WORKERS * 6:
        raw_discovered = [r for r in read(HARVEST_STORE / "repositories.json", {}).get("repos", [])
                          if isinstance(r, str) and r.casefold() not in seed_set]
        discovered = _rank_discovered_repos(raw_discovered)[:discovered_limit]
        _enqueue_fast15(discovered, chunks=range(6))

    # Priority 3: Remaining curated seeds (filtered for fast-buildable languages when heavy slots == 0).
    if len(prioritized_jobs) < WORKERS * 6:
        _enqueue_fast15(other_seed_repos, chunks=range(12))

    if not _is_fast_pool_only_scan() and discovered_limit and len(prioritized_jobs) < WORKERS * 6:
        raw_discovered = [r for r in read(HARVEST_STORE / "repositories.json", {}).get("repos", [])
                          if isinstance(r, str) and r.casefold() not in seed_set]
        discovered = _rank_discovered_repos(raw_discovered)[:discovered_limit]
        _enqueue_fast15(discovered, chunks=range(6))

    # Priority 4: Fallback deep per-workflow weekly sweeps across curated seeds only when fast15 queue is empty.
    if len(prioritized_jobs) < WORKERS * 2:
        _enqueue_tier(flagship_repos, range(13))
    if len(prioritized_jobs) < WORKERS * 2:
        _enqueue_tier(other_seed_repos, range(13))

    return [], deque(prioritized_jobs)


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
                if now >= refresh_at or (len(queue) < WORKERS * 2 and now >= refresh_at - 12):
                    if _tokens_only_mode():
                        _load_token_pool()
                    else:
                        login = subprocess.check_output(["gh", "config", "get", "user", "--host", "github.com"],
                                                        text=True, timeout=10).strip()
                        if login != ACCOUNT:
                            raise AccessDenied("当前 CLI 账号与指定账号不符")
                        if not refresh_at:
                            reserve_request("user")
                            if request("user", token=None)[0]["login"] != ACCOUNT:
                                raise AccessDenied("GitHub API 身份与指定账号不符")
                    heads, queue = schedule(progress, now, polling)
                    active_jobs = set(outstanding.values())
                    queue = deque(job for job in queue if job not in active_jobs)
                    refresh_at = now + 15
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
                # Dispatch continuous repo discovery FIRST (every 15s) unless external repofeeder handles Search API!
                _skip_disc = os.environ.get("CWCI_DISABLE_SCAN_DISCOVER", "").strip().lower() in ("1", "true", "yes")
                if (not _skip_disc and len(outstanding) < WORKERS and discovery_job not in outstanding.values()
                        and now >= max(search_at, retry_at.get(discovery_job, 0))):
                    outstanding[pool.submit(expand)] = discovery_job
                    search_at = now + 15
                busy = {job[1] for job in outstanding.values()}
                reserve_disc_slot = 1 if (
                    not _skip_disc
                    and WORKERS >= 4
                    and discovery_job not in outstanding.values()
                    and now + 6 >= max(search_at, retry_at.get(discovery_job, 0))
                ) else 0
                scan_worker_cap = max(1, WORKERS - reserve_disc_slot)
                for _ in range(len(queue)):
                    if len(outstanding) >= scan_worker_cap:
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
                budget = read(STORE / "budget.json", {})
                if not (STORE / "pause.json").exists():
                    acct = "token-pool" if _tokens_only_mode() else ACCOUNT
                    save(STORE / "status.json", dict(account=acct, state="running", workers=WORKERS,
                         active=len(outstanding), tasks=[list(t) for t in outstanding.values()],
                         timestamp=now, remaining=budget.get("remaining"), reserve=RESERVE,
                         targets=len(heads), scanned_targets=len(progress), refresh_seconds=REFRESH))
                if outstanding:
                    wait(outstanding, timeout=5, return_when=FIRST_COMPLETED)
                else:
                    reserve_request("rate_limit")
                    time.sleep(5)
            except AccessDenied as exc:
                msg_exc = str(exc)
                # Multi-token pool resilience: if an in-flight worker hit RESERVE on one token while
                # other tokens in the pool still have quota, rotate via reserve_request instead of pausing!
                if "预留线" in msg_exc and len(_load_token_pool()) > 1:
                    try:
                        reserve_request("rate_limit")
                        print("Rotated active GitHub token after in-flight reserve hit:", msg_exc[:120], flush=True)
                        continue
                    except AccessDenied as rot_exc:
                        msg_exc = str(rot_exc)
                if not (STORE / "pause.json").exists():
                    rem_val = read(STORE / "budget.json", {}).get("remaining")
                    if not isinstance(rem_val, int):
                        m_rem = re.search(r"余额\s*(\d+)\s*次", msg_exc)
                        rem_val = int(m_rem.group(1)) if m_rem else 0
                    pause(msg_exc, min(int(rem_val), RESERVE), session)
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
    allowed_accounts = {ACCOUNT, "token-pool"} if (_tokens_only_mode() or os.environ.get("HARDCI_GH_TOKENS_FILE")) else {ACCOUNT}
    rec_rem = record.get("remaining")
    rem_ok = (rec_rem is None and "预留线" in record.get("reason", "")) or (
        isinstance(rec_rem, int) and rec_rem <= record.get("reserve", RESERVE)
    )
    if (record.get("account") not in allowed_accounts or not rem_ok or "预留线" not in record.get("reason", "")):
        raise SystemExit("Pause requires separate review")
    if isinstance(rec_rem, int) and rec_rem > RESERVE and not _tokens_only_mode() and not os.environ.get("HARDCI_GH_TOKENS_FILE"):
        try:
            live = json.loads(subprocess.check_output(["gh","api","rate_limit"],timeout=40))["resources"]["core"]
            reset = 0 if live["remaining"] > RESERVE else live["reset"]
        except (subprocess.SubprocessError, OSError, ValueError, KeyError):
            reset = time.time() + 15
    errors = 0
    while True:
        pool = _load_token_pool()
        wait_sec = max(0, reset + 5 - time.time())
        if len(pool) > 1 or os.environ.get("HARDCI_GH_TOKENS_FILE"):
            # Poll at most every 30s so hot-adding a fresh token resumes without waiting for reset.
            wait_sec = min(wait_sec, 30)
        time.sleep(wait_sec)
        if not pause.exists() or pause.read_bytes() != snapshot:
            return
        backoff = ROOT / "api-backoff.json"
        if backoff.exists():
            until = json.loads(backoff.read_bytes()).get("until", 0)
            if until > time.time():
                reset = max(reset, until)
                continue
        pool = _load_token_pool()
        prev_budget = read(STORE / "budget.json", {})
        prev_tokens = dict(prev_budget.get("tokens") or {})
        best = None
        earliest = None
        new_tokens = {}
        for tid, tok in pool:
            try:
                kwargs = {"timeout": 40}
                if tok:
                    kwargs["env"] = dict(os.environ, GH_TOKEN=tok)
                was_cooled = bool((prev_tokens.get(tid) or {}).get("cooldown_until"))
                # Probe free `rate_limit` (0 core quota!) first so cooled accounts at 200 never leak calls while polling.
                rl_raw = subprocess.check_output(["gh", "api", "rate_limit"], **kwargs)
                if b"\n\n" not in rl_raw.replace(b"\r\n", b"\n") and rl_raw.lstrip().startswith(b"{"):
                    rl_core = json.loads(rl_raw)["resources"]["core"]
                    rem = int(rl_core["remaining"])
                    lim = int(rl_core.get("limit") or 5000)
                    rst = int(rl_core["reset"])
                    earliest = rst if earliest is None else min(earliest, rst)
                    ready = _is_full_reset(rem, lim) if was_cooled else (rem > RESERVE)
                    tb = dict(remaining=rem, limit=lim, reset=rst, sampled=time.time())
                    if not ready:
                        tb["cooldown_until"] = rst
                        new_tokens[tid] = tb
                        continue
                    if tid != "default":
                        # Zero-quota unlock for token-pool PATs so `remaining` stays strictly 5000 upon full reset!
                        new_tokens[tid] = tb
                        if best is None or rem > best[0]:
                            best = (rem, rst, tid, tid)
                        continue
                raw = subprocess.check_output(["gh", "api", "--include", "user"], **kwargs)
                head, _, body = raw.replace(b"\r\n", b"\n").partition(b"\n\n")
                headers = dict(line.lower().split(b": ", 1) for line in head.splitlines() if b": " in line)
                login = json.loads(body)["login"]
            except (subprocess.SubprocessError, OSError, ValueError, KeyError):
                continue
            if tid == "default" and login != ACCOUNT:
                if len(pool) == 1:
                    return
                continue
            if headers.get(b"x-ratelimit-resource") != b"core":
                if len(pool) == 1:
                    return
                continue
            rem = int(headers[b"x-ratelimit-remaining"])
            lim = int(headers.get(b"x-ratelimit-limit") or 5000)
            rst = int(headers[b"x-ratelimit-reset"])
            earliest = rst if earliest is None else min(earliest, rst)
            was_cooled = bool((prev_tokens.get(tid) or {}).get("cooldown_until"))
            ready = _is_full_reset(rem, lim) if was_cooled else (rem > RESERVE)
            tb = dict(remaining=rem, limit=lim, reset=rst, sampled=time.time())
            if not ready:
                tb["cooldown_until"] = rst
            new_tokens[tid] = tb
            if ready and (best is None or rem > best[0]):
                best = (rem, rst, tid, login)
        if not new_tokens:
            errors += 1
            if errors >= 12:
                return
            reset = time.time() + min(60, 10 * errors)
            continue
        errors = 0
        reset = earliest or (time.time() + 30)
        if best is None:
            if reset <= time.time() and len(pool) == 1 and not os.environ.get("HARDCI_GH_TOKENS_FILE"):
                return
            continue
        remaining, tok_reset, tid, login = best
        with (STORE / "budget.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            if not pause.exists() or pause.read_bytes() != snapshot:
                return
            save(STORE / "budget.json", dict(remaining=remaining, reset=reset, sampled=time.time(),
                                             active_token=tid, token_count=len(pool), tokens=new_tokens))
            pause.rename(STORE / f"quota-pause-{time.time_ns()}.record")
        print(f"Resuming {login} ({tid}), {remaining} core requests at last check", flush=True)
        return True


def supervise(reset=None):
    if not ACCOUNT and not _tokens_only_mode():
        raise SystemExit("Set HARDCI_OWNER to the authenticated GitHub account.")
    STORE.mkdir(parents=True, exist_ok=True)
    with (STORE / "scanner.lock").open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            lock.seek(0)
            holder = lock.read().strip() or "unknown"
            print(f"[scan] scanner.lock already held by active scanner (pid={holder}); skipping duplicate start.", flush=True)
            time.sleep(15)
            return
        lock.seek(0)
        lock.truncate()
        lock.write(f"{os.getpid()}\n")
        lock.flush()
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

