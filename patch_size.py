"""Count handwritten lines from the per-file patch summary."""
import ast
from collections import defaultdict
import os
import re

MIN_EFFECTIVE_LINES = 8
EXTRA_GENERATED = re.compile(r"(?:^|/)(?:zz_generated[^/]*|[^/]+\.g\.cs|[^/]+\.pb\.go|[^/]+(?:_pb2|_pb2_grpc)\.py)$", re.I)


def collected_before_change(repository, wrong, right, prior_pairs):
    return repository.casefold() + "@" + wrong + ".." + right in prior_pairs


def line_minimum(repository, wrong, right, prior_pairs):
    return 3 if collected_before_change(repository, wrong, right, prior_pairs) else MIN_EFFECTIVE_LINES


def effective_lines(changed):
    return sum(count for path, count in changed.items() if not EXTRA_GENERATED.search(path))

CODE = re.compile(r"\.(pyi?|pyx|rs|go|java|kt|scala|php|rb|[cm]?[jt]sx?|cs|[ch](?:pp|xx)?|cc|swift|sql|sh|cmake|proto|vue|r|exs?)$",re.I)
GENERATED = re.compile(r"(?:^|/)(?:vendor|dist|node_modules|snapshots?|__snapshots__|fixtures?|testdata|generated|migrations)/|\.gen\.|\.pb\.go$|\.snap$",re.I)
MEANING = re.compile(r"[a-zA-Z_]{3,}")
SKIP = re.compile(r"^\+[^+].*(?:continue-on-error:\s*true|pytest\.mark\.skip\b|\bt\.Skip\(|#\[ignore\]|@Disabled\b|\|\| true\s*$)",re.M)


HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+\d+(?:,(\d+))? @@")


def header_path(line):
    # GNU diff can append a tab and a timestamp. Git can C-quote path bytes.
    path = line[4:].partition("\t")[0]
    if path.startswith('"') and path.endswith('"'):
        if path.isascii():
            return os.fsdecode(ast.literal_eval("b" + path))
        return ast.literal_eval(path)
    return path


def patch_summary(text):
    bodies = defaultdict(list)
    lines = text.splitlines()
    file = None
    remaining = 0
    for i, line in enumerate(lines):
        if line.startswith("diff --git "):
            # The GitHub compare API supplies hunks without --- / +++ headers.
            file = line.partition(" b/")[2]
            remaining = 0
        elif remaining == 0 and line.startswith("--- ") and i + 1 < len(lines) and lines[i + 1].startswith("+++ "):
            old = header_path(line)
            new = header_path(lines[i + 1])
            if (old.startswith("a/") or old == "/dev/null") and (new.startswith("b/") or new == "/dev/null"):
                old, new = old.removeprefix("a/"), new.removeprefix("b/")
            file = old if new == "/dev/null" else new
        elif line.startswith("@@ "):
            hunk = HUNK.match(line)
            if hunk:
                remaining = sum(int(n) if n is not None else 1 for n in hunk.groups())
        elif remaining and line.startswith(" "):
            remaining -= 2
        elif remaining and line.startswith(("+", "-")):
            remaining -= 1
            if file and CODE.search(file) and not GENERATED.search(file):
                s = line[1:].strip()
                if MEANING.search(s) and not s.startswith(("# ", "//", "* ", "/*", "import ", "from ")):
                    bodies[file].append(line)
    # Pure moves, formatting changes and reordered lines do not constitute complexity.
    changed={}
    for f,lines in bodies.items():
        plus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("+")}
        minus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("-")}
        if plus ^ minus:
            changed[f]=len(plus ^ minus)
    return changed


def patch_line_ceiling(changed, files=None):
    """Allow for lines omitted from GitHub's per-file patch excerpts."""
    total = effective_lines(changed)
    for entry in files or ():
        path = entry["filename"]
        if not CODE.search(path) or GENERATED.search(path) or EXTRA_GENERATED.search(path):
            continue
        if "additions" not in entry or "deletions" not in entry:
            return None
        visible = sum(line.startswith(("+", "-")) for line in (entry.get("patch") or "").splitlines())
        total += max(0, entry["additions"] + entry["deletions"] - visible)
    return total
