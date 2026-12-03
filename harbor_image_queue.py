"""Start bounded Docker builds as individual reviewed source bundles become ready."""
import argparse
import fcntl
import hashlib
import json
import sys
import logging
import os
import harbor_linux
import failure_signatures
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor

from pathlib import Path
import harbor_dependencies
import harbor_ecosystems
import harbor_model_build
import harbor_php
import harbor_services
import workflow_scope
import harbor_admission
import workflow_plan
import workflow_environment
from harbor_intake import campaign_target_reached, pair_key
from harbor_review_queue import STORE, directory, read
from replay import save
from workflow_yaml import load_workflow


COMPILER_MODULES = (workflow_plan, workflow_environment, workflow_scope, harbor_linux, harbor_php, harbor_services,
                    harbor_admission, harbor_dependencies, harbor_ecosystems, harbor_model_build,
                    failure_signatures)
VERSION = hashlib.sha256(Path(__file__).read_bytes() + b"".join(
    Path(m.__file__).read_bytes() for m in COMPILER_MODULES)).hexdigest()



def base(ref, log):
    args = ["docker", "image", "inspect", "-f", "{{json .RepoDigests}}", ref]
    result = subprocess.run(args, capture_output=True, text=True)
    if result.returncode or not json.loads(result.stdout or "[]"):
        candidates = [ref]
        if "/" not in ref:
            candidates.extend([f"docker.m.daocloud.io/library/{ref}", f"docker.1ms.run/library/{ref}"])
        elif not ref.startswith(("ghcr.io/", "docker.")):
            candidates.extend([f"docker.m.daocloud.io/{ref}", f"docker.1ms.run/{ref}"])
        pulled = False
        for attempt in range(3):
            target = candidates[min(attempt, len(candidates) - 1)]
            pull_res = subprocess.run(["docker", "pull", target], stdout=log, stderr=subprocess.STDOUT, timeout=900)
            if pull_res.returncode == 0:
                if target != ref:
                    subprocess.run(["docker", "tag", target, ref], stdout=log, stderr=subprocess.STDOUT)
                pulled = True
                break
            time.sleep(3 * (attempt + 1))
        if not pulled:
            subprocess.run(["docker", "pull", ref], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
        result = subprocess.run(args, capture_output=True, check=True, text=True)
    digests = json.loads(result.stdout)
    if not digests:
        raise ValueError(f"No immutable registry digest available for {ref}")
    return digests[0]


def build(row):
    dest = directory(row, "builds")
    package = dest / "workflow-build"
    receipt = package / "status.json"
    key = pair_key(row)
    src = read(dest / "source-status.json")
    if src["state"] != "sources_ready" or src["pair"] != key or set(src["workflows"]) != set(row["workflows"]):
        return
    # Scope and file contents are immutable for these exact Git trees.
    materials = [Path(p).read_bytes() for p in sorted(set(row["workflows"].values()))]
    candidates = [json.loads(data) for data in materials]
    scope = workflow_scope.load_or_build(dest, row, src, candidates, STORE.parent / "upstream")
    approved_adapters = harbor_model_build.applied(dest, scope)
    identity = json.dumps([VERSION,key,src["trees"],sorted(src["workflows"]),scope["fingerprint"],approved_adapters,
                           [hashlib.sha256(data).hexdigest() for data in materials]],sort_keys=True)

    fingerprint = hashlib.sha256(identity.encode()).hexdigest()
    prior_receipt = read(receipt) if receipt.exists() else {}
    previous = prior_receipt if prior_receipt.get("fingerprint") == fingerprint else {}
    if (previous.get("state") in ("image_ready","unsupported","filtered_out") or previous.get("retry_after",0)>time.time()
            or previous.get("state")=="build_failed" and previous.get("attempt",0)>=3):
        return
    package.mkdir(exist_ok=True)
    common = dict(pair=key, fingerprint=fingerprint, trees=src["trees"],recipe="workflow-plan")
    for side in ("wrong", "right"):
        for tpath in src["workflows"]:
            tf = dest / side / tpath
            if tf.is_file():
                wf_def = load_workflow(tf.read_bytes())
                prot_ids = {jn for jn, jr in scope["workflows"].get(side, {}).get(tpath, {}).get("jobs", {}).items()
                            if jr.get("protected_historical_failure")}
                unrunnable = workflow_scope.target_unrunnable_reason(wf_def, prot_ids)
                if unrunnable:
                    save(receipt, dict(common, state="filtered_out", reason=unrunnable, updated=time.time()))
                    return
    try:
        paths = scope["required"]
        frozen_scope = dest/"workflow-scopes"/(scope["fingerprint"]+".json")
        common["coverage"] = dict(required=paths, excluded=scope["excluded"],
            scope_sha256=hashlib.sha256(frozen_scope.read_bytes()).hexdigest(), scope_file=str(frozen_scope))
        if any(not (dest/side/path).is_file() for side in ("wrong","right") for path in paths):
            raise workflow_plan.Unsupported("a required workflow is present on only one historical tree")
        tool_versions = harbor_ecosystems.tool_pins(candidates)
        plans = {}
        blocked = {}
        for side in ("wrong", "right"):
            def historical_file(name):
                result = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[side]+":"+name],
                                        capture_output=True, timeout=30)
                if result.returncode:
                    raise workflow_plan.Unsupported(f"{side}: historical file {name!r} unavailable")
                return result.stdout

            blocked[side] = []
            plans[side] = [job for path in paths for job in workflow_plan.plan_workflow(
                path, workflow_scope.selected_source((dest/side/path).read_bytes(),scope["workflows"][side][path]["jobs"]),
                historical_file, blocked=blocked[side], pins=tool_versions, adapters=approved_adapters)]
        if any(blocked.values()):
            common["unsupported_jobs"] = blocked
            common["translated_matrix_jobs"] = {side: len(jobs) for side, jobs in plans.items()}
            first = (blocked["wrong"] or blocked["right"])[0]
            raise workflow_plan.Unsupported(first["reason"])
        for side in ("wrong", "right"):
            workflow_scope.verify_translation(scope, plans[side], side)
        if not plans["right"] or plans["wrong"] != plans["right"]:
            raise workflow_plan.Unsupported("the two commits require different execution plans")
        plan, omissions = harbor_admission.omit_historical_timeouts(plans["right"], candidates)
        common["coverage"]["excluded_jobs"] = omissions
        # Resolve diagnostics before spending any Docker time on an unbindable job.
        harbor_admission.job_expectations(plan, candidates)
        for job in plan:
            packages = {o["value"] for o in approved_adapters.values() if o["action"]=="build_package"}
            if packages:
                job["system_packages"] = sorted(set(job.get("system_packages", [])) | packages)
        families={lang for job in plan for lang in job["tools"]}
        if len(families)>1 and not (families.issubset({"python","node","go","rust","java"}) or families == {"php","node"}):
            raise workflow_plan.Unsupported("mixed toolchains require a compatible runtime adapter")
    except (ValueError, KeyError, TypeError, AttributeError) as exc:
        save(receipt,dict(common,state="unsupported",reason=str(exc),updated=time.time()))
        return
    verifier = workflow_environment.verifier(plan).encode()
    verifier_digest = hashlib.sha256(verifier).hexdigest()
    if (prior_receipt.get("state") == "image_ready" and prior_receipt.get("image")
            and prior_receipt.get("verifier_sha256") == verifier_digest
            and prior_receipt.get("coverage", {}).get("scope_sha256") == common["coverage"]["scope_sha256"]
            and prior_receipt.get("generation") and (Path(prior_receipt["generation"]) / "workflow-plan.json").is_file()
            and read(Path(prior_receipt["generation"]) / "workflow-plan.json") == plan):
        insp = subprocess.run(["docker", "image", "inspect", "--format", "{{.Id}}", prior_receipt["image"]],
                              capture_output=True, text=True)
        if not insp.returncode and insp.stdout.strip() == prior_receipt["image"]:
            return
    frozen = package/"generations"/fingerprint
    frozen.mkdir(parents=True, exist_ok=True)
    save(package/"workflow-plan.json", plan)
    save(frozen/"workflow-plan.json", plan)
    (frozen/"test.sh").write_bytes(verifier)
    common.update(generation=str(frozen), verifier_sha256=verifier_digest,
                  plan_sha256=hashlib.sha256((frozen/"workflow-plan.json").read_bytes()).hexdigest())
    attempt=previous.get("attempt",0)+1
    logpath=frozen/f"build-{attempt}.log"
    common.update(attempt=attempt,started=time.time(),log=str(logpath))
    save(receipt,dict(common,state="preparing_image"))
    try:
        with logpath.open("w") as log:
            context=package/"context"
            context.mkdir(exist_ok=True)
            inventories = {side: harbor_dependencies.inventory(dest/"source.git", row[side]) for side in ("wrong","right")}
            save(package/"dependency-inputs.json", inventories)
            common["bases"]=workflow_environment.make_inputs(plan,context,base,log,inventories)
            for side, filename in (("wrong","fault.tar"),("right","repair.tar")):
                with (context/filename).open("wb") as stream:
                    subprocess.run(["git","-C",str(dest/"source.git"),"archive",row[side]],
                                   stdout=stream,stderr=log,check=True,timeout=300)
            tag = "hardci-env:" + hashlib.sha256(fingerprint.encode()).hexdigest()[:20]
            save(receipt, dict(common, state="building", tag=tag))
            subprocess.run(["docker", "build", "--pull=false", "--progress=plain", "--iidfile", str(package / "image-id"),
                            "-t", tag, str(context)], stdout=log, stderr=subprocess.STDOUT, check=True, timeout=900)
            image = (package / "image-id").read_text().strip()
            _, has_checks = workflow_environment.preflight_script(plan)
            if has_checks:
                save(receipt, dict(common, state="offline_preflight", image=image))
                for filename in ("fault.tar","repair.tar"):
                    with (context/filename).open("rb") as tree:
                        subprocess.run(["docker","run","--rm","--network","none","--cpus","4","--memory","12g",
                                        "--security-opt","no-new-privileges","-i","--entrypoint","bash",image,
                                        "/opt/dependency-preflight.sh"],stdin=tree,stdout=log,stderr=subprocess.STDOUT,
                                       check=True,timeout=600)
                common["offline_preflight"] = ["wrong","right"]
            save(receipt, dict(common, state="image_ready", tag=tag, image=image, finished=time.time()))
    except (subprocess.SubprocessError, OSError, ValueError) as exc:
        save(receipt, dict(common, state="build_failed", error=str(exc), finished=time.time(),
                           retry_after=time.time()+min(900, 60*2**(attempt-1))))


