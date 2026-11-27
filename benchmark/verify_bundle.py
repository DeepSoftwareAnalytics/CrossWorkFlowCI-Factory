"""Verify offline inputs, recorded repeats, and every published reference patch."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile

from replay import ROOT, PLATFORM_IMAGE, NAMES


def read(path):
    return json.loads(path.read_text())


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify():
    env = read(ROOT / "environment.json")
    manifest = ROOT / "runtime-sha256.json"
    assert digest(manifest) == env["input_manifest_sha256"], "runtime manifest changed"
    actual = subprocess.check_output(["docker","image","inspect",PLATFORM_IMAGE,"--format","{{.Id}}"],text=True).strip()
    assert actual == env["docker_image_id"], "Docker image mismatch"
    archive = env["image_archive"]
    assert digest(ROOT / archive["file"]) == archive["sha256"], "archived Docker image changed"
    inputs = read(manifest)
    for name, expected in inputs.items():
        path = ROOT / "runtime" / name
        observed = "link:" + os.readlink(path) if path.is_symlink() else digest(path)
        assert expected == observed, f"runtime mismatch: {name}"
    print(f"Verified {len(inputs)} runtime inputs and the pinned image", flush=True)
    directories = sorted((ROOT / "tasks").iterdir())
    for task in directories:
        problem, evidence = read(task / "problem.json"), read(task / "evidence.json")
        source = ROOT / "sources" / problem["repo"].replace("/", "__")
        patch = task / "reference.patch"
        assert digest(patch) == evidence["patch_sha256"], f"{task.name}: patch checksum"
        with tempfile.TemporaryDirectory() as scratch:
            subprocess.run(["git","init","-q","--bare",scratch],check=True)
            objenv = os.environ | {"GIT_ALTERNATE_OBJECT_DIRECTORIES":str(source / "objects")}
            def git(*args):
                return subprocess.check_output(["git","-C",scratch,*args],env=objenv,text=True).strip()
            git("read-tree", problem["fault_commit"])
            git("apply","--cached","--whitespace=nowarn",str(patch))
            assert git("write-tree") == evidence["tree"], f"{task.name}: reference tree mismatch"
        scored = ROOT / "reference-scores" / task.name
        assert read(scored / "exit.json")["code"] == 0, f"{task.name}: reference score"
        assert digest(scored / "submitted.patch") == evidence["patch_sha256"]
        scored_rows = read(scored / "results.json")
        assert {r["workflow"] for r in scored_rows} == set(evidence["runner_steps"])
        for row in scored_rows:
            assert row["outcome"] == "success" and row["matched"], f"{task.name}: gold patch failed"
            log = scored / f"bad-{row['workflow']}-1.log"
            raw = json.loads(log.read_text().splitlines()[-1].removeprefix("WORKFLOW_RESULT "))
            assert raw["outcome"] == "success", str(log)
        directory = ROOT / "calibration" / task.name
        for workflow in evidence["runner_steps"]:
            for state, phase in (("bad","before"), ("fix","after")):
                expected = evidence["workflow_runs"][phase][NAMES[workflow]]["verdict"].lower()
                signatures = set()
                for trial in (1,2,3):
                    stem = directory / f"{state}-{workflow}-{trial}"
                    row = read(stem.with_suffix(".json"))
                    log = stem.with_suffix(".log").read_text()
                    final = json.loads(log.splitlines()[-1].removeprefix("WORKFLOW_RESULT "))
                    assert row["task"] == task.name and row["revision"] == state and row["trial"] == trial
                    assert row["workflow"] == workflow and row["matched"]
                    assert row["outcome"] == final["outcome"] == expected, str(stem)
                    signatures.add((final["outcome"],final.get("step"),tuple(final.get("hooks",[]))))
                assert len(signatures) == 1, f"{task.name}: inconsistent failure signature"
    print(f"Verified {len(directories)} published task trees with calibration logs and end-to-end reference patch scores")


if __name__ == "__main__":
    verify()
