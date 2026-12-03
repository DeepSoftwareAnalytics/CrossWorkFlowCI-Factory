"""Select bounded, commit-addressed source evidence for CI difficulty reviews."""
import base64
import hashlib
import json
import re
import subprocess
from pathlib import Path

from difficulty import TESTFILE
from patch_size import CODE, effective_lines
from replay import save
from scan_workflow_runs import AccessDenied, request, reserve_request

HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")
TEST_HINT = re.compile(r"[\w./-]+\.(?:test|spec)\.[\w]+|\b[\w./-]*\btest_[\w]+\.py|\b[\w]+(?:Tests?|Spec)\b|\b[\w./-]+_test\.go")
FILE_LINE_HINTS = (
    re.compile(r"([\w./-]+\.[A-Za-z0-9]{1,6}):(\d+)(?::\d+)?\b"),
    re.compile(r'File "([^"\n]+)", line (\d+)\b'),
)


def prioritize_diff(diff, diagnostic, limit=65000):
    if len(diff) <= limit:
        return diff
    blocks = []
    current_path = None
    current_lines = []
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            if current_lines:
                blocks.append((current_path or "", "\n".join(current_lines)))
            current_path = line.partition(" b/")[2]
            current_lines = [line]
        else:
            current_lines.append(line)
    if current_lines:
        blocks.append((current_path or "", "\n".join(current_lines)))
    terms = set(re.findall(r"\b[A-Za-z_]\w{4,}\b", diagnostic))
    def rank(item):
        path, text = item
        tokens = set(re.findall(r"\b[A-Za-z_]\w{4,}\b", text))
        mentioned = bool(path and (path in diagnostic or Path(path).name in diagnostic))
        is_code = bool(CODE.search(path))
        is_test = bool(TESTFILE.search(path))
        return (not mentioned, not is_code, is_test, -len(terms & tokens), path)
    blocks.sort(key=rank)
    reordered = "\n".join(text for _, text in blocks) + "\n"
    return reordered[:limit].rsplit("\n", 1)[0]


def priority(changed):
    production = {path: count for path, count in changed.items() if not TESTFILE.search(path)}
    return effective_lines(production) >= 20 and sum(effective_lines({p: n}) > 0 for p, n in production.items()) >= 2


def diff_files(diff):
    # Archived GitHub compare patches have a diff --git header and then hunks.
    files = {}
    current = None
    for line in diff.splitlines():
        if line.startswith("diff --git "):
            name = line.partition(" b/")[2]
            current = files.setdefault(name, []) if name else None
        elif current is not None:
            current.append(line)
    return files


def _git(repo, *args):
    return subprocess.run(["git", "--git-dir", str(repo), *args], capture_output=True, check=True,
                          timeout=30).stdout


def fetch(endpoint):
    reserve_request(endpoint)
    return request(endpoint)[0]


