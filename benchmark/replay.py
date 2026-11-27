"""Run fixed cross-workflow tasks, repeat calibration, or score a candidate patch."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import shutil
import sys
import time
from uuid import uuid4

ROOT=Path(__file__).resolve().parent
IMAGE="python@sha256:db3ff2e1800a8581e2c48a27c3995339d47bdf046da21c7627accd3d51053a93"
PLATFORM_IMAGE="sha256:1c03896dbf0ef4a2b86f1462395249e810c589e25d8c0b002faabc38aa144686"
NAMES={"validate":"Validate JSON Schemas","pre-commit-checks":"Maintenance: precommit checks"}


def execute(task, revision, workflow, trial, logs, patch=None, *, registry_file=None, timeout=900):
    name="crossworkflowci-"+uuid4().hex
    source=ROOT/"sources"/task["repo"].replace("/","__")
    cmd=["docker","run","--name",name,"--rm","--pull=never","--network","none","--read-only","--cap-drop","ALL",
         "--security-opt","no-new-privileges","--pids-limit","150","--cpus","1.5","--memory","2200m",
         "--user","65534:65534","--tmpfs","/tmp:rw,exec,nosuid,size=1500m,mode=1777"]
    for src,dst in [(ROOT/"runtime","/runtime"),(source,"/source"),(ROOT/"worker.py","/worker.py"),
                    (registry_file or ROOT/"candidate-registry.json","/registry.json")]:
        cmd.extend(["-v",f"{src}:{dst}:ro"])
    if patch:cmd.extend(["-v",f"{patch.resolve()}:/candidate.patch:ro"])
    cmd.extend([PLATFORM_IMAGE,"python3","/worker.py","/registry.json",task["id"],revision,workflow])
    started=time.monotonic()
    try:
        proc=subprocess.run(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=timeout)
        output=proc.stdout
        verdict=json.loads(output.splitlines()[-1].removeprefix("WORKFLOW_RESULT ")) if proc.returncode==0 else {"outcome":"infrastructure","code":proc.returncode}
    except subprocess.TimeoutExpired:
        subprocess.run(["docker","rm","-f",name],capture_output=True,timeout=30)
        output=f"Container timed out after {timeout} seconds\n";verdict={"outcome":"infrastructure","error":"timeout"}
    except (OSError,ValueError,IndexError) as exc:
        output=locals().get("output","")+str(exc);verdict={"outcome":"infrastructure","error":str(exc)}
    prefix=logs/f"{revision}-{workflow}-{trial}"
    prefix.with_suffix(".log").write_text(output)
    expected="success" if patch else task["after" if revision=="fix" else "before"][NAMES[workflow]]["verdict"].lower()
    verdict.update(task=task["id"],revision=revision,workflow=workflow,trial=trial,expected=expected,matched=verdict['outcome']==expected,seconds=round(time.monotonic()-started,1))
    target=prefix.with_suffix(".json");temp=prefix.with_suffix(".tmp");temp.write_text(json.dumps(verdict,indent=2)+"\n");temp.replace(target)
    return verdict


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task")
    parser.add_argument("--patch", type=Path, help="apply a unified Git diff to the fault commit")
    parser.add_argument("--logs", type=Path, required=True, help="new result directory")
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats != 3:
        parser.error("formal evaluation requires three rounds per side")
    registry = json.loads((ROOT / "candidate-registry.json").read_text())
    task = next((t for t in registry if t["id"] == args.task), None)
    if not task:
        parser.error("unknown task")
    if args.patch and not args.patch.is_file():
        parser.error("patch file not found")
    if args.logs.exists():
        parser.error("choose a new result directory to preserve previous runs")
    args.logs.mkdir(parents=True)
    sys.path.insert(0, str(ROOT.parent/'collection-100'))
    from replay_scope import exclusions, excluded
    from replay_timing import timeout_exclusion
    from collect import save
    commits = dict(fault=task['bad'], repair=task['fix'])
    folder = ROOT.parent/'collection-100/tasks'/task['id']
    archive = folder/'task.json'
    archived_commits = json.loads(archive.read_text()).get('commits', {}) if archive.is_file() else {}
    bound = all(archived_commits.get(k)==v for k,v in commits.items())
    state_dir = folder if bound else ROOT/'evaluation-state'/task['id']
    marker = timeout_exclusion(state_dir, commits)
    if marker:
        save(args.logs/'verdict.json', marker)
        print(marker['reason'])
        return 2
    optional = [row for row in exclusions(folder, commits) if row['kind']=='allowed_failure'] if bound else []
    workflows = [wf for wf in task['workflows'] if not excluded(optional, f'.github/workflows/{wf}.yml')]
    if len(workflows)<2 or any(row.get('job') and row['workflow'] in
                               {f'.github/workflows/{wf}.yml' for wf in workflows} for row in optional):
        save(args.logs/'verdict.json', dict(status='undetermined',reason='fixed runner needs a matching retained scope'))
        return 2
    patch = None
    if args.patch:
        patch = args.logs / "submitted.patch"
        shutil.copyfile(args.patch, patch)
        patch.chmod(0o644)
        from patch_applicability import record
        source=ROOT/'sources'/task['repo'].replace('/','__')
        report=record(source,task['bad'],patch,args.logs/'applicability.json')
        if report['status']!='applicable':
            print('Patch applicability:',report['status'],flush=True)
            return 1 if report['status']=='inapplicable' else 2
    revisions = ["bad"] if patch else ["bad", "fix"]
    results = []
    for revision in revisions:
        valid = 0
        environment_failures = []
        with ThreadPoolExecutor(max_workers=min(4, len(workflows))) as pool:
            attempt = 0
            while valid < 3:
                attempt += 1
                dest = args.logs if attempt == valid+1 else args.logs / f'{revision}-attempt-{attempt}'
                dest.mkdir(exist_ok=True)
                futures = [pool.submit(execute,task,revision,wf,valid+1,dest,patch) for wf in workflows]
                rows = [future.result() for future in futures]
                for row in rows:
                    row['attempt'] = attempt
                    row['log'] = str((dest/f"{revision}-{row['workflow']}-{valid+1}.log").relative_to(args.logs))
                if any(row['outcome']=='infrastructure' for row in rows):
                    report = dest / f'{revision}-environment-{attempt}.json'
                    save(report, dict(status='undetermined', results=rows))
                    environment_failures.append(str(report.resolve()))
                    if len(environment_failures)==3:
                        record = dict(**commits,status='excluded_unstable_environment',side=revision,
                                      reason='Three consecutive environment failures on the same side',
                                      attempts=environment_failures)
                        save(args.logs/'verdict.json', record)
                        save(state_dir/'replay-environment-exclusion.json', record)
                        return 2
                    continue
                environment_failures.clear()
                valid += 1
                results.extend(rows)
                print(f'{revision} round {valid}/3 completed',flush=True)
    results.sort(key=lambda r:(r["revision"],r["workflow"],r["trial"]))
    save(args.logs/'results.json', results)
    signatures = {}
    for row in results:
        signatures.setdefault((row["revision"], row["workflow"]), set()).add(
            (row["outcome"], row.get("step"), tuple(row.get("hooks", []))))
    accepted = all(r["matched"] for r in results) and all(len(v) == 1 for v in signatures.values())
    if patch:
        print("PASS" if accepted else "FAIL")
    else:
        print("Historical outcomes reproduced" if accepted else "Reproduction mismatch")
    return 0 if accepted else 1


if __name__ == "__main__":
    sys.exit(main())
