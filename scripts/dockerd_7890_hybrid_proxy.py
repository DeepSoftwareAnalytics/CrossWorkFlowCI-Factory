#!/usr/bin/env python3
"""Hybrid HTTP(S) proxy (Docker CDN/blob hosts -> airport pool 10.123.0.1:18897, rest direct) on 127.0.0.1:7890 that dials targets DIRECTLY (like server-205 dockerd, which has no proxy).
Only consumer: legacy dockerd systemd env HTTP(S)_PROXY=127.0.0.1:7890 on 108.236 (image pulls)."""
import socket, threading
def pipe(a, b):
    try:
        while True:
            d = a.recv(65536)
            if not d: break
            b.sendall(d)
    except OSError: pass
    finally:
        for s in (a, b):
            try: s.shutdown(socket.SHUT_RDWR)
            except OSError: pass
            s.close()
def handle(c):
    try:
        c.settimeout(30); buf = b""
        while b"\r\n\r\n" not in buf and len(buf) < 65536:
            d = c.recv(4096)
            if not d: c.close(); return
            buf += d
        head, _, rest = buf.partition(b"\r\n\r\n")
        line = head.split(b"\r\n")[0].decode("latin1"); method, target, _ = line.split(" ", 2)
        VIA_POOL = ("cloudfront.docker.com", "cloudflare.docker.com", "pkg-containers.githubusercontent.com",
                    "r2.cloudflarestorage.com", "amazonaws.com", "cdn01.quay.io", "cdn02.quay.io", "storage.googleapis.com")
        thost = (target.rpartition(":")[0] if method.upper() == "CONNECT" else target).lower()
        if any(k in thost for k in VIA_POOL):
            u = socket.create_connection(("10.123.0.1", 18897), timeout=20)
            u.sendall(buf)
        elif method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            u = socket.create_connection((host.strip("[]"), int(port or 443)), timeout=20)
            c.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            if rest: u.sendall(rest)
        else:
            from urllib.parse import urlsplit
            p = urlsplit(target); u = socket.create_connection((p.hostname, p.port or 80), timeout=20)
            path = (p.path or "/") + ("?" + p.query if p.query else "")
            u.sendall(head.replace(target.encode(), path.encode(), 1) + b"\r\n\r\n" + rest)
        c.settimeout(None); u.settimeout(None)
        threading.Thread(target=pipe, args=(c, u), daemon=True).start()
        threading.Thread(target=pipe, args=(u, c), daemon=True).start()
    except Exception:
        try: c.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
        except OSError: pass
        c.close()
s = socket.socket(); s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1); s.bind(("127.0.0.1", 7890)); s.listen(512)
while True:
    c, _ = s.accept(); threading.Thread(target=handle, args=(c,), daemon=True).start()
