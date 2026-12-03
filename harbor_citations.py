"""Resolve reviewer citations against the exact evidence packet used for inference."""
import re


class Citations:
    def __init__(self, packet):
        self.rows = {}
        self.by_text = {}
        self.diags = {}
        self.packet = packet
        self.diff_lines = []
        path = None
        in_hunk = False
        for n, line in enumerate(packet["diff"].splitlines(), 1):
            if line.startswith("diff --git "):
                path = line.partition(" b/")[2]
                in_hunk = False
            elif line.startswith("@@ "):
                in_hunk = True
            elif in_hunk and line[:1] in ("+", "-", " ") and path:
                prefix = line[0]
                sides = ("wrong", "right") if prefix == " " else (("wrong",) if prefix == "-" else ("right",))
                self.add(f"D{n}", path, sides, line[1:], prefix != " ")
                line = f"[D{n}] {line}"
            self.diff_lines.append(line)
        self.sources = []
        for n, excerpt in enumerate(packet["source_context"], 1):
            side = excerpt["side"]
            if excerpt["commit"] != packet.get(side):
                continue
            lines = []
            for offset, line in enumerate(excerpt["lines"], excerpt.get("first_line", 1)):
                key = f"S{n}.{offset}"
                self.add(key, excerpt["path"], (side,), line, False)
                lines.append(f"[{key}] {line}")
            self.sources.append(dict(excerpt, lines=lines))
        for diagnostic in packet.get("diagnostics", []):
            if len(diagnostic.strip()) >= 12 and any(diagnostic in log for log in packet["logs"]):
                self.diags[f"L{len(self.diags)+1}"] = diagnostic

    def add(self, key, path, sides, line, changed):
        text = line.strip()
        row = (path, sides, text, changed)
        self.rows[key] = row
        self.by_text.setdefault(text, []).append(row)

    def resolve(self, quote, *, path=None, side=None, changed=False):
        key = quote.strip()
        bracketed = re.fullmatch(r"\[((?:D\d+|S\d+\.\d+))\](?:\s+[+-]?\s*(.*))?", key)
        if bracketed:
            key = bracketed[1]
        def fits(row):
            return (path is None or row[0] == path) and (side is None or side in row[1]) and (not changed or row[3])
        if key in self.rows:
            row = self.rows[key]
            return row[2] if len(row[2]) >= 8 and fits(row) else None
        if len(key)<8:
            return None
        exact = self.by_text.get(key, [])
        if exact:
            return key if any(fits(row) for row in exact) else None
        # Permit a partial quote only when it identifies one substantive canonical line.
        if len(key)<12 or len(re.findall(r"[A-Za-z_]\w*",key))<2:
            return None
        matches = {row[2] for row in self.rows.values() if fits(row) and key in row[2]}
        return matches.pop() if len(matches)==1 else None

    def error(self, citation):
        token = re.sub(r"^\[(L\d+)\]$", r"\1", citation.strip())
        value = self.diags.get(token, token)
        if len(value)>=12 and any(value in log for log in self.packet["logs"]):
            return value
        return None

    def prompt_packet(self):
        return dict(self.packet, diff="\n".join(self.diff_lines), source_context=self.sources, diagnostics=self.diags)
