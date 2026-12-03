"""Resolve Linux matrix conditions and freeze literal runner setup operations."""
import re
import shlex


def linux_condition(expr, matrix):
    text = str(expr).strip()
    if text.startswith("${{") and text.endswith("}}"):
        text = text[3:-2].strip()
    terms = []
    for part in text.split("&&"):
        clause = re.fullmatch(r"(runner\.os|matrix\.[\w-]+)\s*(==|!=)\s*'([^']*)'", part.strip())
        if not clause:
            return None
        key, op, other = clause.groups()
        value = "Linux" if key == "runner.os" else matrix.get(key[7:])
        if value is None:
            return None
        terms.append((value.lower() == other.lower()) == (op == "=="))
    return all(terms)


def runner_setup(command):
    """Translate apt installs into offline checks and literal GITHUB_ENV writes into next-step env."""
    packages = set()
    updates = {}
    translated = []
    modified = False
    raw_lines = []
    for raw_l in command.splitlines():
        m_i386 = re.fullmatch(
            r"\s*(?:sudo )?dpkg --add-architecture i386\s*&&\s*((?:sudo )?apt-get update(?:\s+-qq|\s+-y)?)\s*&&\s*((?:sudo )?apt-get install\s+.+)",
            raw_l,
        )
        m_chained = re.fullmatch(r"\s*((?:sudo )?apt-get update(?:\s+-qq|\s+-y)?)\s*&&\s*((?:sudo )?apt-get install\s+.+)", raw_l)
        if m_i386:
            modified = True
            raw_lines.extend(["sudo dpkg --add-architecture i386", m_i386.group(1), m_i386.group(2)])
        elif m_chained:
            modified = True
            raw_lines.extend([m_chained.group(1), m_chained.group(2)])
        else:
            raw_lines.append(raw_l)
    lines = iter(raw_lines)
    for line in lines:
        if re.match(r"^\s*(?:sudo )?apt-get install\s", line):
            original = [line]
            while original[-1].endswith("\\"):
                continuation = next(lines, None)
                if continuation is None:
                    break
                original.append(continuation)
            line = "\n".join(original)
        stripped = line.strip()
        if re.fullmatch(r"(?:sudo )?dpkg --add-architecture i386", stripped):
            modified = True
            translated.append(": # Multiarch i386 enabled during image construction")
            continue
        if re.fullmatch(r"(?:sudo )?apt-get update(?:\s+-qq|\s+-q|\s+-y)?", stripped):
            modified = True
            translated.append(": # Package index was resolved during image construction")
            continue
        package_line = re.sub(r"\\\n[ \t]*", " ", stripped)
        match = re.fullmatch(r"(?:sudo )?apt-get install ([-:a-z0-9+. \t]+)", package_line)
        if match:
            names = [word for word in match[1].split() if word not in ("-y", "--yes", "-q", "-qq", "--no-install-recommends")]
            if not names or any(not re.fullmatch(r"[a-z0-9][a-z0-9+.-]*(?::(?:i386|amd64))?", p) for p in names):
                raise ValueError("unresolved system package list")
            modified = True
            packages.update(names)
            checked = [p if p != "language-pack-en" else "locales" for p in names]
            for package in checked:
                translated.append("test \"$(dpkg-query -W -f='${db:Status-Status}' " + package + ")\" = installed")
            continue
        write = re.fullmatch(r'echo "([A-Za-z_][A-Za-z0-9_]*)=([a-zA-Z_0-9.,= /-]*)" >> "?\$GITHUB_ENV"?', stripped)
        if write:
            modified = True
            updates[write[1]] = write[2]
            translated.append(": # Literal setting is exported to subsequent steps")
        else:
            translated.append(line)
    if not modified:
        return command, packages, updates
    return "\n".join(translated), packages, updates


def go_tool_install(command):
    """Freeze standalone Go tool installs while keeping each program's invocation in its job."""
    return re.fullmatch(r"go install ([a-z0-9][a-zA-Z0-9.\-]+/[a-zA-Z0-9./_-]+)@(latest|v[0-9][a-zA-Z0-9._-]*)", command.strip())
