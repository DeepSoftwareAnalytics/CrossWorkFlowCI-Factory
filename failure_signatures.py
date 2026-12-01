"""Extract actionable diagnostics from historical job logs."""
import re
from pathlib import Path


def signature(log,changed=()):
    lines=log.splitlines()
    for line in reversed(lines):
        m=re.search(r"\bFAILED\s+(\S+::test_[^ ]+)\s+-\s+((?:[\w.]+(?:Error|Warning|Exception): |assert |Failed: DID NOT RAISE ).+)",line)
        if m:
            message=m[2].strip()
            if re.search(r"http[s]?://|timed out|Connection refused|^OSError: \[Errno 28|worker.*crashed",message,re.I):
                continue
            return [["FAILED",m[1],message[:145]]]
    # Compiler/type-checker output names the failing source artifact. Bind the
    # message to a changed file; do not grade an arbitrary nonzero compiler exit.
    stems={Path(f).name for f in changed}
    for i in reversed(range(len(lines))) if stems else []:
        line=lines[i]
        if len(line)>3500 or not re.search(r"error|mismatch|argument|incompatible|cannot|coercion|undefined",line,re.I):
            continue
        m=re.search(r"([\w./\\-]{1,350}\.(?:php|pyi?|[cm]?[jt]sx?|go|java|cs|cpp|cc|rs))(?::\d+(?::\d+)?|\(\d+,\d+\)|:\[\d+,\d+\])[:, ]+\s*(.{12,350})",line)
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
        if (name in stems and re.search(r"ArgumentType|InvalidArgument|TypeMismatch|type .* assign|cannot (?:use|convert|resolve|find symbol)|not enough arguments|no matching|incompatible type|has no attribute|error TS\d+|does not implement|undefined reference",message,re.I)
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
    # Go, Rust, Java and PHP reports commonly put the test name and
    # the assertion on separate lines. Bind both, within the same failing job.
    patterns=[
        (r"--- FAIL: (Test[\w/.-]+)",r"((?:\w+_test\.go:\d+:\s+|Error:\s+|got |expected |want ).{12,140})"),
        (r"thread '([^']+(?:::[^']+)+)' .*panicked",r"(assertion .{10,130}|left: .{8,120})"),
        (r"(?:\d+\) |\[ERROR\] )([\w\\.$]+(?:::|\.)test[\w.$]+)",r"((?:[\w.]+(?:Error|Exception): |Failed asserting that ).{12,140})"),
        (r"(?:FAIL\s+|❯\s+)([^\n]{2,110}\.(?:test|spec)\.[cm]?[jt]sx?)(?:\s|$)",r"((?:AssertionError:|TypeError:|ReferenceError:|Error: expected|Expected:).{12,135})"),
        (r"\[ERROR\]\s+([\w.$]+\.[\w$]+)\s+.*?<<< (?:FAILURE|ERROR)",r"((?:[\w.]+(?:Error|Exception):|expected:|expected\s+<).{12,150})"),
        (r"(?:FAIL|ERROR): (test_[\w]+) \([\w.]+\)",r"((?:AssertionError|TypeError|ValueError|RuntimeError|AttributeError): .{10,140})"),
    ]
    for namere,errre in patterns:
        for m in re.finditer(namere,log):
            err=re.search(errre,log[m.end():m.end()+1800],re.I)
            if err and not re.search(r'https?://|0x[a-f\d]{7,}|timed out|connection refused|\x1b|\d\d:\d\d:\d\d',err[1],re.I):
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
