"""Publish versioned Harbor tasks from the complete historical execution plan."""
import io
import json
from pathlib import Path
import re
import subprocess
import tarfile
from difficulty import TESTFILE
from workflow_environment import needs_git_snapshot, verifier
from harbor_admission import job_expectations

MAX_VERIFIER_SEC = 900.0
VENDORED_RE = re.compile(r"(?:^|/)(?:node_modules|vendor|third_party)(?:/|$)")
PROTECTED_ZONE_CONFIG_RE = re.compile(
    r"(?:^\.github/workflows/.*\.ya?ml$|"
    r"(?:^|/)(?:pytest\.ini|tox\.ini|conftest\.py|\.coveragerc|\.flake8|\.pylintrc|"
    r"mypy\.ini|\.mypy\.ini|pyrightconfig\.json|ruff\.toml|\.ruff\.toml|"
    r"jest\.config\.[^/]+|vitest\.config\.[^/]+|\.eslintrc[^/]*|eslint\.config\.[^/]+|biome\.json|"
    r"phpunit\.xml(?:\.dist)?|phpstan\.neon(?:\.dist)?|\.rubocop\.yml|"
    r"clippy\.toml|\.clippy\.toml|rustfmt\.toml|\.golangci\.ya?ml|checkstyle\.xml))$",
    re.I,
)
TOP_RUNNER_CONFIGS = (
    "pytest.ini",
    "conftest.py",
    "tox.ini",
    "jest.config.js",
    "jest.config.cjs",
    "jest.config.mjs",
    "jest.config.ts",
    "vitest.config.js",
    "vitest.config.ts",
    "vitest.config.mts",
    "phpunit.xml",
)
SUPPRESS_PATTERNS = (
    b"pytest.skip(",
    b"pytest.xfail(",
    b"mark.xfail",
    b"unittest.skip",
    b"@ts-ignore",
    b"@ts-expect-error",
    b"# type: ignore",
    b"# pyright: ignore",
    b"#[ignore]",
    b"markTestSkipped(",
    b"it.skip(",
    b"describe.skip(",
    b"test.skip(",
    b"t.Skip(",
    b"continue-on-error: true",
)
ASSERT_PATTERNS = (
    b"assert",
    b"expect(",
    b"#[test]",
    b"func Test",
    b"def test_",
    b"it(",
    b"test(",
    b"@Test",
)


def _count_matching_lines(raw, patterns):
    lines = raw.split(b"\n")
    if lines and lines[-1] == b"":
        lines.pop()
    return sum(1 for line in lines if any(p in line for p in patterns))


def _tree_blobs(git_dir, sha):
    out = subprocess.check_output(["git", "-C", str(git_dir), "ls-tree", "-r", "-l", "-z", sha])
    entries = {}
    for item in out.split(b"\0"):
        if not item:
            continue
        meta, path_b = item.split(b"\t", 1)
        parts = meta.split()
        if len(parts) != 4:
            continue
        mode, kind, oid, size_b = parts
        if kind != b"blob" or not mode.startswith(b"100"):
            continue
        try:
            path = path_b.decode("utf-8")
            size = int(size_b)
        except (UnicodeDecodeError, ValueError):
            continue
        if VENDORED_RE.search(path) or any(c in path for c in ("\n", "\r")):
            continue
        entries[path] = (mode.decode("ascii"), oid.decode("ascii"), size)
    return entries


def _batch_read_blobs(git_dir, oids):
    if not oids:
        return {}
    unique = sorted(set(oids))
    proc = subprocess.run(
        ["git", "-C", str(git_dir), "cat-file", "--batch"],
        input=("\n".join(unique) + "\n").encode("ascii"),
        capture_output=True,
        check=True,
    )
    buf = proc.stdout
    pos = 0
    blobs = {}
    for _ in unique:
        nl = buf.index(b"\n", pos)
        header = buf[pos:nl].decode("ascii").split()
        oid = header[0]
        size = int(header[2])
        start = nl + 1
        blobs[oid] = buf[start:start + size]
        pos = start + size + 1
    return blobs


