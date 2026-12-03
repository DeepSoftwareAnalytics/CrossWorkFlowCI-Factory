"""Find conservative cross-file repair witnesses in a diff without executing repository code."""
from collections import defaultdict
from pathlib import PurePosixPath
import re

from difficulty import TESTFILE
from patch_size import GENERATED

# Language syntax only. Every accepted edge must have a unique producer, a changed use,
# and evidence that identifies the changed consumer or contract in the historical failure.
DECL = re.compile(r"\b(?:def|fn|function|class|interface|struct|trait|enum|type|const|func)\s+(?:\([^)]*\)\s*)?([A-Za-z_$][\w$]*)")
METHOD = re.compile(r"^(?:(?:public|private|protected|static|abstract|final|async|override|virtual|suspend|readonly)\s+)+(?:[\w.<>?,\[\]]+\s+)?([A-Za-z_$][\w$]*)\s*\(")
SYMBOL = re.compile(r"[A-Za-z_$][\w$]*")
CHECK = re.compile(r"\b(?:assert\w*|expect|require\.(?:Equal|NoError)|t\.(?:Errorf|Fatalf))\s*[( ]")
GUARD = re.compile(r"\b(?:if|unless|match|case|throw|raise|except|return|switch)\b")
COMMON = {"data","value","result","update","create","render","handle","process","build","initialize",
          "default","setUp","setup","tearDown","constructor","String","error","Error","main","init",
          "index","select","Context","Config","Option","Client","Request","Response"}
COMMENT = ("//", "#", "/*", "*", '"""', "'''")
CODE_EXT = {".go",".rs",".py",".java",".kt",".js",".jsx",".ts",".tsx",".cs",".php",".rb",".cpp",".cc",".h",".hpp",".swift",".scala"}
TYPE_ERROR = re.compile(r"\b(?:TS\d{4}|cannot (?:find|convert|use)|incompatible types|mismatched types|undefined reference|no matching function|has no attribute|not assignable|not a member)\b", re.I)


def facts(diff):
    files = {}
    for chunk in re.split(r"(?m)^diff --git ", diff)[1:]:
        header, *lines = chunk.splitlines()
        name = header.partition(" b/")[2]
        if PurePosixPath(name).suffix not in CODE_EXT or GENERATED.search(name):
            continue
        changed, context, defs = [], [], set()
        for line in lines:
            if line.startswith("@@ "):
                scope = line.partition(" @@")[2].strip()
                defs.update(DECL.findall(scope))
                m = METHOD.match(scope)
                if m:
                    defs.add(m[1])
                continue
            if not line.startswith(("+"," ")) or line.startswith("+++"):
                continue
            body = line[1:].strip()
            if not body or body.startswith(COMMENT):
                continue
            context.append(body)
            defs.update(DECL.findall(body))
            m = METHOD.match(body)
            if m:
                defs.add(m[1])
            if line[0]=="+":
                changed.append(body)
        if changed:
            files[name] = (changed, context, defs)
    return files


def shared_contract(files, diagnostic):
    """Use identifiers reported by the compiler as links between implementations and consumers."""
    if not TYPE_ERROR.search(diagnostic):
        return None
    terms = {word for word in SYMBOL.findall(diagnostic) if len(word)>=4 and word not in COMMON}
    for symbol in sorted(terms):
        method = re.compile(r"^(?:(?:public|protected|private|override|async|static|def|fn|func|function)\s+)*"
                            +re.escape(symbol)+r"\s*\(")
        call = re.compile(r"(?:\.|->|::)"+re.escape(symbol)+r"\s*\(")
        providers=[]; consumers=[]; checks=[]
        for path,(added,_,_) in files.items():
            for idx,line in enumerate(added):
                if not TESTFILE.search(path):
                    if method.match(line):
                        providers.append((path,line))
                    elif call.search(line):
                        consumers.append((path,line))
                elif call.search(line):
                    # Require an assertion on this call or its assigned return value.
                    assignment=re.search(r"(?:^|\b(?:const|let|var|val|auto)\s+)(\w+)\s*(?::=|=)",line)
                    for statement in added[idx:idx+6]:
                        if CHECK.search(statement) and (call.search(statement) or
                                assignment and assignment[1] in SYMBOL.findall(statement)):
                            checks.append((path,statement)); break
        for path,line in providers:
            if PurePosixPath(path).name not in diagnostic and path not in diagnostic:
                continue
            peer=next(((p,l) for p,l in consumers if p!=path),None)
            if peer and checks:
                test,assertion=checks[0]
                return ([path+": "+line,peer[0]+": "+peer[1],test+": "+assertion],test+": "+assertion)
    return None


