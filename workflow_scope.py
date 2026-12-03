"""Freeze the historical CI scope before any adapter runs. No remote requests."""
from datetime import date, timedelta
from fnmatch import fnmatchcase
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
import time

import yaml

import workflow_plan
from replay import save
from workflow_yaml import load_workflow

SIDES = ("wrong", "right")
SCHEMA = 1
# Hash the implementation loaded by this worker once. A still-running worker
# must not stamp its old decisions with a newer implementation's on-disk hash.
SCOPE_IMPLEMENTATION = hashlib.sha256(Path(__file__).read_bytes() + Path(workflow_plan.__file__).read_bytes()).hexdigest()


def digest(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def cached_context(cache, candidate, wf, side):
    """Bind cached run metadata to the exact repository, SHA, workflow and run id."""
    repo, sha, path = candidate["repository"], candidate[side], wf["workflow"]
    run = wf.get(side+"_run", "").rstrip("/").split("/")[-1]
    if not run.isdecimal():
        return None
    def matched(row, evidence):
        if (str(row.get("id")) != run or row.get("head_sha") != sha or row.get("path") != path
                or ((row.get("repository") or {}).get("full_name") or "").casefold() != repo.casefold()
                or row.get("event") not in ("push","pull_request") or not row.get("head_branch")):
            return None
        return dict(event=row["event"], head_branch=row["head_branch"], run_id=run, workflow=path,
                    base_branches=sorted({pr["base"]["ref"] for pr in row.get("pull_requests", [])
                                          if pr.get("base",{}).get("ref")}), evidence=evidence)

    attached = matched(wf.get(side+"_context", {}), wf[side+"_run"])
    if attached:
        return attached
    endpoint = f"repos/{repo}/actions/runs/{run}"
    endpoints = [endpoint]
    archive = Path(candidate.get("patch", "")).parent.name
    wid = archive.rsplit("_", 1)[-1]
    jobs = wf.get("fault_jobs" if side == "wrong" else "repair_jobs", [])
    dates = [step["started_at"][:10] for job in jobs for step in job.get("steps", [])
             if step.get("started_at")]
    if dates and wid.isdecimal():
        # The discovery worker queries overlapping seven-day windows. Reopen its local pages.
        day = date.fromisoformat(min(dates))
        for offset in range(-8, 2):
            start = day + timedelta(days=offset)
            end = start + timedelta(days=6)
            url = f"repos/{repo}/actions/workflows/{wid}/runs?status=completed&created={start}..{end}"
            endpoints.extend(f"{url}&per_page=100&page={page}" for page in range(1, 5))
    for url in endpoints:
        artifact = cache / (digest(url.encode()) + ".json")
        if not artifact.is_file():
            continue
        payload = json.loads(artifact.read_bytes())
        for row in payload.get("workflow_runs", [payload]):
            context = matched(row,str(artifact))
            if context:
                return context
    return None


def allow_ref(patterns, refs):
    # A false answer is only valid for patterns evaluated faithfully. Complex patterns widen scope.
    if not patterns or not refs or not isinstance(patterns, list):
        return True
    if any(not isinstance(p, str) or not re.fullmatch(r"[\w./*-]+", p) for p in patterns):
        return True
    return any(fnmatchcase(ref, p) for ref in refs for p in patterns)


def ref_exclusion(wf, contexts):
    if not contexts or any(context is None for context in contexts):
        return None
    trigger = wf.get("on")
    if isinstance(trigger, str):
        trigger = {trigger: {}}
    if isinstance(trigger, list):
        trigger = dict.fromkeys(trigger, {})
    if not isinstance(trigger, dict):
        return None
    for event, options in trigger.items():
        options = options or {}
        if not isinstance(options, dict):
            return None
        if event == "push":
            if ("tags" in options or "tags-ignore" in options) and not (
                    "branches" in options or "branches-ignore" in options):
                # A known PR run is a branch episode. For a push, the archived
                # head_branch alone does not distinguish refs/heads from refs/tags.
                if any(c["event"] != "pull_request" for c in contexts):
                    return None
                continue
            if allow_ref(options.get("branches"), [c["head_branch"] for c in contexts]):
                return None
        elif event in ("pull_request", "pull_request_target"):
            # For a push with no recorded associated PR, its possible base is unknown.
            if any(not c["base_branches"] for c in contexts):
                return None
            if allow_ref(options.get("branches"), [b for c in contexts for b in c["base_branches"]]):
                return None
        elif event in ("merge_group", "workflow_run"):
            return None
    return "Triggers exclude the evidenced branch/PR context: " + ", ".join(
        sorted({c["event"]+" "+c["head_branch"] for c in contexts}))


def installation_hooks_are_packaging(composer):
    """Composer install may invoke arbitrary repository scripts, even in production mode."""
    for hook in ("pre-install-cmd", "post-install-cmd", "pre-autoload-dump", "post-autoload-dump",
                 "pre-operations-exec", "pre-package-install", "post-package-install"):
        commands = composer.get("scripts", {}).get(hook, [])
        if isinstance(commands, str):
            commands = [commands]
        for command in commands:
            if (command == r"Illuminate\Foundation\ComposerScripts::postAutoloadDump" or
                    re.fullmatch(r"@php artisan (?:package:discover|vendor:publish)(?: --[a-z0-9:=-]+)*", command)):
                continue
            return False
    return True


def production_packaging(recipe, read_blob):
    """Recognize OS setup and a production Composer install; unknown shell blocks retain the job."""
    text = recipe.decode(errors="strict").replace("\\\n", " ")
    known_instructions = {"FROM","MAINTAINER","ARG","ENV","WORKDIR","USER","COPY","LABEL",
                          "VOLUME","EXPOSE","ENTRYPOINT","CMD","STOPSIGNAL"}
    install = False
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        instruction, _, args = line.partition(" ")
        if instruction.upper() in known_instructions:
            continue
        if instruction.upper() != "RUN" or any(token in args for token in ("$(", "`", "<<", "\n")):
            return False
        for part in re.split(r"&&|[;|]", args):
            try:
                words = shlex.split(part)
            except ValueError:
                return False
            while words and re.fullmatch(r"[A-Z_]+=[a-zA-Z0-9_./-]+", words[0]):
                words.pop(0)
            if not words:
                continue
            if words[0] == "composer":
                if words[1:2] != ["install"]:
                    return False
                if "--no-scripts" not in words:
                    manifest = read_blob("composer.json")
                    if not manifest or not installation_hooks_are_packaging(json.loads(manifest)):
                        return False
                install = True
            elif words[0] == "php":
                # Upstream PEAR's installer used by official PHP packaging recipes.
                if (words[1:] != ["go-pear.phar"] or
                        "https://github.com/pear/pearweb_phars/raw/master/go-pear.phar" not in text):
                    return False
            elif words[0] not in {"apk","apt-get","mkdir","chmod","chown","ln","rm","sed","echo",
                                  "export","debconf-set-selections","curl","phpenmod","useradd","a2enmod",
                                  "a2ensite","a2enconf"}:
                return False
            elif words[0] == "sed" and "-i" not in words:
                return False
            elif words[0] in {"apk","apt-get"} and not set(words[1:]).intersection({"add","update","install"}):
                return False
            elif words[0] == "curl" and words[1:] != ["-L","-O","https://github.com/pear/pearweb_phars/raw/master/go-pear.phar"]:
                return False
    return install


def docker_publication(job, contexts, changed, read_blob):
    if not contexts or any(c is None or c.get("event") not in ("push", "pull_request") for c in contexts):
        return None
    if not changed or not all(
            p in {"phpstan-baseline.neon", "phpstan.neon", "phpstan.neon.dist"}
            or p.startswith(("app/", "src/", "tests/", "resources/lang/", "database/", "config/", "routes/"))
            and p.endswith((".php", ".java", ".go", ".rs", ".py"))
            for p in changed):
        return None
    publisher = None
    for step in job.get("steps", []):
        action = step.get("uses", "").split("@")[0]
        if step.get("if") in ("github.event_name == 'schedule'", "${{ github.event_name == 'schedule' }}"):
            continue
        if action in {"actions/checkout","docker/login-action","docker/metadata-action","docker/setup-buildx-action",
                      "docker/setup-qemu-action"} and "run" not in step:
            continue
        if action == "docker/build-push-action" and publisher is None and "run" not in step:
            publisher = step.get("with", {})
        else:
            return None
    push_mode = (publisher or {}).get("push")
    if not publisher or push_mode not in ("true", "${{ github.event_name != 'pull_request' }}"):
        return None
    if push_mode == "true" and any(c["event"] != "push" for c in contexts):
        return None
    path = publisher.get("file", "Dockerfile").removeprefix("./")
    if (publisher.get("context", ".") != "." or not re.fullmatch(r"[A-Za-z0-9_./-]+", path)
            or Path(path).is_absolute() or ".." in Path(path).parts):
        return None
    recipe = read_blob(path)
    if recipe and production_packaging(recipe, read_blob):
        composer = read_blob("composer.json")
        return (f"Observed push publishes production image; {path} ({digest(recipe)}) provisions runtime and dependencies. "
                f"Composer install hooks inspected at composer.json ({digest(composer) if composer else 'unused'}); no program check.")
    return None


def job_exclusion(job, contexts, changed, read_blob, wf=None):
    if job.get("continue-on-error") == "true":
        return "Historical job explicitly allows failure"
    publication = docker_publication(job, contexts, changed, read_blob)
    if publication:
        return publication
    steps = job.get("steps", [])
    if (steps and not job.get("uses") and not job.get("outputs") and
            any(workflow_plan.slack_report(wf or {},job,step) for step in steps) and
            all(workflow_plan.slack_report(wf or {},job,step) or
                set(step) <= {"uses","name","with"} and step.get("uses","").startswith("actions/checkout@")
                and set(step.get("with",{})) <= {"persist-credentials"} for step in steps)):
        return "Only sends a Slack webhook notification; no program check or exported result"
    if job.get("uses") or not steps or any("run" in s or "uses" not in s for s in steps):
        return None
    actions = [s["uses"].split("@")[0].lower() for s in steps]
    known = {"actions/checkout", "actions/deploy-pages", "actions/labeler", "actions/stale",
             "toshimaru/auto-author-assign", "actions/add-to-project", "crowdin/github-action",
             "apisec-inc/ethicalcheck-action", "github/codeql-action/upload-sarif",
             "git-town/action", "appleboy/ssh-action", "anthropics/claude-code-action",
             "mheap/github-action-required-labels"}
    if not job.get("outputs") and set(actions) <= known and set(actions) - {"actions/checkout"}:
        return "Only external metadata, publication or service reporting actions: " + ", ".join(actions)
    # An externally published CodeQL alert report for an interpreted language, with
    # no custom local commands, queries, database consumers or SARIF assertions.
    if (actions == ["actions/checkout", "github/codeql-action/init", "github/codeql-action/autobuild",
                    "github/codeql-action/analyze"] and job.get("permissions", {}).get("security-events") == "write"
            and set(steps[1].get("with", {})) == {"languages"} and not steps[2].get("with")
            and not steps[3].get("with") and not job.get("outputs")
            and set(steps[0].get("with",{})) <= {"persist-credentials","fetch-depth"}
            and all(set(s) <= {"uses","name","with"} for s in steps)):
        langs = steps[1]["with"]["languages"]
        if langs == "${{ matrix.language }}":
            langs = job.get("strategy", {}).get("matrix", {}).get("language", [])
        if isinstance(langs, str):
            langs = [langs]
        if (langs and set(langs) == {"javascript"} and changed
                and all(p in {"phpstan-baseline.neon", "phpstan.neon", "phpstan.neon.dist"} or
                        p.startswith(("app/", "tests/", "src/", "resources/lang/")) and p.endswith(".php") and "/views/" not in p.lower()
                        and not p.endswith(".blade.php") and "generat" not in p.lower()
                        and ("view" not in p.lower() or (
                            p.startswith("app/Http/Controllers/") and
                            (data := read_blob(p)) and data.lstrip().startswith(b"<?php")
                            and b"<?=" not in data and b"?>" not in data and b"<script" not in data.lower()))
                        for p in changed)):
            return "JavaScript-only CodeQL scan with hosted alerts; changes are backend PHP sources, tests or PHP static-analysis configuration/translation files"
    return None


def fault_job_ids(wf, historical):
    """An unknown historical name protects the entire workflow until admission resolves it."""
    jobs = wf.get("jobs", {})
    if historical is None:
        return set(jobs)
    if not historical:
        return set()
    labels = {}
    for name, job in jobs.items():
        try:
            for values in workflow_plan.expand(job.get("strategy", {}).get("matrix", {})):
                label = workflow_plan.resolve(job.get("name", name), values)
                options = [v for v in values.values() if v]
                for actual in {label, label+" ("+", ".join(options)+")" if options else label}:
                    labels.setdefault(actual,set()).add(name)
        except (workflow_plan.Unsupported, TypeError, AttributeError, KeyError):
            return set(jobs)
    if any(len(labels.get(label, [])) != 1 for label in historical):
        return set(jobs)
    return set().union(*(labels[label] for label in historical))


EXTERNAL_STEP_ACTIONS = (
    "docker/setup-qemu-action", "docker/setup-buildx-action", "docker/build-push-action",
    "docker/login-action", "aws-actions/", "google-github-actions/", "azure/",
    "appleboy/ssh-action", "pypa/gh-action-pypi-publish", "actions/configure-pages",
    "actions/upload-pages-artifact", "actions/deploy-pages", "github/codeql-action/",
    "returntocorp/semgrep-action", "zizmorcore/zizmor-action", "jpr5/sentinel",
    "vale-cli/vale-action", "tj-actions/changed-files", "oven-sh/setup-bun",
    "pre-commit/action", "git-town/action", "peter-evans/", "softprops/action-gh-release",
    "google/oss-fuzz/", "actions/dependency-review-action", "anthropics/claude-code-action",
    "mheap/github-action-required-labels", "codspeedhq/action", "docker/metadata-action",
)
AUX_WORKFLOW_NAME_RE = re.compile(
    r"(?:^|/)(?:deploy|release|publish|docker|codeql|semgrep|gitleaks|sentinel|zizmor|"
    r"benchmark|drift|citation|pr-title|pr-quality|code-review|claude[-_]?(?:code[-_]?)?review|"
    r"codspeed|cache-cleanup|unreleased|stale|label|scorecard|ci?fuzz|dependency-review)[\w.-]*\.ya?ml$",
    re.I,
)
HEAVY_OR_EXTERNAL_CMD_RE = re.compile(
    r"\b(?:playwright\s+install|git\s+clone\s+https?://|npm\s+publish|cargo\s+publish|"
    r"gh\s+(?:pr|issue|run|release|api)\b|semgrep\b|gitleaks\b|docker\s+push\b)",
    re.I,
)
LIVE_EXTERNAL_FETCH_RE = re.compile(
    r"\b(?:curl|wget)\b[^\n;|&]*https?://(?!(?:127\.0\.0\.1|localhost|0\.0\.0\.0|rustwasm\.github\.io/wasm-pack)\b)[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}",
    re.I,
)


def target_unrunnable_reason(wf, protected_ids):
    """Identify target failing jobs that inherently require non-Linux OS, GPU/custom containers, or live cloud access."""
    jobs = wf.get("jobs", {})
    if not isinstance(jobs, dict):
        return None
    for name in protected_ids:
        job = jobs.get(name)
        if not isinstance(job, dict):
            continue
        if "container" in job:
            return f"target failing job {name!r} requires a custom or GPU container"
        runs_on = str(job.get("runs-on", ""))
        if "${{" not in runs_on and runs_on and not re.fullmatch(r"ubuntu-(?:latest|\d{2}\.\d{2})", runs_on):
            return f"target failing job {name!r} requires non-Linux or specialized runner {runs_on!r}"
        try:
            variants = workflow_plan.expand(job.get("strategy", {}).get("matrix", {}))
            runners = [workflow_plan.resolve(job.get("runs-on", ""), v) for v in variants]
            if runners and not any(re.fullmatch(r"ubuntu-(?:latest|\d{2}\.\d{2})", r) for r in runners):
                return f"target failing job {name!r} has only non-Linux runners: {runners[0]!r}"
        except Exception:
            pass
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if any(uses.startswith(prefix) for prefix in ("aws-actions/", "google-github-actions/", "appleboy/ssh-action")):
                return f"target failing job {name!r} depends on external cloud/SSH action {uses}"
            cmd = step.get("run", "")
            if re.search(r"\bgit\s+clone\s+https?://", cmd):
                return f"target failing job {name!r} clones external remote repository at test time"
            if (step.get("continue-on-error") != "true" and not workflow_plan.slack_report(wf, job, step)
                    and LIVE_EXTERNAL_FETCH_RE.search(cmd)):
                return f"target failing job {name!r} fetches live external URL at runtime"
    return None


def auxiliary_exclusion_reason(path, wf):
    """Detect unrelated, external-interaction, or heavy-download auxiliary workflows."""
    if AUX_WORKFLOW_NAME_RE.search(path):
        return f"Auxiliary non-target workflow excluded by role ({Path(path).name})"
    trigger = wf.get("on", {})
    if isinstance(trigger, dict) and set(trigger) <= {"workflow_run", "schedule", "workflow_dispatch", "release"}:
        return "Auxiliary workflow only runs on external lifecycle/schedule triggers"
    for job in (wf.get("jobs") or {}).values():
        if not isinstance(job, dict):
            continue
        if "container" in job:
            return "Auxiliary workflow requires custom/GPU container"
        for step in job.get("steps", []):
            uses = step.get("uses", "")
            if any(uses.startswith(prefix) for prefix in EXTERNAL_STEP_ACTIONS):
                return f"Auxiliary workflow depends on external/heavy action {uses.split('@')[0]}"
            cmd = step.get("run", "")
            if HEAVY_OR_EXTERNAL_CMD_RE.search(cmd) or (not workflow_plan.slack_report(wf, job, step) and LIVE_EXTERNAL_FETCH_RE.search(cmd)):
                return "Auxiliary workflow invokes external network interaction or heavy browser download"
            step_dump = json.dumps(step)
            if "secrets." in step_dump and not workflow_plan.slack_report(wf, job, step):
                return "Auxiliary workflow requires repository secrets for external interaction"
    return None


def _unmapped_historical(wf, historical):
    if historical is None:
        return True
    if not historical:
        return False
    labels = {}
    for name, job in wf.get("jobs", {}).items():
        try:
            for values in workflow_plan.expand(job.get("strategy", {}).get("matrix", {})):
                label = workflow_plan.resolve(job.get("name", name), values)
                options = [v for v in values.values() if v]
                for actual in {label, label + " (" + ", ".join(options) + ")" if options else label}:
                    labels.setdefault(actual, set()).add(name)
        except (workflow_plan.Unsupported, TypeError, AttributeError, KeyError):
            return True
    return any(len(labels.get(label, [])) != 1 for label in historical)


def job_inventory(wf, historical, contexts, changed, read_blob, repository=None, path=None):
    inventory = {}
    protected_ids = fault_job_ids(wf, historical)
    protect_all_variants = _unmapped_historical(wf, historical)
    dependents = set()
    for job in wf.get("jobs", {}).values():
        needs = job.get("needs", [])
        dependents.update([needs] if isinstance(needs, str) else needs)
    for name, job in wf.get("jobs", {}).items():
        protect = name in protected_ids
        record = {"steps": [], "protected_historical_failure": protect}
        condition = str(job.get("if","")).strip()
        if condition.startswith("${{") and condition.endswith("}}"):
            condition = condition[3:-2].strip()
        repo_condition = re.fullmatch(r"github\.repository\s*(==|!=)\s*'([\w.-]+/[\w.-]+)'",condition)
        known_condition = None
        if repository and repo_condition:
            same = repository.casefold() == repo_condition[2].casefold()
            known_condition = same if repo_condition[1] == "==" else not same
            record["repository_condition"] = dict(expression=job["if"],repository=repository,value=known_condition)
        job_event_test = re.fullmatch(r"github\.event_name\s*(==|!=)\s*'([a-z_]+)'", condition)
        known_job_event = None
        if job_event_test and contexts and all(c and c.get("event") in {"push", "pull_request"} for c in contexts):
            events = {c["event"] for c in contexts}
            outcomes = {(e == job_event_test[2]) == (job_event_test[1] == "==") for e in events}
            if len(outcomes) == 1:
                known_job_event = outcomes.pop()
                record["job_event_condition"] = dict(expression=job["if"], events=sorted(events), value=known_job_event)
        for index, step in enumerate(job.get("steps", [])):
            entry = {"index": index, "name": step.get("name") or step.get("uses") or
                     ("Run "+str(step.get("run", "")).strip().split("\n")[0])}
            if workflow_plan.slack_report(wf,job,step) and not protect:
                entry["external_notification"] = True
            if "if" in step:
                entry["if"] = step["if"]
                event_expr = str(step["if"]).strip()
                if event_expr.startswith("${{") and event_expr.endswith("}}"):
                    event_expr = event_expr[3:-2].strip()
                test = re.fullmatch(r"github\.event_name\s*(==|!=)\s*'([a-z_]+)'",event_expr)
                # A scheduled rebuild is outside every evidenced PR/push episode.
                # Other distinctions (PR vs push) need the same workflow's run.
                if test and contexts and all(c and c.get("event") in {"push","pull_request"} for c in contexts):
                    events = {c["event"] for c in contexts if path and c.get("workflow") == path}
                    if test[2] == "schedule":
                        events = {c["event"] for c in contexts}
                    outcomes = {(e == test[2]) == (test[1] == "==") for e in events}
                    if len(outcomes) == 1:
                        entry["event_condition"] = dict(events=sorted(events),value=outcomes.pop())
            if "continue-on-error" in step:
                entry["continue_on_error"] = step["continue-on-error"]
            if "uses" in step:
                entry["uses"] = step["uses"]
            if "run" in step:
                raw = step["run"]
                entry["run_sha256"] = digest(raw.encode())
                # Ordinary single-command program checks are immutable across adapters.
                # Rich shell programs and environment setup also have ordered receipts,
                # but can require runner interpolation or offline install translation.
                if ("${{" not in raw and "\n" not in raw.strip() and
                        re.match(r"(?:npm (?:run|test|ci)\b|npx prettier\b|pnpm (?!install\b|audit\b)[a-z]"
                                 r"|python(?:3)? -m (?:pytest|unittest)\b|pytest\b|cargo (?:fmt|clippy|test)\b"
                                 r"|php artisan test\b|vendor/bin/phpunit\b|go (?:test|build|vet|run)\b|\./mvnw\s)", raw.strip())):
                    entry["exact_program_command"] = True
            record["steps"].append(entry)
        reason = None
        if not protect and name not in dependents:
            if known_condition is False:
                reason = "Historical upstream repository condition evaluates to false"
            elif known_job_event is False:
                reason = "Historical event condition on job evaluates to false"
            else:
                reason = job_exclusion(job, contexts, changed, read_blob, wf)
        record["disposition"] = "exclude" if reason else "retain"
        if reason:
            record["reason"] = reason
        try:
            variants = workflow_plan.expand(job.get("strategy", {}).get("matrix", {}))
        except (workflow_plan.Unsupported, TypeError, AttributeError, KeyError):
            variants = None
        record["matrix"] = []
        record["matrix_resolved"] = variants is not None
        for values in variants or []:
            try:
                runner = workflow_plan.resolve(job.get("runs-on"), values)
            except workflow_plan.Unsupported:
                runner = None
            variant_protect = protect
            if protect and not protect_all_variants and historical is not None:
                try:
                    v_label = workflow_plan.resolve(job.get("name", name), values)
                    v_opts = [v for v in values.values() if v]
                    v_cands = {v_label, v_label + " (" + ", ".join(v_opts) + ")" if v_opts else v_label}
                    variant_protect = bool(v_cands & set(historical))
                except workflow_plan.Unsupported:
                    variant_protect = True
            omit = (not variant_protect and name not in dependents and runner and
                    re.fullmatch(r"(?:windows|macos)-(?:latest|[\w.\-]+)", runner))
            pypy_omit = (not variant_protect and name not in dependents and
                         any(str(v).startswith("pypy") for v in values.values()))
            record["matrix"].append(dict(values=values, runner=runner,
                disposition="exclude" if reason or omit or pypy_omit else "retain",
                reason=reason or ("Non-Linux runner "+runner if omit else ("PyPy optional matrix variant" if pypy_omit else None))))
        if record["matrix"] and all(m["disposition"] == "exclude" for m in record["matrix"]):
            record.update(disposition="exclude",reason=reason or "All historical matrix variants require non-Linux runners")
        inventory[name] = record
    return inventory


def selected_source(content, inventory):
    """Feed only the prescribed job/matrix subset to the normal workflow translator."""
    wf = load_workflow(content)
    changed = False
    for name, record in inventory.items():
        if record["disposition"] == "exclude":
            del wf["jobs"][name]
            changed = True
        elif (record.get("repository_condition") or {}).get("value") is True:
            if wf["jobs"][name].get("if") != record["repository_condition"]["expression"]:
                raise ValueError("historical repository guard changed after scope review")
            wf["jobs"][name].pop("if")
            changed = True
        elif (record.get("job_event_condition") or {}).get("value") is True:
            if wf["jobs"][name].get("if") != record["job_event_condition"]["expression"]:
                raise ValueError("historical job event guard changed after scope review")
            wf["jobs"][name].pop("if")
            changed = True
        if record["disposition"] != "exclude":
            for entry in record["steps"]:
                if "event_condition" in entry:
                    step = wf["jobs"][name]["steps"][entry["index"]]
                    if step.get("if") != entry["if"]:
                        raise ValueError("historical event condition changed after scope review")
                    step["if"] = "true" if entry["event_condition"]["value"] else "false"
                    changed = True
        if record["disposition"] != "exclude" and any(m["disposition"] == "exclude" for m in record["matrix"]):
            wf["jobs"][name]["strategy"]["matrix"] = {"include": [
                m["values"] for m in record["matrix"] if m["disposition"] == "retain"]}
            changed = True
    return yaml.safe_dump(wf, sort_keys=False).encode() if changed else content


def load_or_build(dest, row, src, candidates, cache):
    # The source and image workers may both see a new tree during the same poll.
    import fcntl
    with (dest/"workflow-scope.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _load_or_build_locked(dest, row, src, candidates, cache)


def _load_or_build_locked(dest, row, src, candidates, cache):
    from harbor_intake import pair_key
    scope_path = dest/"workflow-scope.json"
    old = json.loads(scope_path.read_bytes()) if scope_path.is_file() else {}
    key = pair_key(row)
    prior = old if old.get("pair") == key else {}
    manual = prior.get("reviewed_exclusions", {}) if prior.get("schema") else prior.get("excluded", {})
    inputs = digest(encoded([key, src["trees"], sorted(src["workflows"]), manual,
                             [(wf.get("wrong_run"), wf.get("right_run"), wf.get("wrong_context"), wf.get("right_context"),
                               [(j.get("name"), j.get("conclusion")) for j in wf.get("fault_jobs", [])])
                              for c in candidates for wf in c.get("workflows", [])],
                             {"implementation": SCOPE_IMPLEMENTATION}]))
    if old.get("inputs") == inputs:
        if all(c is not None for cs in old["context"].values() for c in cs) or (
                time.time()-scope_path.stat().st_mtime < 3600):
            return old
    changed = subprocess.check_output(["git", "-C", str(dest/"source.git"), "diff",
        "--no-renames", "--name-only", "-z", row["wrong"], row["right"]]).decode().split("\0")
    changed = [p for p in changed if p]
    initially_required, implicit = workflow_plan.required_workflows(dest, src, changed, manual)
    context = {side:[cached_context(cache,c,wf,side) for c in candidates for wf in c["workflows"]]
               for side in SIDES}
    failures = {}
    for candidate in candidates:
        for wf in candidate["workflows"]:
            if wf.get("fault_jobs"):
                failures.setdefault(wf["workflow"],set()).update(
                    j["name"] for j in wf["fault_jobs"] if j["conclusion"] == "failure")
    records = {s:{} for s in SIDES}
    retained = set()
    exclusions = {}
    for side in SIDES:
        def read_blob(name):
            result = subprocess.run(["git","-C",str(dest/"source.git"),"show",row[side]+":"+name],
                                    capture_output=True,timeout=30)
            return result.stdout if not result.returncode else None

        for f in sorted((dest/side/".github/workflows").glob("*")):
            if f.suffix not in (".yml",".yaml"):
                continue
            path = ".github/workflows/"+f.name
            data = f.read_bytes()
            wf = load_workflow(data)
            protected = path in src["workflows"]
            hist_failures = None if path in changed else failures.get(path) if protected else set()
            jobs = job_inventory(wf, hist_failures, context[side], changed, read_blob, repository=row["repository"], path=path)
            if protected and hist_failures:
                for _pass in range(3):
                    dependents = set()
                    for jn_dep, jdef in (wf.get("jobs") or {}).items():
                        if jobs.get(jn_dep, {}).get("disposition") == "retain" and isinstance(jdef, dict):
                            nds = jdef.get("needs", [])
                            dependents.update([nds] if isinstance(nds, str) else nds)
                    changed_disp = False
                    for jname, rec in jobs.items():
                        if rec["disposition"] == "retain" and not rec["protected_historical_failure"] and jname not in dependents:
                            jdef = wf["jobs"].get(jname, {})
                            skip_sibling = None
                            if "container" in jdef:
                                skip_sibling = "Non-failing sibling job requires custom/GPU container"
                            else:
                                for stp in jdef.get("steps", []):
                                    u = stp.get("uses", "")
                                    if any(u.startswith(pfx) for pfx in EXTERNAL_STEP_ACTIONS):
                                        skip_sibling = f"Non-failing sibling job uses external/heavy action {u.split('@')[0]}"
                                        break
                                    if HEAVY_OR_EXTERNAL_CMD_RE.search(stp.get("run", "")):
                                        skip_sibling = "Non-failing sibling job requires external interaction or browser download"
                                        break
                            if not skip_sibling:
                                try:
                                    def _hf(n, s=side):
                                        r = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[s]+":"+n], capture_output=True, timeout=15)
                                        if r.returncode:
                                            raise workflow_plan.Unsupported("missing " + n)
                                        return r.stdout
                                    sub_wf = {**wf, "jobs": {jname: jdef}}
                                    sub_inv = {jname: rec}
                                    sub_blocked = []
                                    workflow_plan.plan_workflow(path, selected_source(yaml.safe_dump(sub_wf, sort_keys=False).encode(), sub_inv), _hf, blocked=sub_blocked)
                                    if sub_blocked:
                                        skip_sibling = "Non-failing sibling job skipped: " + sub_blocked[0]["reason"]
                                except workflow_plan.Unsupported as exc:
                                    skip_sibling = "Non-failing sibling job skipped: " + str(exc)[:160]
                                except Exception:
                                    pass
                            if skip_sibling:
                                rec["disposition"] = "exclude"
                                rec["reason"] = skip_sibling
                                for m in rec["matrix"]:
                                    m["disposition"] = "exclude"
                                    m["reason"] = skip_sibling
                                changed_disp = True
                    if not changed_disp:
                        break
            reason = implicit.get(side+"/"+path)
            if not protected and not reason and path not in changed:
                reason = ref_exclusion(wf, context[side]) or auxiliary_exclusion_reason(path, wf)
            if not protected and not reason and jobs and all(j["disposition"]=="exclude" for j in jobs.values()):
                reason = "; ".join(sorted({j["reason"] for j in jobs.values()}))
            if not protected and not reason and path not in changed:
                try:
                    def _hf_aux(n, s=side):
                        r = subprocess.run(["git", "-C", str(dest/"source.git"), "show", row[s]+":"+n], capture_output=True, timeout=15)
                        if r.returncode:
                            raise workflow_plan.Unsupported("missing " + n)
                        return r.stdout
                    aux_blocked = []
                    workflow_plan.plan_workflow(path, selected_source(data, jobs), _hf_aux, blocked=aux_blocked)
                    if aux_blocked:
                        reason = "Unrelated or unconvertible auxiliary workflow skipped: " + aux_blocked[0]["reason"]
                except Exception as exc:
                    reason = "Unrelated or unconvertible auxiliary workflow skipped: " + str(exc)[:160]
            if protected:
                reason = None
            if reason:
                exclusions[side+"/"+path] = reason
            elif path in initially_required:
                retained.add(path)
            records[side][path] = dict(sha256=digest(data), disposition="exclude" if reason else "retain",
                reason=reason or ("Archived failing workflow; required" if protected else "Potential program regression check"),
                jobs=jobs)
    retained.update(src["workflows"])
    scope = dict(schema=SCHEMA,pair=key,inputs=inputs,reviewed_exclusions=manual,context=context,
                 required=sorted(retained),excluded=exclusions,workflows=records)
    scope["fingerprint"] = digest(encoded(scope))
    frozen = dest/"workflow-scopes"/(scope["fingerprint"]+".json")
    if not frozen.exists():
        save(frozen, scope)
    save(scope_path,scope)
    return scope

