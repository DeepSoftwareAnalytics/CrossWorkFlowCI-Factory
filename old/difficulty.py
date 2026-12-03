"""Attach conservatively evidenced difficulty labels to newly discovered repairs."""
import re
from pathlib import Path

# Paired concepts must occur in changed implementation lines. A test or
# diagnostic must also refer to a relevant mechanism. Unresolved cases stay open.
CONSTRAINTS=[
    ("并发与资源生命周期",r"lock|mutex|semaphore|atomic",r"cancel|release|shutdown|retry|timeout"),
    ("数值与时间语义",r"timezone|tzinfo|datetime|timestamp",r"fold|localiz|offset|ambiguous|nonexistent|utc"),
    ("跨后端数组语义",r"broadcast|shape|reshape|dtype",r"mask|null|scalar|axis|dimension|chunk"),
    ("类型系统与静态分析",r"infer|narrow|subtyp|generi[cs]|templ[a-z]*type",r"union|bound|variance|intersect|constraint|scope"),
    ("网络与流式协议",r"stream|socket|frame|decoder|encoder",r"flush|partial|truncat|chunk|buffer|eof|backpressure"),
    ("查询与数据模型",r"join|subquery|predicate|query.?plan",r"alias|aggregate|filter|project|nullable|bind"),
    ("事务与快照",r"commit|transaction|snapshot",r"rollback|conflict|isolation|visibility|recover"),
    ("编译器与代码生成",r"parser|token|syntax|astnode|bytecode",r"precedence|scope|bind|dispatch|annotation|lookahead"),
    ("序列化与存储格式",r"serializ|deserializ|marshal|parquet|encoding",r"schema|layout|endianness|metadata|nested|nullable"),
    ("构建与依赖解析",r"resolver|dependenc|lockfile",r"constraint|transitive|marker|override|workspace"),
]
TESTFILE=re.compile(r"(?:^|/)(?:tests?|specs?|__tests__)/|(?:_test|\.test|\.spec|Test)\.[\w]+$|(?:^|/)test_")
BRANCH = re.compile(r"\b(?:if|match|case|while)\b")
FROM_IMPORT = re.compile(r"from\s+([.\w]+)\s+import\s+(\w+)\s*(?:#.*)?$")
GENERIC = {"expected", "assertionerror", "runtimeerror", "typeerror", "valueerror", "exception",
           "assertion", "failed", "failure", "undefined", "function", "nullpointerexception"}


def assess(t):
    from replay import SOURCE
    patch_path=Path(t["patch"]) if t.get("patch") else (SOURCE/t["evidence"]/"developer.diff" if t.get("evidence") else None)
    patch=patch_path.read_text(errors="replace") if patch_path and patch_path.exists() else ""
    if not t.get("suppression_review"):
        marker=r"pytest\.mark\.(?:xfail|skip)|pytest\.skip\(|type:\s*ignore|pyright:\s*ignore|@ts-(?:expect-error|ignore)|markTestSkipped\(|@Disabled\b"
        relevant=[]
        for chunk in re.split(r"(?m)^diff --git ",patch)[1:]:
            path=chunk.splitlines()[0].partition(" b/")[2]
            before={s[1:].strip() for s in chunk.splitlines() if s.startswith("-")}
            added=[s[1:].strip() for s in chunk.splitlines() if s.startswith("+") and not s.startswith("+++")]
            if any(s not in before and re.search(marker,s,re.I) for s in added):
                relevant.append(path)
        if relevant:
            return dict(t,level="suppression_review_required",suppression_paths=relevant)
    if t.get("level")=="reviewed" or not patch:
        return t
    impl={};tests=[];current=None
    imports = {}
    for line in patch.splitlines():
        if line.startswith("diff --git "):
            current=line.partition(" b/")[2]
            continue
        if current in t.get("changed", {}) and line.startswith((" ", "+", "-")):
            binding = FROM_IMPORT.fullmatch(line[1:].strip())
            if binding and not binding[1].startswith("."):
                imports.setdefault(current, set()).add(binding.groups())
        if current in t.get("changed",{}) and line.startswith(("+","-")) and not line.startswith(("+++","---")):
            s=line[1:].strip()
            if not s or s.startswith(("//","#","/*","*","import ","from ","use ")):
                continue
            if TESTFILE.search(current):
                tests.append(s)
            else:
                impl.setdefault(current,[]).append(s)
    diagnostics=" ".join(s for group in t["signatures"] for s in group)
    ids = {word for word in re.findall(r"\b[A-Za-z_]\w{6,}\b", diagnostics) if word.lower() not in GENERIC}
    def matches(lines):
        return sorted(ids.intersection(re.findall(r"\b[A-Za-z_]\w*\b", "\n".join(lines))), key=lambda s: (-len(s), s))

    has_assertion = any(re.search(r"\b(?:assert\w*|expect\w*|require\.\w+|t\.Fatal\w*)\b", s, re.I) for s in tests)
    test_anchors = matches(tests) if has_assertion else []
    implementation_anchors = {path: matches(lines) for path, lines in impl.items()}
    for cat,left,right in CONSTRAINTS:
        if not re.search(left+"|"+right, diagnostics, re.I):
            continue
        for path,lines in impl.items():
            if not (test_anchors or implementation_anchors[path]) or not any(BRANCH.search(s) for s in lines):
                continue
            l=next((s for s in lines if re.search(left,s,re.I)),None)
            r=next((s for s in lines if s!=l and re.search(right,s,re.I)),None)
            if l and r:
                return dict(t,level="evidence_rule_reviewed",category=cat,
                            difficulty_evidence=dict(implementation=path,changed_lines=[l[:240],r[:240]],
                                                     matching_regression_identifiers=test_anchors[:3],
                                                     implementation_identifiers=implementation_anchors[path][:3],
                                                     diagnostic=t["signatures"]))
        # Follow a named Python function from its changed definition to a changed caller.
        for path, lines in impl.items():
            if not path.endswith(".py"):
                continue
            for definition in lines:
                symbol = re.match(r"(?:async\s+)?def\s+(\w+)\s*\(", definition)
                if not symbol or symbol[1] not in ids:
                    continue
                call = re.compile(r"(?<![.\w])" + re.escape(symbol[1]) + r"\s*\(")
                for caller, changes in impl.items():
                    if caller == path or not caller.endswith(".py") or not any(BRANCH.search(s) for s in (*lines, *changes)):
                        continue
                    module_path = "/" + path.removesuffix(".py").removesuffix("/__init__")
                    if not any(name == symbol[1] and module_path.endswith("/" + module.replace(".", "/"))
                               for module, name in imports.get(caller, ())):
                        continue
                    for use in changes:
                        if not call.search(use) or re.match(r"(?:async\s+)?def\s+", use):
                            continue
                        if not any(re.search(a, definition, re.I) and re.search(b, use.replace(symbol[1], ""), re.I)
                                   for a, b in ((left, right), (right, left))):
                            continue
                        return dict(t, level="evidence_rule_reviewed", category=cat,
                                    difficulty_evidence=dict(implementation=path, caller=caller,
                                    changed_lines=[definition[:240], use[:240]], implementation_identifiers=[symbol[1]],
                                    matching_regression_identifiers=test_anchors[:3], diagnostic=t["signatures"]))
    return t
