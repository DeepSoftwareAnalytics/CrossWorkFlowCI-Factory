#!/usr/bin/env python3
"""Ephemeral Zero-Dependency Local Action Tarball Server for Engine B (Runner.Client).

Serves pre-archived GitHub Actions tarballs/zipballs at
`/{owner}/{repo}/archive/{ref}.tar.gz` and `/{owner}/{repo}/archive/{ref}.zip`
over localhost (127.0.0.1:0) with zero external network calls.
"""
from __future__ import annotations

import functools
import http.server
import re
import socketserver
import threading
from pathlib import Path

_ARCHIVE_RE = re.compile(r"^/([^/]+)/([^/]+)/archive/([^/]+)\.(tar\.gz|zip)$")
_FALLBACK_REFS = ("v4", "v5", "v3", "v2", "v7", "master", "main")


class _QuietThreadingHTTPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class _ActionTarballHandler(http.server.BaseHTTPRequestHandler):
    def __init__(self, *args, tarballs_dir: Path, **kwargs):
        self.tarballs_dir = tarballs_dir
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:  # noqa: A002
        return

    def _resolve_archive(self, owner: str, repo: str, ref: str, ext: str) -> Path | None:
        repo_dir = self.tarballs_dir / owner / repo
        if not repo_dir.is_dir():
            return None
        direct = repo_dir / f"{ref}.{ext}"
        if direct.is_file():
            return direct
        # Major-version prefix fallback (e.g. v4.2.1 -> v4)
        m_maj = re.match(r"^(v\d+)\.", ref)
        if m_maj:
            maj_cand = repo_dir / f"{m_maj.group(1)}.{ext}"
            if maj_cand.is_file():
                return maj_cand
        # Standard fallback refs (for 40-char SHA pins or newer minor tags)
        for fb in _FALLBACK_REFS:
            cand = repo_dir / f"{fb}.{ext}"
            if cand.is_file():
                return cand
        # Last resort: any archive of the same extension in that action's mirror dir
        for cand in sorted(repo_dir.glob(f"*.{ext}")):
            if cand.is_file():
                return cand
        return None

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        m = _ARCHIVE_RE.match(path)
        if m:
            owner, repo, ref, ext = m.groups()
            candidate = self._resolve_archive(owner, repo, ref, ext)
            if candidate is not None:
                data = candidate.read_bytes()
                self.send_response(200)
                ctype = "application/gzip" if ext == "tar.gz" else "application/zip"
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
                return
        if path.startswith("/api/v1/"):
            body = b"{}"
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        self.send_error(404, f"Offline action mirror not found: {path}")


class LocalActionServer:
    """Context manager running an ephemeral local HTTP tarball server on 127.0.0.1:0."""

    def __init__(self, tarballs_dir: Path, host: str = "127.0.0.1", port: int = 0):
        self.tarballs_dir = Path(tarballs_dir)
        self.host = host
        self.port = port
        self._server: _QuietThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None
        h, p = self._server.server_address[:2]
        return f"http://{h}:{p}"

    def start(self) -> str:
        handler = functools.partial(_ActionTarballHandler, tarballs_dir=self.tarballs_dir)
        self._server = _QuietThreadingHTTPServer((self.host, self.port), handler)
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self.base_url

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None

    def __enter__(self) -> "LocalActionServer":
        self.start()
        return self

    def __exit__(self, *exc) -> None:
        self.stop()
