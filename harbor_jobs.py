"""Archive one workflow attempt completely and render all its jobs in a Harbor task."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from replay import save


def attempt_jobs(repo, run_id, attempt, fetch):
    endpoint = f"repos/{repo}/actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100"
    first = fetch(endpoint)
    rows = list(first["jobs"])
    for page in range(2, (first["total_count"] + 99) // 100 + 1):
        rows.extend(fetch(f"{endpoint}&page={page}")["jobs"])
    ids = {row["id"] for row in rows}
    if (len(ids) != len(rows) or len(ids) != first["total_count"] or
            any(row["run_id"] != run_id or row.get("run_attempt", attempt) != attempt for row in rows)):
        raise ValueError(f"Incomplete or mixed job inventory for {repo} run {run_id} attempt {attempt}")
    return rows


def archived_jobs(dest, repo, rows, fetch, previous=None):
    result = []
    for row in rows:
        item = {key: row.get(key) for key in ("id", "name", "conclusion", "status", "html_url", "steps")}
        if row["conclusion"] == "timed_out":
            item["replay_exclusion"] = "historical_timeout"
        if row["conclusion"] == "failure":
            path = dest / "job-logs" / f"{row['id']}.log.gz"
            if path.is_file():
                raw = gzip.decompress(path.read_bytes())
            else:
                if previous and previous[0] == row["id"] and previous[1].is_file():
                    raw = gzip.decompress(previous[1].read_bytes())
                else:
                    raw = fetch(f"repos/{repo}/actions/jobs/{row['id']}/logs", raw=True)
                if not raw.strip():
                    raise ValueError(f"Empty log for job {row['id']}")
                path.parent.mkdir(parents=True, exist_ok=True)
                with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
                    try:
                        tmp.write(gzip.compress(raw, mtime=0))
                        tmp.flush()
                        os.replace(tmp.name, path)
                    finally:
                        Path(tmp.name).unlink(missing_ok=True)
            if not raw.strip():
                raise ValueError(f"Empty archive for job {row['id']}")
            item.update(log=str(path.resolve()), log_sha256=hashlib.sha256(raw).hexdigest())
        result.append(item)
    return result


def populate(path, fetch):
    task = json.loads(path.read_bytes())
    old = (task["target_job"]["wrong_job"], Path(task["original_log"])) if task.get("original_log") else None
    for wf in task["workflows"]:
        for side, key in (("wrong", "fault_jobs"), ("right", "repair_jobs")):
            run_id = int(wf[side + "_run"].rstrip("/").split("/")[-1])
            rows = attempt_jobs(task["repository"], run_id, wf[side + "_attempt"], fetch)
            wf[key] = archived_jobs(path.parent, task["repository"], rows, fetch, old)
        if not any(j["conclusion"] == "failure" for j in wf["fault_jobs"]):
            raise ValueError(f"No failed job for {wf['workflow']}")
    save(path, task)
    return task


def render(tasks, output):
    from jinja2 import Environment, StrictUndefined
    identity = {(t["repository"], t["wrong"], t["right"]) for t in tasks}
    if len(identity) != 1:
        raise ValueError("A task must describe one repository and one commit pair")
    rows = {}
    logs = {}
    for task in tasks:
        for wf in task["workflows"]:
            for job in wf["fault_jobs"]:
                row = dict(id=job["id"], name=job["name"], workflow_path=wf["workflow"],
                           conclusion=job["conclusion"])
                if job["id"] in rows and rows[job["id"]] != row:
                    raise ValueError(f"Conflicting job {job['id']}")
                rows[job["id"]] = row
                if job["conclusion"] == "failure":
                    raw = gzip.decompress(Path(job["log"]).read_bytes())
                    if hashlib.sha256(raw).hexdigest() != job["log_sha256"]:
                        raise ValueError(f"Corrupt log for job {job['id']}")
                    logs[job["id"]] = raw
    if not logs:
        raise ValueError("No archived failed jobs")
    context = output / "environment" / "ci_context" / "logs"
    context.mkdir(parents=True, exist_ok=True)
    for job_id, raw in logs.items():
        (context / f"{job_id}.log").write_bytes(raw)
    template = Path(__file__).parent / "templates/harbor/instruction.md.j2"
    engine = Environment(undefined=StrictUndefined, keep_trailing_newline=True)
    prompt = engine.from_string(template.read_text()).render(repository=tasks[0]["repository"],
                 jobs=sorted(rows.values(), key=lambda j: (j["workflow_path"], j["id"])))
    (output / "instruction.md").write_text(prompt)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("candidate", nargs="+", type=Path)
    parser.add_argument("--task-dir", type=Path, required=True)
    args = parser.parse_args()
    import replay
    from scan_workflow_runs import reserve_request
    from campaign import cached
    from harvest import api
    replay.before_api_request = reserve_request
    def fetch(endpoint, raw=False):
        return api(endpoint, raw=True) if raw else cached(endpoint, lambda: api(endpoint))
    render([populate(path, fetch) for path in args.candidate], args.task_dir)
