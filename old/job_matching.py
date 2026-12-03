"""Match a renamed Actions check by its executable definition and matrix cell."""
import hashlib
import itertools
import json
import math
import re


def unique(items):
    items = list(items)
    return items[0] if len(items) == 1 else None


def fingerprint(workflow, job):
    body = {key: value for key, value in job.items() if key != "name"}
    body["steps"] = [{k: v for k, v in step.items() if k != "name"} for step in job["steps"]]
    context = {k: workflow[k] for k in ("env", "defaults", "permissions", "concurrency") if k in workflow}
    return hashlib.sha256(json.dumps([context, body], sort_keys=True).encode()).hexdigest()


def matrix_cells(job):
    matrix = job.get("strategy", {}).get("matrix", {})
    if not isinstance(matrix, dict):
        return []
    axes = {k: v for k, v in matrix.items() if k not in ("include", "exclude")}
    if any(not isinstance(v, list) or any(not isinstance(x, str) or "${{" in x for x in v) for v in axes.values()):
        return []
    if any(not isinstance(matrix.get(k, []), list) for k in ("include", "exclude")):
        return []
    if any(not isinstance(row, dict) for row in matrix.get("exclude", [])) or math.prod(map(len, axes.values())) > 256:
        return []
    original = []
    for vals in itertools.product(*axes.values()):
        cell = dict(zip(axes, vals))
        if not any(all(cell.get(k) == v for k, v in row.items()) for row in matrix.get("exclude", [])):
            original.append(cell)
        if len(original) > 256:
            return []
    cells = [dict(c) for c in original] if axes else []
    for row in matrix.get("include", []):
        if not isinstance(row, dict) or any(not isinstance(v, str) or "${{" in v for v in row.values()):
            return []
        targets = [i for i, c in enumerate(original) if axes and all(k not in c or c[k] == v for k, v in row.items())]
        if targets:
            for i in targets:
                cells[i].update(row)
        else:
            cells.append(dict(row))
    return cells if matrix else [{}]


def render(text, cell):
    return re.sub(r"\$\{\{\s*matrix\.([\w-]+)\s*\}\}", lambda m: cell.get(m[1], m[0]), text)


def descriptors(workflow):
    rows = []
    for key, job in workflow.get("jobs", {}).items():
        if not isinstance(job, dict) or not job.get("steps"):
            continue
        digest = fingerprint(workflow, job)
        for cell in matrix_cells(job):
            name = render(job.get("name", key), cell)
            if cell and "name" not in job:
                name += " (" + ", ".join(cell.values()) + ")"
            steps = []
            for step in job["steps"]:
                default = str(step.get("run", step.get("uses", ""))).strip().splitlines()
                steps.append(render(step.get("name", "Run " + (default[0] if default else "")), cell))
            if "${{" not in name:
                labels = [name]
                if cell and "name" in job and "${{" not in job["name"]:
                    labels.append(name + " (" + ", ".join(cell.values()) + ")")
                rows.append(dict(key=key, name=name, labels=labels, steps=steps, digest=digest, cell=cell))
    return rows


def corresponding(descriptions, proof):
    matches = [d for d in descriptions if (d["digest"], d["cell"]) == (proof["digest"], proof["cell"])]
    # A stable YAML job ID distinguishes parallel jobs with identical commands.
    same_key = [d for d in matches if d["key"] in proof["keys"]]
    return unique(same_key or matches)


def pair_failed_job(old, failed_steps, success_jobs, definitions):
    def succeeded(job, step):
        check = unique(s for s in job["steps"] if s["name"] == step)
        return check is not None and check["conclusion"] == "success"

    if any(sum(s["name"] == name for s in old["steps"]) != 1 for name in failed_steps):
        return None
    exact = unique(j for j in success_jobs if j["name"] == old["name"])
    if exact and all(succeeded(exact, s) for s in failed_steps):
        return dict(name=old["name"], steps=failed_steps, wrong_job=old["id"], right_job=exact["id"])
    pair = definitions()
    if not pair:
        return None
    before, after = pair
    initial = unique(d for d in before if old["name"] in d["labels"])
    if not initial or any(initial["steps"].count(s) != 1 for s in failed_steps):
        return None
    proof = dict(digest=initial["digest"], cell=initial["cell"], keys=[initial["key"]],
                 positions=[initial["steps"].index(s) for s in failed_steps])
    final = corresponding(after, proof)
    if not final or (final["key"] != initial["key"] and corresponding(before, dict(proof, keys=[])) != initial):
        return None
    if final["key"] != initial["key"] and (any(d["key"] == initial["key"] for d in after)
                                          or any(d["key"] == final["key"] for d in before)):
        return None
    right = unique(j for j in success_jobs if j["name"] in final["labels"])
    if right and unique(d for d in after if right["name"] in d["labels"]) != final:
        return None
    mapped = [final["steps"][i] for i in proof["positions"]]
    if not right or any(final["steps"].count(s) != 1 or not succeeded(right, s) for s in mapped):
        return None
    proof["keys"] = list(dict.fromkeys([initial["key"], final["key"]]))
    return dict(name=old["name"], right_name=right["name"], steps=failed_steps, right_steps=mapped,
                wrong_job=old["id"], right_job=right["id"], rename_proof=proof)


def replay_target(target, descriptions, actual_jobs):
    proof = target.get("rename_proof")
    if not proof:
        return target
    desc = corresponding(descriptions, proof)
    if not desc:
        return None
    actual = unique(j for j in actual_jobs if j["name"] in desc["labels"])
    if not actual or unique(d for d in descriptions if actual["name"] in d["labels"]) != desc:
        return None
    steps = [desc["steps"][i] for i in proof["positions"]]
    if any(desc["steps"].count(s) != 1 for s in steps):
        return None
    return dict(target, name=actual["name"], steps=steps)