class Sources:
    def __init__(self, repository, repo, cache):
        self.repository = repository
        self.repo = repo
        self.cache = cache
        self.trees = {}
        self.remote_deferred = False

    def fetch_optional(self, endpoint):
        if self.remote_deferred:
            return None
        try:
            return fetch(endpoint)
        except (AccessDenied, RuntimeError) as exc:
            if not isinstance(exc, AccessDenied) and "backoff" not in str(exc).lower():
                raise
            self.remote_deferred = True
            return None

    def complete_diff(self, wrong, right, folder):
        path = folder / "full-compare.diff.json"
        if path.is_file():
            return json.loads(path.read_bytes())
        data = None
        if self.repo.is_dir():
            try:
                data = _git(self.repo, "diff", "--no-ext-diff", "--no-color", wrong, right)
            except subprocess.CalledProcessError:
                pass
        if data is None:
            endpoint = f"repos/{self.repository}/compare/{wrong}...{right}"
            reserve_request(endpoint)
            data = request(endpoint, diff=True)[0]
        text = data.decode(errors="replace")
        if text and not text.startswith("diff --git "):
            raise ValueError("Invalid full compare response")
        save(path, text)
        return text

    def tree(self, sha):
        if sha not in self.trees:
            self.trees[sha] = self._tree(sha)
        return self.trees[sha]

    def _tree(self, sha):
        if self.repo.is_dir():
            try:
                listing = _git(self.repo, "ls-tree", "-rz", sha)
            except subprocess.CalledProcessError:
                pass
            else:
                result = {}
                for record in listing.split(b"\0"):
                    if record:
                        header, path = record.split(b"\t", 1)
                        mode, kind, blob = header.split()
                        if kind == b"blob" and mode.startswith(b"100"):
                            result[path.decode(errors="surrogateescape")] = blob.decode()
                return result
        path = self.cache / "trees" / (sha + ".json")
        if path.is_file():
            return json.loads(path.read_bytes())
        reply = self.fetch_optional(f"repos/{self.repository}/git/trees/{sha}?recursive=1")
        if reply is None:
            return {}
        result = {entry["path"]: entry["sha"] for entry in reply["tree"]
                  if entry["type"] == "blob" and entry["mode"].startswith("100") and entry.get("size", 0) <= 1024*1024}
        # A truncated inventory can supply positive evidence but never proves a test absent.
        save(path, result)
        return result

    def blob(self, oid):
        path = self.cache / "blobs" / (oid + ".json")
        if path.is_file():
            data = base64.b64decode(json.loads(path.read_bytes()), validate=True)
        else:
            data = None
            if self.repo.is_dir():
                try:
                    if int(_git(self.repo, "cat-file", "-s", oid)) > 1024*1024:
                        return ""
                    data = _git(self.repo, "cat-file", "blob", oid)
                except subprocess.CalledProcessError:
                    pass
            if data is None:
                reply = self.fetch_optional(f"repos/{self.repository}/git/blobs/{oid}")
                if reply is None:
                    return ""
                if reply["encoding"] != "base64" or reply["sha"] != oid:
                    raise ValueError("Source blob identity mismatch")
                data = base64.b64decode("".join(reply["content"].split()), validate=True)
        if hashlib.sha1(b"blob " + str(len(data)).encode() + b"\0" + data).hexdigest() != oid:
            raise ValueError("Source blob checksum mismatch")
        if not path.is_file():
            save(path, base64.b64encode(data).decode())
        return data.decode(errors="replace")


