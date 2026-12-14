"""Run a remote worker's structured Codex checks on the authenticated collection host."""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import socketserver
import sys

MAX_MESSAGE = 2 * 1024 * 1024


def remote_review(socket_path, prompt, schema):
    with socket.socket(socket.AF_UNIX) as conn:
        conn.settimeout(1500)
        conn.connect(socket_path)
        conn.sendall(json.dumps([prompt, schema]).encode() + b"\n")
        with conn.makefile("rb") as reader:
            reply = json.loads(reader.readline(MAX_MESSAGE))
    if "error" in reply:
        raise RuntimeError(reply["error"])
    return reply["result"]


class ReviewHandler(socketserver.StreamRequestHandler):
    def handle(self):
        from cwci.auditor import ask
        try:
            self.request.settimeout(30)
            prompt, schema = json.loads(self.rfile.readline(MAX_MESSAGE))
            if not isinstance(prompt, str) or not isinstance(schema, dict):
                raise ValueError("expected a review prompt and an object schema")
            self.request.settimeout(None)
            reply = {"result": ask(prompt, schema)}
        except Exception as exc:
            reply = {"error": str(exc)[:500]}
        try:
            self.wfile.write(json.dumps(reply).encode() + b"\n")
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass


if __name__ == "__main__":
    # Both ends of the SSH stream-local forward live in owner-only directories.
    path = Path(sys.argv[1])
    if path.parent.stat().st_uid != os.getuid() or path.parent.stat().st_mode & 0o077:
        raise SystemExit("review socket requires a private directory")
    if os.environ.get("CWCI_CODEX_REVIEW_SOCKET"):
        raise SystemExit("the relay must use local Codex")
    with socketserver.ThreadingUnixStreamServer(str(path), ReviewHandler) as server:
        try:
            server.serve_forever()
        finally:
            path.unlink(missing_ok=True)
