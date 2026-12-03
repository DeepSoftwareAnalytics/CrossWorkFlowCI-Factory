"""Keep a self-contained evidence bundle for each admitted repair pair."""
import base64
import gzip
import hashlib
import json
import shutil
from pathlib import Path

from replay import SOURCE, api, save


def freeze(task,folder):
    dest=folder/"evidence"
    receipt=dest/"index.json"
    if receipt.exists():
        return
    dest.mkdir(parents=True,exist_ok=True)
    old=SOURCE/task["evidence"] if task.get("evidence") else None
    repo=task["repository"]
    log=Path(task["original_log"]) if task.get("original_log") else old/"failed-job.log.gz"
    shutil.copyfile(log,dest/"historical-failure.log.gz")
    wf=task["workflows"][0]
    verified={}
    for side in ("wrong","right"):
        if old:
            name="fault.yml" if side=="wrong" else "repair.yml"
            data=(old/name).read_bytes()
        else:
            cfg=api(f"repos/{repo}/contents/{wf['workflow']}?ref={task[side]}")
            data=base64.b64decode(cfg["content"])
            if hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()!=cfg["sha"]:
                raise ValueError("workflow Git blob mismatch")
        (dest/f"historical-{side}.yml").write_bytes(data)
        run_id=wf[side+"_run"].split("/")[-1]
        meta=api(f"repos/{repo}/actions/runs/{run_id}")
        if meta["head_sha"]!=task[side] or meta["path"]!=wf["workflow"] or meta["repository"]["full_name"].lower()!=repo.lower():
            raise ValueError("historical run identity mismatch")
        attempt=wf.get(side+"_attempt",meta["run_attempt"])
        hist=api(f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}")
        if hist["conclusion"]!=("failure" if side=="wrong" else "success"):
            raise ValueError("historical attempt has another outcome")
        verified[side]=dict(run=hist["html_url"],attempt=attempt,sha=meta["head_sha"],workflow_id=meta["workflow_id"])
        save(dest/f"historical-{side}-run.json",hist)
    if old:
        patch=(old/"developer.diff").read_bytes()
    else:
        patch=api(f"repos/{repo}/compare/{task['wrong']}...{task['right']}",raw=True,
                  accept="application/vnd.github.diff")
    if not patch.startswith(b"diff --git "):
        raise ValueError("incomplete developer diff")
    (dest/"developer.diff").write_bytes(patch)
    save(receipt,dict(repository=repo,wrong=task["wrong"],right=task["right"],history=verified,
                      patch_sha256=hashlib.sha256(patch).hexdigest(),
                      original_log_sha256=hashlib.sha256(gzip.decompress(log.read_bytes())).hexdigest()))