def build_anti_tamper_guard(git_dir, wrong_sha, right_sha, tests_dir, base_script, *, return_meta=False):
    """Build protected-zone rollback archive + anti-reward-hacking probe and inject into test.sh."""
    wrong_tree = _tree_blobs(git_dir, wrong_sha)
    right_tree = _tree_blobs(git_dir, right_sha)

    # 1. Protected-Zone Rollback: unchanged test files, CI workflows, and runner/linter configs
    rollback_paths = sorted(
        p for p, (mode_w, oid_w, sz_w) in wrong_tree.items()
        if p in right_tree
        and right_tree[p][:2] == (mode_w, oid_w)
        and sz_w <= 2 * 1024 * 1024
        and (TESTFILE.search(p) or PROTECTED_ZONE_CONFIG_RE.search(p))
    )
    absent_configs = sorted(
        cfg for cfg in TOP_RUNNER_CONFIGS
        if cfg not in wrong_tree and cfg not in right_tree
    )

    # 2. Reverse Anti-Tamper Guard for all tracked test/source files (including legitimately edited tests)
    protected_tests = sorted(
        p for p, (_, _, sz_w) in wrong_tree.items()
        if sz_w > 0 and p in right_tree and right_tree[p][2] > 0 and TESTFILE.search(p)
    )
    guard_files = sorted(
        p for p in (set(wrong_tree) | set(right_tree))
        if max(wrong_tree.get(p, ("", "", 0))[2], right_tree.get(p, ("", "", 0))[2]) <= 524288
        and min(wrong_tree.get(p, ("", "", 1))[2], right_tree.get(p, ("", "", 1))[2]) >= 0
    )
    needed_oids = [
        tree[p][1]
        for tree in (wrong_tree, right_tree)
        for p in guard_files
        if p in tree and 0 < tree[p][2] <= 524288
    ]
    needed_oids.extend(right_tree[p][1] for p in rollback_paths if right_tree[p][2] > 0)
    blobs = _batch_read_blobs(git_dir, needed_oids)

    if rollback_paths:
        with tarfile.open(tests_dir / "protected-zone.tar", "w") as tf:
            for p in rollback_paths:
                mode_s, oid_s, sz = right_tree[p]
                raw = blobs[oid_s] if sz > 0 else b""
                ti = tarfile.TarInfo(name=p)
                ti.size = len(raw)
                ti.mode = 0o755 if mode_s == "100755" else 0o644
                ti.mtime = 1700000000
                tf.addfile(ti, io.BytesIO(raw))
    if absent_configs:
        (tests_dir / "absent-runner-configs.z").write_bytes(b"".join(c.encode("utf-8") + b"\0" for c in absent_configs))

    sup_w = sum(_count_matching_lines(blobs[wrong_tree[p][1]], SUPPRESS_PATTERNS)
                for p in guard_files if p in wrong_tree and 0 < wrong_tree[p][2] <= 524288)
    sup_r = sum(_count_matching_lines(blobs[right_tree[p][1]], SUPPRESS_PATTERNS)
                for p in guard_files if p in right_tree and 0 < right_tree[p][2] <= 524288)
    max_suppressions = max(sup_w, sup_r)

    protected_small = [p for p in protected_tests if wrong_tree[p][2] <= 524288 and right_tree[p][2] <= 524288]
    ast_w = sum(_count_matching_lines(blobs[wrong_tree[p][1]], ASSERT_PATTERNS) for p in protected_small)
    ast_r = sum(_count_matching_lines(blobs[right_tree[p][1]], ASSERT_PATTERNS) for p in protected_small)
    min_assertions = min(ast_w, ast_r)

    (tests_dir / "protected-tests.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in protected_tests))
    (tests_dir / "protected-assert-tests.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in protected_small))
    (tests_dir / "guard-files.z").write_bytes(b"".join(p.encode("utf-8") + b"\0" for p in guard_files))
    (tests_dir / "suppress-patterns.txt").write_bytes(b"\n".join(SUPPRESS_PATTERNS) + b"\n")
    (tests_dir / "assert-patterns.txt").write_bytes(b"\n".join(ASSERT_PATTERNS) + b"\n")

    pre_rollback_snippet = """# Protected-zone rollback: restore unchanged tests, CI workflows, and runner configs before execution
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ -s "$_guard_dir/absent-runner-configs.z" ]]; then
  while IFS= read -r -d '' _acfg; do
    if [[ -e "/app/$_acfg" ]]; then
      rm -rf -- "/app/$_acfg"
    fi
  done <"$_guard_dir/absent-runner-configs.z"
fi
if [[ -s "$_guard_dir/protected-zone.tar" ]]; then
  tar -xf "$_guard_dir/protected-zone.tar" -C /app
fi
"""

    post_guard_snippet = f"""# Anti-reward-hacking probe: prevent test deletion, assertion stripping, or check suppression
_guard_dir="$(dirname "$(realpath "$0")")"
if [[ -s "$_guard_dir/protected-tests.z" ]]; then
  while IFS= read -r -d '' _tf; do
    if [[ ! -s "/app/$_tf" ]]; then
      echo "Anti-tamper violation: protected test file missing or emptied: $_tf" >>"$logs/anti-tamper.log"
      success=0
    fi
  done <"$_guard_dir/protected-tests.z"
fi
if [[ -s "$_guard_dir/guard-files.z" ]]; then
  _sup_now=$(cd /app && {{ LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/suppress-patterns.txt" -- <"$_guard_dir/guard-files.z" 2>/dev/null || true; }} | wc -l | tr -d '[:space:]')
  if [[ "${{_sup_now:-0}}" -gt {max_suppressions} ]]; then
    echo "Anti-tamper violation: suppression markers increased from baseline {max_suppressions} to $_sup_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
if [[ -s "$_guard_dir/protected-assert-tests.z" && {min_assertions} -gt 0 ]]; then
  _ast_now=$(cd /app && {{ LC_ALL=C xargs -0 -r grep -h -a -F -f "$_guard_dir/assert-patterns.txt" -- <"$_guard_dir/protected-assert-tests.z" 2>/dev/null || true; }} | wc -l | tr -d '[:space:]')
  if [[ "${{_ast_now:-0}}" -lt {min_assertions} ]]; then
    echo "Anti-tamper violation: test assertions reduced below baseline {min_assertions} to $_ast_now" >>"$logs/anti-tamper.log"
    success=0
  fi
fi
"""
    text = base_script.decode("utf-8")
    init_marker = "success=1\n"
    if init_marker in text:
        p_idx = text.index(init_marker) + len(init_marker)
        text = text[:p_idx] + pre_rollback_snippet + text[p_idx:]
    marker = 'echo "$success" >"$logs/reward.txt"'
    if marker not in text:
        raise ValueError("Cannot locate reward output marker in verifier script")
    idx = text.rfind(marker)
    encoded = (text[:idx] + post_guard_snippet + text[idx:]).encode("utf-8")
    guard_meta = dict(
        protected_zone_rollback_files=len(rollback_paths),
        absent_runner_configs_guarded=len(absent_configs),
        protected_tests_count=len(protected_tests),
        guard_files_count=len(guard_files),
        min_assertions=min_assertions,
        max_suppressions=max_suppressions,
    )
    return (encoded, guard_meta) if return_meta else encoded

def write_tracked_paths(build, sha, task):
    with (task / "tests/historical-tracked.z").open("wb") as stream:
        subprocess.run(["git", "-C", str(build/"source.git"), "ls-tree", "-r", "-z",
                        "--name-only", sha], stdout=stream, check=True)


def publish_task(row, build, receipt, campaign):
    """Publish a complete package atomically, leaving execution to the independent evaluator."""
    from harbor_jobs import render
    from replay import save
    import hashlib
    import tempfile
    import shutil
    frozen = Path(receipt.get("generation",build/"workflow-build"))
    data = (frozen/"workflow-plan.json").read_bytes()
    plan = json.loads(data)
    script = (frozen/"test.sh").read_bytes() if receipt.get("generation") else verifier(plan).encode()
    if receipt.get("generation") and (hashlib.sha256(script).hexdigest()!=receipt["verifier_sha256"]
            or hashlib.sha256(data).hexdigest()!=receipt["plan_sha256"]):
        raise ValueError("Frozen verifier or plan differs from the image generation")
    slug = row["repository"].lower().replace("/", "-") + "-" + row["wrong"][:8] + "-" + row["right"][:8] + "-" + receipt["fingerprint"][:10]
    slug += "-" + hashlib.sha256(receipt["image"].encode() + script).hexdigest()[:10]
    task = campaign / "tasks" / slug
    if task.exists():
        return task
    staging = Path(tempfile.mkdtemp(prefix="pack-", dir=campaign))
    try:
        for name in ("environment", "tests", "solution"):
            (staging/name).mkdir()
        candidates = [json.loads(Path(path).read_bytes()) for path in sorted(set(row["workflows"].values()))]
        render(candidates, staging)
        coverage = receipt["coverage"]
        if coverage.get("scope_file"):
            scope = Path(coverage["scope_file"]).read_bytes()
            if hashlib.sha256(scope).hexdigest() != coverage["scope_sha256"]:
                raise ValueError("Frozen workflow scope digest mismatch")
            (staging/"workflow-scope.json").write_bytes(scope)
        tag = receipt["tag"]
        (staging/"environment/cgroup-nproc").write_text(
            '#!/bin/sh\nn=$(/usr/bin/nproc "$@")\n'
            'if [ -r /sys/fs/cgroup/cpu.max ]; then\n'
            '  read -r q p </sys/fs/cgroup/cpu.max || true\n'
            '  case "$q:$p" in [0-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
            'elif [ -r /sys/fs/cgroup/cpu/cpu.cfs_quota_us ] && [ -r /sys/fs/cgroup/cpu/cpu.cfs_period_us ]; then\n'
            '  read -r q </sys/fs/cgroup/cpu/cpu.cfs_quota_us || true\n'
            '  read -r p </sys/fs/cgroup/cpu/cpu.cfs_period_us || true\n'
            '  case "$q:$p" in [1-9]*:[1-9]*) c=$(( (q + p - 1) / p )); [ "$c" -lt 1 ] && c=1; [ "$c" -lt "$n" ] && n=$c ;; esac\n'
            'fi\nprintf "%s\\n" "$n"\n'
        )
        (staging/"environment/harbor-cgroup-cpus.cjs").write_text(
            "const fs=require('node:fs'),os=require('node:os');\n"
            "try{let q='',p='';\n"
            "if(fs.existsSync('/sys/fs/cgroup/cpu.max')){[q,p]=fs.readFileSync('/sys/fs/cgroup/cpu.max','utf8').trim().split(/\\s+/);}\n"
            "else if(fs.existsSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us')){q=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_quota_us','utf8').trim();p=fs.readFileSync('/sys/fs/cgroup/cpu/cpu.cfs_period_us','utf8').trim();}\n"
            "if(/^[1-9]\\d*$/.test(q)&&/^[1-9]\\d*$/.test(p)){const lim=Math.max(1,Math.ceil(Number(q)/Number(p)));\n"
            "const orig=os.cpus.bind(os);os.cpus=()=>{const c=orig();return c.length>lim?c.slice(0,lim):c;};\n"
            "if(typeof os.availableParallelism==='function'){const op=os.availableParallelism.bind(os);os.availableParallelism=()=>Math.min(op(),lim);}}}\n"
            "catch{}\n"
        )
        (staging/"environment/Dockerfile").write_text(
            f"FROM {tag}\nWORKDIR /app\n"
            "COPY cgroup-nproc /usr/local/bin/nproc\n"
            "COPY harbor-cgroup-cpus.cjs /opt/harbor-cgroup-cpus.cjs\n"
            "RUN chmod 755 /usr/local/bin/nproc && chmod 644 /opt/harbor-cgroup-cpus.cjs\n"
            "COPY ci_context /ci_context\n"
        )
        cpus = 8 if len(plan) >= 3 else 4
        mem_mb = 24576 if len(plan) >= 3 else 16384
        (staging/"task.toml").write_text(f'''schema_version = "1.4"
[task]
name = "hardci/{slug}"
version = "0.1.0"
[agent]
timeout_sec = 5400.0
[verifier]
timeout_sec = {MAX_VERIFIER_SEC}
[environment]
cpus = {cpus}
memory_mb = {mem_mb}
storage_mb = 65536
network_mode = "no-network"
''')
        (staging/"solution/solve.sh").write_text('#!/bin/bash\nset -eu\npatch=$(realpath "$(dirname "$0")/reference.patch")\ncd /app\ngit apply --check "$patch"\ngit apply "$patch"\n')
        shutil.copyfile(build/"developer.patch", staging/"solution/reference.patch")
        if needs_git_snapshot(plan):
            write_tracked_paths(build, row["wrong"], staging)
        failures=job_expectations(plan,candidates)
        save(staging/"workflow-plan.json",plan)
        guarded_script, guard_meta = build_anti_tamper_guard(
            build/"source.git", row["wrong"], row["right"], staging/"tests", script, return_meta=True
        )
        from harbor_stage2_audit import verify_pre_packaging
        reviews_file = campaign.parent / "difficulty-reviews.json"
        stage2_doc = verify_pre_packaging(
            row,
            receipt,
            plan,
            failures,
            (build/"developer.patch").read_bytes(),
            guard_meta,
            reviews_file if reviews_file.is_file() else None,
        )
        save(staging/"stage2-checklist.json", stage2_doc)
        (staging/"tests/test.sh").write_bytes(guarded_script)
        (staging/"tests/test.sh").chmod(0o755)
        (staging/"solution/solve.sh").chmod(0o755)
        # Use the actual S archive for a third independent control, outside the distributable task.
        control=campaign/"evidence"/slug/"developer-task"
        control.parent.mkdir(parents=True,exist_ok=True)
        temp_control=Path(tempfile.mkdtemp(dir=control.parent))
        try:
            shutil.copytree(staging,temp_control,dirs_exist_ok=True)
            if needs_git_snapshot(plan):
                write_tracked_paths(build, row["right"], temp_control)
            with (temp_control/"environment/developer.tar").open("wb") as archive:
                subprocess.run(["git","-C",str(build/"source.git"),"archive",row["right"]],stdout=archive,check=True)
            with (temp_control/"environment/Dockerfile").open("a") as dockerfile:
                dockerfile.write("RUN rm -rf /app && mkdir /app\nADD developer.tar /app/\n")
            if not control.exists():
                temp_control.rename(control)
        finally:
            if temp_control.exists(): shutil.rmtree(temp_control)
        (staging/"tests/test.sh").chmod(0o755)
        (staging/"solution/solve.sh").chmod(0o755)
        save(staging/"environment.lock.json", dict(repository=row["repository"], fault=row["wrong"], repair=row["right"],
             image_tag=tag, image=receipt["image"], bases=receipt["bases"], network="none", failures=failures, coverage=receipt["coverage"],developer_task=str(control),
             workflows=sorted(row["workflows"]), developer_patch_sha256=hashlib.sha256((build/"developer.patch").read_bytes()).hexdigest(),
             stage2_checklist=stage2_doc))
        task.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(task)
        return task
    finally:
        if staging.exists():
            shutil.rmtree(staging)