def review(diff, diagnostic):
    files = facts(diff)
    contract = shared_contract(files,diagnostic)
    if contract: return contract
    owners = defaultdict(set)
    for path, (_, _, defs) in files.items():
        for symbol in defs:
            if len(symbol) >= 4 and symbol not in COMMON:
                owners[symbol].add(path)
    names = {s for s in owners if len(owners[s]) == 1}
    diag_ids = set(SYMBOL.findall(diagnostic))
    basenames = [PurePosixPath(p).name for p in files]
    edges = defaultdict(list)
    for consumer, (added, _, _) in files.items():
        for line in added:
            if line.startswith(("import ", "from ", "using ", "use ", "package ", "namespace ")):
                continue
            # Ignore literals and comments; a diagnostic or snapshot string is not a call.
            body = re.sub(r"""(["'`])(?:\\.|(?!\1).)*\1""", "", line).split("//")[0]
            for symbol in names.intersection(SYMBOL.findall(body)):
                producer, = owners[symbol]
                if producer != consumer and re.search(r"\b"+re.escape(symbol)+r"\s*(?:\(|[.:<{]|\[)", body):
                    edges[consumer].append((producer,symbol,line[:320]))
    def anchored(path):
        name = PurePosixPath(path).name
        return path in diagnostic or (basenames.count(name)==1 and re.search(r"(?<![\w.-])"+re.escape(name)+r"(?![\w.-])", diagnostic))
    for caller in sorted(edges):
        for producer, symbol, use in edges[caller]:
            if TESTFILE.search(producer):
                continue
            changes, _, _ = files[producer]
            if not any(GUARD.search(line) and not DECL.match(line) for line in changes):
                continue
            # Link the observed failure to one endpoint; require another independent use
            # backed by an assertion or a second changed call boundary.
            if not (anchored(caller) or (anchored(producer) and symbol in diag_ids)):
                continue
            # A failing regression test and an independent production caller can both
            # depend on the same changed contract. Bind the assertion to that symbol.
            if TESTFILE.search(caller):
                assertion = next((l for l in files[caller][0] if CHECK.search(l) and
                                  re.search(r"\b"+re.escape(symbol)+r"\s*\(",l)),None)
                for other, uses in edges.items():
                    if not assertion or other == producer or TESTFILE.search(other):
                        continue
                    other_use = next((l for dst, sym, l in uses if dst==producer and sym==symbol),None)
                    declared = any(re.search(r"\b(?:def|func|fn|function|class)\s+"+re.escape(symbol)+r"\b",l)
                                   for l in files[producer][1])
                    if other_use and declared:
                        return ([caller+": "+assertion,producer+": "+symbol,other+": "+other_use],caller+": "+assertion)
            witnesses = []
            for other, uses in edges.items():
                if other != caller and TESTFILE.search(other):
                    for target, other_symbol, _ in uses:
                        if target==producer and other_symbol==symbol:
                            witnesses.extend(other+": "+l for l in files[other][0] if CHECK.search(l) and symbol in SYMBOL.findall(l))
            for downstream, name, second_use in edges.get(producer, []):
                if downstream not in (caller,producer) and not TESTFILE.search(downstream):
                    checks = [l for l in files[caller][1] if CHECK.search(l)]
                    if TESTFILE.search(caller) and checks:
                        return ([caller+": "+use,producer+": "+second_use,downstream+": "+name], caller+": "+checks[0])
            if witnesses and (TYPE_ERROR.search(diagnostic) or symbol in diag_ids):
                return ([caller+": "+use, producer+": "+symbol, witnesses[0]], witnesses[0])
    return None