def verify_translation(scope, plan, side, skipped=()):
    """Check a compiled plan against the independently enumerated original jobs and run steps."""
    required = set(scope["required"])
    actual = {(j["path"], j["job"], encoded(j["matrix"])): j for j in plan}
    if len(actual) != len(plan):
        raise ValueError("A workflow matrix variant was translated twice")
    for path in required:
        for name, job in scope["workflows"][side][path]["jobs"].items():
            if job["disposition"] == "exclude":
                continue
            if not job["matrix_resolved"]:
                raise ValueError(f"{path}/{name}: cannot verify coverage of dynamic matrix")
            for variant in job["matrix"]:
                if variant["disposition"] != "retain":
                    continue
                instance = (path, name, encoded(variant["values"]))
                row = actual.pop(instance, None)
                if instance in skipped:
                    continue
                if row is None:
                    raise ValueError(f"{path}/{name}: retained matrix row missing from execution plan")
                if len(row["steps"]) < len(job["steps"]):
                    raise ValueError(f"{path}/{name}: retained historical steps missing")
                for old in job["steps"]:
                    current = row["steps"][old["index"]]
                    if current["kind"] == "excluded":
                        if current.get("reason") == "external Slack notification with no exported result" and not old.get("external_notification"):
                            raise ValueError(f"{path}/{name}/{old['name']}: cannot omit a protected historical step")
                        if not current.get("reason") or ("run_sha256" in old and not old.get("external_notification") and "if" not in old and
                                old.get("continue_on_error") != "true"):
                            raise ValueError(f"{path}/{name}/{old['name']}: omitted required historical step")
                    elif "run_sha256" in old and current["kind"] != "run":
                        bootstrap = current.get("uses", "")
                        if not (current["kind"] == "tool" and current.get("tool") == "uv"
                                and re.fullmatch(r"pipx install uv(?:==\d+\.\d+\.\d+)?", bootstrap)
                                and old["run_sha256"] == digest(bootstrap.encode()) and current.get("version")):
                            raise ValueError(f"{path}/{name}/{old['name']}: historical command was not translated")
                    else:
                        if old.get("exact_program_command") and digest(current.get("command", "").encode()) != old["run_sha256"]:
                            raise ValueError(f"{path}/{name}/{old['name']}: historical program command was rewritten")
                        try:
                            label = workflow_plan.resolve(old["name"], variant["values"])
                        except workflow_plan.Unsupported:
                            continue
                        if label != current["name"]:
                            raise ValueError(f"{path}/{name}/{old['name']}: historical step order changed")
    if actual:
        raise ValueError(f"Unexpected matrix jobs in compiled plan: {len(actual)}")