def dispatch(row):
    # Each new build imports the current adapters independently. A long-running
    # image cannot keep later tasks on a superseded translation policy.
    subprocess.run([sys.executable, str(Path(__file__).resolve()), "--one"],
                   input=json.dumps(row), text=True, check=True)


def _estimate_jobs(dest, package, row):
    plan_file = package / "workflow-plan.json"
    if plan_file.is_file():
        try:
            return max(1, len(read(plan_file)))
        except Exception:
            pass
    total = 0
    for w in row.get("workflows", ()):
        wf_path = dest / "right" / w
        if wf_path.is_file():
            try:
                wf = load_workflow(wf_path.read_bytes())
                total += len((wf.get("jobs") or {}))
            except Exception:
                total += 4
    return total or 8


def run(follow):
    running, seen = {}, {}
    workers = min(8,max(4,int(os.environ.get("HARDCI_BUILD_WORKERS","6"))))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        while True:
            for key, future in list(running.items()):
                if future.done():
                    try:
                        future.result()
                    except Exception:
                        logging.exception("Image dispatch failed for %s", key)
                        seen.pop(key,None)
                    del running[key]
            if campaign_target_reached(STORE):
                if not running:
                    return
                time.sleep(3)
                continue
            q = STORE / "queue.json"
            policy = tuple(sorted((p.name,p.stat().st_mtime_ns) for p in Path(__file__).resolve().parent.glob("*.py")))
            active_repos = {}
            for running_key in running:
                repo_name = running_key.partition("@")[0]
                active_repos[repo_name] = active_repos.get(repo_name, 0) + 1
            from harbor_repo_health import blocked_repos
            flaky_blocked = blocked_repos(STORE.parent)
            pending_rows = []
            for row in read(q)["build_ready"] if q.exists() else []:
                if row["repository"].casefold() in flaky_blocked:
                    continue
                key = pair_key(row)
                dest = directory(row, "builds")
                accepted = STORE / "campaign-100/accepted" / row["repository"].replace("/", "__") / (row["right"]+".json")
                source = dest/"source-status.json"
                if key in running or accepted.exists() or not source.exists() or read(source).get("state") != "sources_ready":
                    continue
                package = dest/"workflow-build"
                status = read(package/"status.json") if (package/"status.json").exists() else {}
                if status.get("state") == "filtered_out" and seen.get(key):
                    continue
                inputs = [Path(p) for p in set(row["workflows"].values())]
                inputs += [source,dest/"workflow-scope.json",package/"model-conversion.json"]
                stamp = (policy,tuple((str(p),p.stat().st_mtime_ns) for p in sorted(inputs) if p.is_file()))
                retry_due = (status.get("state")=="build_failed" and status.get("attempt",0)<3
                             and time.time()>=status.get("retry_after",0))
                if seen.get(key)==stamp and not retry_due:
                    continue
                pending_rows.append((row, key, stamp, _estimate_jobs(dest, package, row), status.get("state") == "unsupported"))
            while len(running) < workers and pending_rows:
                has_idle_repo = any(active_repos.get(item[0]["repository"], 0) == 0 for item in pending_rows)
                pending_rows.sort(key=lambda item: (active_repos.get(item[0]["repository"], 0) > 0,
                                                    item[4],
                                                    item[3],
                                                    active_repos.get(item[0]["repository"], 0),
                                                    item[1]))
                if has_idle_repo and active_repos.get(pending_rows[0][0]["repository"], 0) > 0:
                    break
                if not has_idle_repo and active_repos.get(pending_rows[0][0]["repository"], 0) >= 1 and len(running) >= 2:
                    # Leave remaining build slots free for newly unlocked repositories instead of stacking duplicates.
                    break
                row, key, stamp, _, _ = pending_rows.pop(0)
                running[key] = pool.submit(dispatch, row)
                seen[key] = stamp
                active_repos[row["repository"]] = active_repos.get(row["repository"], 0) + 1
            if not follow and not running:
                return
            time.sleep(3)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--follow", action="store_true")
    parser.add_argument("--one", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.one:
        row = json.load(sys.stdin)
        with (directory(row,"builds")/"image-build.lock").open("a") as lock:
            fcntl.flock(lock,fcntl.LOCK_EX)
            build(row)
    else:
        with (STORE / "image-worker.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            run(args.follow)
