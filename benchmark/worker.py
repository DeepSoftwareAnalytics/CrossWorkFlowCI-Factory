"""Run one repository workflow inside the offline container."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

TMP = Path("/tmp")
SRC = TMP / "src"


def command(args, **kwargs):
    return subprocess.run(args, cwd=SRC, text=True, check=True, **kwargs)


def prepare(task, sha):
    os.environ.update(HOME="/tmp/home", CI="true", TZ="UTC", PYTHONHASHSEED="0",
                      PRE_COMMIT_HOME="/tmp/hook-cache", PRE_COMMIT_NO_CONCURRENCY="1",
                      PIP_NO_INDEX="1", PIP_FIND_LINKS="/runtime/tools/wheels",
                      PIP_DISABLE_PIP_VERSION_CHECK="1", GIT_EXEC_PATH="/runtime/git-core",
                      npm_config_cache="/tmp/npm-cache", npm_config_offline="true",
                      npm_config_fund="false", npm_config_audit="false",
                      npm_config_update_notifier="false")
    path = "/tmp/venv/bin:/runtime/bin:" + os.environ["PATH"]
    os.environ["PATH"] = ("/runtime/node18/bin:" if task["node"] == "18" else "") + path
    SRC.mkdir()
    (TMP / "home").mkdir()
    command(["git","init","-q"])
    (SRC / ".git/objects/info/alternates").write_text("/source/objects\n")
    command(["git","read-tree","--reset","-u",sha])
    command(["git","update-ref","HEAD",sha])
    if Path("/candidate.patch").exists():
        try:
            apply_candidate(task, sha)
        except (ValueError, TypeError, KeyError, subprocess.CalledProcessError) as exc:
            raise InvalidPatchError(str(exc)) from exc
    shutil.copytree("/runtime/npm-cache/_cacache", "/tmp/npm-cache/_cacache")


class InvalidPatchError(ValueError):
    pass


def apply_candidate(task, sha):
    command(["git","apply","--index","--whitespace=nowarn","/candidate.patch"])
    paths=command(["git","diff","--cached","--name-only","-z"],capture_output=True).stdout.split("\0")
    # Candidate files may change repository inputs, but the grading machinery stays frozen.
    if any(p and not (p.startswith(("src/schemas/", "src/api/")) or p in task["changed"]) for p in paths):
        raise ValueError("candidate changes files outside the task inputs")
    if task.get("dependency_inputs"):
        for path in (".pre-commit-config.yaml", "package.json"):
            old=command(["git","show",sha+":"+path],capture_output=True).stdout
            new=(SRC/path).read_text()
            if path.endswith(".yaml"):
                pattern=r"(prettier-plugin-toml@)[0-9]+\.[0-9]+\.[0-9]+"
                if re.sub(pattern, r"\1VERSION",old)!=re.sub(pattern, r"\1VERSION",new):
                    raise ValueError("hook commands and coverage must be preserved")
            else:
                left,right=json.loads(old),json.loads(new)
                deps_before=left.pop("devDependencies")
                deps_after=right.pop("devDependencies",{})
                if left!=right or set(deps_before)!=set(deps_after):
                    raise ValueError("scripts and dependency names must be preserved")
                if any(not re.fullmatch(r"[~^]?\d+\.\d+\.\d+",v) for k,v in deps_after.items() if v!=deps_before[k]):
                    raise ValueError("changed dependencies must use registry versions")


def run(task, kind):
    if kind == "pre-commit-checks":
        command(["python3","-m","venv","/tmp/venv"])
        for key,value in [("protocol.file.allow","always"),("user.name","Replay"),("user.email","replay@localhost")]:
            command(["git","config","--global",key,value])
        for name,remote in [("prettier","rbubley/mirrors-prettier"),("codespell","codespell-project/codespell")]:
            path=f"/runtime/repos/{name}.git"
            command(["git","config","--global","--add","safe.directory",path])
            command(["git","config","--global",f"url.file://{path}.insteadOf",f"https://github.com/{remote}"])
    for step in task["workflows"][kind]:
        print("RUN",step,flush=True)
        proc = subprocess.run(step.split(),cwd=SRC,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        if not proc.returncode:
            print("PASS",step,flush=True)
            continue
        lines=proc.stdout.splitlines()
        selected=[line for line in lines if re.search(r'error|failed|warn\]|hook id:|would reformat|files were modified',line,re.I)]
        print("\n".join(selected[-28:]+lines[-20:])[-14000:],flush=True)
        if step=="pre-commit run --all-files":
            hooks=[k for k in ("prettier","codespell") if re.search(r"^"+k+r"\.+Failed",proc.stdout,re.M)]
            if not hooks:return {"outcome":"infrastructure","step":step,"code":proc.returncode}
            return {"outcome":"failure","step":step,"hooks":hooks,"code":proc.returncode}
        if step in {"node ./cli.js check","node ./cli.js coverage","npm run eslint","npm run typecheck"} and proc.returncode==1 and not re.search(r'ENETUNREACH|ENOTFOUND|ENOSPC|out of memory|EAI_AGAIN|Cannot find module',proc.stdout,re.I):
            return {"outcome":"failure","step":step,"code":proc.returncode}
        return {"outcome":"infrastructure","step":step,"code":proc.returncode}
    return {"outcome":"success"}


if __name__ == "__main__":
    registry, task_id, revision, workflow=sys.argv[1:]
    task=next(t for t in json.loads(Path(registry).read_text()) if t["id"]==task_id)
    try:
        prepare(task,task[revision])
        verdict=run(task,workflow)
    except InvalidPatchError as exc:
        verdict={"outcome":"invalid_patch","error":str(exc)}
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        verdict={"outcome":"infrastructure","error":str(exc)}
    print("WORKFLOW_RESULT "+json.dumps(verdict),flush=True)
