"""Discover versioned dependency inputs in the two immutable Git trees."""
import json
from pathlib import PurePosixPath
import subprocess

DEPENDENCY_FILES = {
    "go.mod", "go.sum", "go.work", "go.work.sum", "package-lock.json", "npm-shrinkwrap.json",
    "package.json", ".npmrc", "pnpm-lock.yaml", "pnpm-workspace.yaml", "yarn.lock",
    "Cargo.toml", "Cargo.lock", "uv.lock", "pyproject.toml", "composer.lock", "composer.json",
    "requirements.txt", "pom.xml", "gradle.lockfile",
}


def inventory(repository, sha):
    objects = subprocess.check_output(["git", "-C", str(repository), "ls-tree", "-rz", sha])
    files = {}
    native = set()
    for record in objects.split(b"\0"):
        if not record:
            continue
        header, name = record.split(b"\t", 1)
        mode, _, oid = header.decode().split()
        path = PurePosixPath(name.decode())
        is_req_txt = path.suffix == ".txt" and (
            path.name.startswith("requirements") or "requirements" in path.parts
        )
        if mode not in ("100644", "100755") or (path.name not in DEPENDENCY_FILES and not is_req_txt):
            continue
        files[str(path)] = oid
        if path.name in ("package-lock.json", "npm-shrinkwrap.json"):
            lock = json.loads(subprocess.check_output(["git", "-C", str(repository), "cat-file", "blob", oid]))
            # npm v1 locks store package names under dependencies, v2/v3 use paths.
            if ("canvas" in lock.get("dependencies", {}) or any(
                    p.endswith("/node_modules/canvas") or p == "node_modules/canvas"
                    for p in lock.get("packages", {}))):
                native.add("canvas")
    return {"files": files, "native": sorted(native)}


def directories(inputs, filenames):
    return sorted({str(PurePosixPath(name).parent) for name in inputs["files"]
                   if PurePosixPath(name).name in filenames})