def contexts(row, source, files, diagnostic):
    trees = {side: source.tree(row[side]) for side in ("wrong", "right")}
    line_anchors = {}
    for pattern in FILE_LINE_HINTS:
        for raw_path, raw_line in pattern.findall(diagnostic):
            ln = max(0, int(raw_line) - 1)
            clean = raw_path.lstrip("./")
            base_name = clean.rsplit("/", 1)[-1]
            matches = [p for p in trees["wrong"]
                       if p == clean or clean.endswith("/" + p) or p.endswith("/" + clean)
                       or ("/" not in clean and Path(p).name == base_name)]
            if len(matches) == 1:
                anchors = line_anchors.setdefault(matches[0], [])
                if ln not in anchors:
                    anchors.append(ln)
    hints = list(dict.fromkeys(TEST_HINT.findall(diagnostic)))
    selected = list(line_anchors)[:4]
    for hint in hints:
        name = hint.rsplit("/", 1)[-1]
        matches = [p for p in trees["wrong"]
                   if (p == hint or p.endswith("/" + hint) or ("/" not in hint and Path(p).stem == name))]
        if len(matches) == 1 and matches[0] not in selected:
            selected.append(matches[0])
            if len(selected) >= 5:
                break
    terms = set(re.findall(r"\b[A-Za-z_]\w{5,}\b", diagnostic))
    terms -= {"AssertionError", "Exception", "failed", "expected", "Undefined", "Failure"}
    # Include an unchanged component named by a stack frame, even outside the diff.
    identifiers = {Path(p).name for p in re.findall(r"[\w./-]+", diagnostic) if CODE.search(p)}
    mentioned = [p for p in trees["wrong"] if Path(p).name in identifiers]
    counts = {}
    for path in mentioned:
        counts[Path(path).name] = counts.get(Path(path).name, 0) + 1
    selected.extend(p for p in mentioned if counts[Path(p).name] == 1 and p not in selected)
    changed = [p for p in files if CODE.search(p)]
    def relevance(path):
        tokens = set(re.findall(r"\b[A-Za-z_]\w{5,}\b", "\n".join(files[path])))
        return (Path(path).name not in diagnostic, -len(terms & tokens), bool(TESTFILE.search(path)))
    changed.sort(key=relevance)
    selected.extend(p for p in changed if p not in selected)
    result = []
    for path in selected[:10]:
        hunks = [m for line in files.get(path, []) if (m := HUNK.match(line))]
        for index, side in enumerate(("wrong", "right"), 1):
            oid = trees[side].get(path)
            if not oid:
                continue
            lines = source.blob(oid).splitlines()
            if not lines:
                continue
            positions = [*line_anchors.get(path, []), *(max(0, int(h[index])-1) for h in hunks)]
            hits = [(len(terms.intersection(re.findall(r"\b[A-Za-z_]\w{5,}\b", line))), n)
                    for n, line in enumerate(lines)]
            score, n = max(hits, key=lambda hit: hit[0])
            if score and n not in positions:
                positions.insert(len(line_anchors.get(path, [])), n)
            centers = []
            for pos in positions or [0]:
                if pos<len(lines) and all(abs(pos-prev)>=40 for prev in centers):
                    centers.append(pos)
                if len(centers)==2:
                    break
            width = 48 if len(centers)==2 else 88
            # Spend half the window on each end of the causal path. Preserve
            # original line numbers, including when a very long source line is omitted.
            for pos in centers:
                start = max(0, min(len(lines)-width, pos-width//2))
                stop = min(start+width, len(lines))
                budget = 5200 // len(centers)
                lo = hi = pos
                if len(lines[pos])>budget:
                    continue
                budget -= len(lines[pos])
                while lo>start or hi+1<stop:
                    take_left = lo>start and (hi+1==stop or pos-lo<=hi-pos)
                    cost = len(lines[lo-1 if take_left else hi+1])+1
                    if cost>budget:
                        break
                    budget -= cost
                    if take_left:
                        lo -= 1
                    else:
                        hi += 1
                result.append(dict(side=side, commit=row[side], path=path, blob=oid, first_line=lo+1,
                                   lines=lines[lo:hi+1]))
    return result


def followup_contexts(row, source, queries, existing, changed_paths=()):
    """Retrieve bounded commit-addressed source windows for missing intermediate hops."""
    trees = {side: source.tree(row[side]) for side in ("wrong", "right")}
    if not any(trees.values()):
        return []
    covered = {(item["side"], item["path"], item.get("first_line", 1)) for item in existing}
    changed_dirs = {str(Path(p).parent) for p in changed_paths if "/" in p}
    added = []
    blobs_fetched = 0
    for raw_q in (queries or [])[:4]:
        if not isinstance(raw_q, str) or not raw_q.strip() or blobs_fetched >= 6:
            continue
        q = raw_q.strip()
        target_line = None
        if ":" in q and q.rsplit(":", 1)[1].isdecimal():
            q, ln_s = q.rsplit(":", 1)
            target_line = max(0, int(ln_s) - 1)
        clean = q.lstrip("./")
        candidates = [p for p in (trees["wrong"] or trees["right"])
                      if p == clean or p.endswith("/" + clean) or Path(p).name == clean or Path(p).stem == clean]
        symbol = clean if not candidates and re.fullmatch(r"[A-Za-z_]\w{3,}", clean) else None
        if symbol:
            pool = [p for p in (trees["wrong"] or trees["right"])
                    if CODE.search(p) and not TESTFILE.search(p)
                    and (not changed_dirs or any(p.startswith(d + "/") for d in changed_dirs))]
            if len(pool) < 6:
                pool = [p for p in (trees["wrong"] or trees["right"]) if CODE.search(p) and not TESTFILE.search(p)]
            for p in pool[:12]:
                oid = trees["wrong"].get(p) or trees["right"].get(p)
                if not oid:
                    continue
                blobs_fetched += 1
                text = source.blob(oid)
                if symbol in text:
                    candidates.append(p)
                    if len(candidates) >= 2 or blobs_fetched >= 6:
                        break
        for path in candidates[:2]:
            for side in ("wrong", "right"):
                oid = trees[side].get(path)
                if not oid:
                    continue
                lines = source.blob(oid).splitlines()
                blobs_fetched += 1
                if not lines:
                    continue
                pos = target_line if target_line is not None and target_line < len(lines) else 0
                if target_line is None and symbol:
                    pos = next((idx for idx, l in enumerate(lines) if symbol in l), 0)
                width = 80
                start = max(0, min(len(lines) - width, pos - width // 2))
                stop = min(start + width, len(lines))
                first_line = start + 1
                if (side, path, first_line) in covered:
                    continue
                covered.add((side, path, first_line))
                added.append(dict(side=side, commit=row[side], path=path, blob=oid,
                                  first_line=first_line, lines=lines[start:stop]))
    return added
