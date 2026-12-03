"""Extract actionable diagnostics from historical job logs."""
import re
from pathlib import Path


def signature(log,changed=()):
    lines=log.splitlines()
    for line in reversed(lines):
        m=re.search(r"\bFAILED\s+(\S+::test_[^ ]+)\s+-\s+((?:[\w.]+(?:Error|Warning|Exception): |assert |Failed: DID NOT RAISE ).+)",line)
        if m:
            message=m[2].strip()
            if re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|timed out|Connection refused|^OSError: \[Errno 28|worker.*crashed",message,re.I):
                continue
            return [["FAILED",m[1],message[:145]]]
    # Compiler/type-checker output names the failing source artifact. Bind the
    # message to a changed file; do not grade an arbitrary nonzero compiler exit.
    stems={Path(f).name for f in changed}
    for i in reversed(range(len(lines))) if stems else []:
        line=lines[i]
        if len(line)>3500 or not re.search(r"error|mismatch|argument|incompatible|cannot|coercion|undefined|provides package|could not import|return values?|context",line,re.I):
            continue
        m=re.search(r"([\w./\\-]{1,350}\.(?:php|pyi?|[cm]?[jt]sx?|go|java|cs|cpp|cc|cxx|c|h|hpp|rs|proto))(?::\d+(?::\d+)?|\(\d+,\d+\)|:\[\d+,\d+\])[:, ]+\s*(.{12,350})",line)
        if not m:
            continue
        name=m[1].replace("\\","/").split("/")[-1]
        message=m[2].strip()
        if name in stems and message=="cannot find symbol":
            sig=[re.search(r"\b(symbol:\s+\S.*)",s) for s in lines[i+1:i+3]]
            symbol=next((x[1].strip() for x in sig if x),None)
            if symbol:
                return [[name,message],[symbol]]
            continue
        if (name in stems and re.search(r"ArgumentType|InvalidArgument|TypeMismatch|type .* assign|assignment mismatch|(?:multiple|single)-value .* in (?:single|multiple)-value context|invalid operation: .*mismatched types|no required module provides package|could not import|cannot (?:use|convert|resolve|find symbol|find module|find package)|(?:not enough|too many) (?:arguments|return values)|no matching|incompatible type|has no attribute|error TS\d+|does not implement|undefined reference|undefined:",message,re.I)
                and not re.search(r"Unused|unused import|formatting|baseline entr|could be marked",message,re.I)):
            return [[name,message[:150]]]
    # Minitest verbose progress also lists passing tests directly above incidental
    # exceptions. Only a numbered failure summary names the test that failed.
    for i,line in enumerate(lines[:-2]):
        if not re.search(r"(?:^|\s)\d+\)\s+(?:Error|Failure):\s*$",line):
            continue
        name=re.match(r"(?:\d{4}-\d\d-\d\dT\S+Z\s+)?\s*(.{1,300}#test_[^\n]{1,240}:)\s*$",lines[i+1])
        error=re.search(r"(?:^|\s)([\w:]+(?:Error|Exception):\s+.{8,220})",lines[i+2])
        if name and error:
            return [[name[1].strip()],[error[1].strip()]]
    # Pytest default output without -r short summary: header ___ test_name ___ + E   ...
    for m in re.finditer(r"(?m)^_{3,}\s+([\w.\[\]/:-]*test[\w.\[\]/:-]*)\s+_{3,}\s*$", log):
        window = log[m.end():m.end() + 3000]
        err = re.search(r"(?m)^(E\s+(?:[\w.]+(?:Error|Exception):|assert\s+|Failed:).{6,140})$", window)
        if not err:
            err = re.search(r"(?m)^([\w./\\-]+:\d+:\s+[\w.]+(?:Error|Exception))\s*$", window)
        if err and not re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b", err[1], re.I):
            return [[m[1].strip()], [err[1].strip()]]
    # Go, Rust, Java and PHP reports commonly put the test name and
    # the assertion on separate lines (in `go test -v`, t.Errorf prints BEFORE `--- FAIL:`).
    for m in re.finditer(r"--- FAIL: ((?:Test|Fuzz|Example)[\w/.-]+)", log):
        before = log[max(0, m.start() - 2400):m.start()]
        after = log[m.end():m.end() + 1800]
        # Prefer nearest diagnostic right above `--- FAIL:` (after `=== RUN <same test>` if present)
        run_pos = before.rfind(f"=== RUN   {m[1].split('/')[0]}")
        scoped_before = before[run_pos:] if run_pos != -1 else before[-1200:]
        for chunk in (scoped_before, after):
            err = re.search(r"((?:[\w.-]+_test\.go:\d+(?::\s*.{4,140}|\b)|Error:\s+.{6,140}|panic:\s+.{6,140}|(?:got |expected |want ).{6,140}))", chunk, re.I)
            if err and not re.search(r"(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d", err[1], re.I):
                return [[f"--- FAIL: {m[1]}"], [err[1].strip()]]
    # Go test panic without `--- FAIL:` (testing.tRunner dumps goroutine stack)
    for m in re.finditer(r"(?m)^(panic:\s+[^\n]{6,140})$", log):
        window = log[m.end():m.end() + 2500]
        fn = re.search(r"\.((?:Test|Fuzz|Example)[\w]+)\(", window)
        loc = re.search(r"([\w.-]+_test\.go:\d+)", window)
        if fn or loc:
            pmsg = re.sub(r"\s*\[recovered.*$", "", m[1]).strip()
            anchor = f".{fn[1]}(" if fn else loc[1]
            if not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b", pmsg, re.I):
                return [[pmsg[:120]], [anchor]]
    # Go custom test helper (e.g. ojg/tt) printing file_test.go:line + FAIL\t<pkg>\t
    for m in re.finditer(r"(?m)^(FAIL\t[\w./-]+)\t", log):
        before = log[max(0, m.start() - 2400):m.start()]
        loc = re.search(r"([\w.-]+_test\.go:\d+(?::\s*[^\n]{1,120})?)", before)
        if loc and not re.search(r"0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d", loc[1], re.I):
            return [[m[1]], [loc[1].strip()]]
    # Rustc / Cargo structured compiler error: error[E0xxx]: ... --> path.rs:line:col
    for m in re.finditer(r"(?m)^(error\[E\d{4}\]:\s+[^\n]{8,140})\s*\n\s*-->\s*([\w./\\-]+\.rs:\d+)", log):
        fname = Path(m[2].split(":")[0].replace("\\", "/")).name
        if not stems or fname in stems:
            return [[m[1].strip()], [m[2].split(":")[0].replace("\\", "/")]]
    # Sanitizers: UBSan (`file.c:line:col: runtime error: ...`), ASan, TSan, and Go `-race` (`WARNING: DATA RACE`)
    for m in re.finditer(r"(?m)([\w./\\-]+\.(?:c|cc|cpp|cxx|h|hpp|rs):\d+):\d+:\s*(runtime error:\s+[^\n]{8,140})", log):
        clean_ub = re.sub(r"0x[0-9a-fA-F]+", "", m[2]).strip()
        if clean_ub:
            return [[m[1].replace("\\", "/").split("/")[-1]], [clean_ub[:120]]]
    for m in re.finditer(r"SUMMARY:\s+(AddressSanitizer|UndefinedBehaviorSanitizer|ThreadSanitizer):\s+([a-zA-Z0-9_-]+)\s+([^\n]{4,140})", log):
        loc = re.search(r"([\w.-]+\.(?:c|cc|cpp|cxx|h|hpp|rs):\d+)", m[3])
        if loc:
            return [[f"SUMMARY: {m[1]}: {m[2]}"], [loc[1]]]
    if "WARNING: DATA RACE" in log:
        idx = log.find("WARNING: DATA RACE")
        win = log[idx:idx + 3000]
        fn = re.search(r"((?:Test|Fuzz)[\w/.-]+|[\w.-]+\.go:\d+)", win)
        if fn:
            return [["WARNING: DATA RACE"], [fn[1]]]
    # GoogleTest (`[  FAILED  ] Suite.Test`) & CTest (`The following tests FAILED:`)
    for m in re.finditer(r"(?m)^\[\s*FAILED\s*\]\s+([A-Za-z0-9_./]+\.[A-Za-z0-9_]+)", log):
        before = log[max(0, m.start() - 2000):m.start()]
        err = re.search(r"((?:Expected equality|Value of:|Failure|[\w.-]+\.(?:cc|cpp|cxx|c|h):\d+:).{4,120})", before)
        if err and "0x" not in err[1]:
            return [[f"[  FAILED  ] {m[1]}"], [err[1].strip()]]
    if "The following tests FAILED:" in log:
        idx = log.rfind("The following tests FAILED:")
        win = log[idx:idx + 1500]
        ct = re.search(r"\b\d+\s+-\s+([\w./:-]+)\s+\((Failed|Subprocess aborted|SEGFAULT|BAD_COMMAND)\)", win)
        if ct:
            return [["The following tests FAILED:"], [f"- {ct[1]} ({ct[2]})"]]
    # Property-based & stateful testing (`Hypothesis`, `proptest`, `fast-check`)
    for m in re.finditer(r"Falsifying example:\s+(test_[\w]+)\(", log):
        after = log[m.end():m.end() + 2000]
        err = re.search(r"((?:[\w.]+(?:Error|Exception):|assert\s+).{6,130})", after)
        if err and "0x" not in err[1]:
            return [[f"Falsifying example: {m[1]}("], [err[1].strip()]]
    for m in re.finditer(r"(Property failed after \d+ tests)", log):
        after = log[m.end():m.end() + 1500]
        err = re.search(r"((?:Counterexample:|Error:|AssertionError:).{4,120})", after)
        if err:
            return [["Property failed after"], [err[1].split("\n")[0][:100].strip()]]
    patterns=[
        (r"thread '([^']+)' .*panicked",r"(assertion .{6,130}|left: .{4,120}|panicked at [^\n]{6,120})"),
        (r"(?:\d+\) |\[ERROR\] )([\w\\.$]+(?:::|\.)test[\w.$]+)",r"((?:[\w.]+(?:Error|Exception): |Failed asserting that ).{12,140})"),
        (r"(?:FAIL\s+|❯\s+)([^\n]{2,110}\.(?:test|spec)\.[cm]?[jt]sx?)(?:\s|$)",r"((?:AssertionError:|TypeError:|ReferenceError:|Error: expected|Expected:).{12,135})"),
        (r"\[ERROR\]\s+([\w.$]+\.[\w$]+)\s+.*?<<< (?:FAILURE|ERROR)",r"((?:[\w.]+(?:Error|Exception):|expected:|expected\s+<).{12,150})"),
        (r"(?:FAIL|ERROR): (test[\w]*) \([\w.<>]+\)",r"((?:[\w.]+(?:Error|Exception)):(?:[^\n]{4,140}|\s*\n[^\n]{6,140}))"),
    ]
    for namere,errre in patterns:
        for m in re.finditer(namere,log):
            err=re.search(errre,log[m.end():m.end()+1800],re.I)
            if err and not re.search(r'(?:Connection|HTTP|URL|MaxRetry|ConnectTimeout|ReadTimeout|Fetch|Proxy|SSL)[\w]*Error.*https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d',err[1],re.I):
                return [[m[1]],[err[1].strip()]]
    return []


def silenced_type_error(log,sig,patch):
    if not sig or len(sig)!=1 or len(sig[0])!=2 or not sig[0][0].endswith((".py",".pyi")):
        return False
    filename,message=sig[0]
    marker=re.compile(r"#\s*(?:type:\s*ignore|pyright:\s*ignore)\b(?:\[([^\]]+)\])?")
    if not marker.search(patch):
        return False
    sites={}
    for line in log.splitlines():
        if filename not in line or message not in line:
            continue
        m=re.search(re.escape(filename)+r":(\d+)(?::\d+)?:",line)
        code=re.search(r"(?:\[([\w-]+)\]|\((report\w+)\))\s*$",line)
        if m and code:
            sites[int(m[1])]=code[1] or code[2]
    if not sites:
        return False
    chunks=[c for c in patch.split("diff --git ")[1:] if Path(c.splitlines()[0].partition(" b/")[2]).name==filename]
    if len(chunks)!=1:
        return False
    for hunk in re.split(r"(?m)^@@ ",chunks[0])[1:]:
        lines=hunk.splitlines()
        header=re.match(r"-(\d+)",lines[0])
        if not header:
            continue
        old=int(header[1])
        removed=[]
        additions=[]
        for line in lines[1:]:
            if line.startswith("-") and old in sites:
                removed.append((line[1:].strip(),sites[old]))
            if line.startswith("+") and (match:=marker.search(line)):
                additions.append((line[1:match.start()].strip(),match[1]))
            if line.startswith((" ","-")):
                old+=1
        for before,code in removed:
            if any(before==after and (codes is None or code in [s.strip() for s in codes.split(",")]) for after,codes in additions):
                return True
    return False
