"""Count handwritten lines from the per-file patch summary."""
from collections import defaultdict
import re

MIN_EFFECTIVE_LINES = 3
EXTRA_GENERATED = re.compile(r"(?:^|/)(?:zz_generated[^/]*|[^/]+\.g\.cs|[^/]+\.pb\.go|[^/]+(?:_pb2|_pb2_grpc)\.py)$", re.I)


def effective_lines(changed):
    return sum(count for path, count in changed.items() if not EXTRA_GENERATED.search(path))

CODE = re.compile(r"\.(pyi?|pyx|rs|go|java|kt|scala|php|rb|[cm]?[jt]sx?|cs|[ch](?:pp|xx)?|cc|swift|sql|sh|cmake|proto|vue|r|exs?)$",re.I)
GENERATED = re.compile(r"(?:^|/)(?:vendor|dist|node_modules|snapshots?|__snapshots__|fixtures?|testdata|generated|migrations)/|\.gen\.|\.pb\.go$|\.snap$",re.I)
MEANING = re.compile(r"[a-zA-Z_]{3,}")
SKIP = re.compile(r"^\+[^+].*(?:continue-on-error:\s*true|pytest\.mark\.skip\b|\bt\.Skip\(|#\[ignore\]|@Disabled\b|\|\| true\s*$)",re.M)


def patch_summary(text):
    bodies=defaultdict(list)
    file=None
    for line in text.splitlines():
        if line.startswith("diff --git "):
            _,_,name=line.partition(" b/")
            file=name if CODE.search(name) and not GENERATED.search(name) else None
        elif file and line.startswith(("+","-")) and not line.startswith(("+++","---")):
            s=line[1:].strip()
            if MEANING.search(s) and not s.startswith(("# ","//","* ","/*","import ","from ")):
                bodies[file].append(line)
    # Pure moves, formatting changes and reordered lines do not constitute complexity.
    changed={}
    for f,lines in bodies.items():
        plus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("+")}
        minus={re.sub(r"\s+","",s[1:]) for s in lines if s.startswith("-")}
        if plus ^ minus:
            changed[f]=len(plus ^ minus)
    return changed
