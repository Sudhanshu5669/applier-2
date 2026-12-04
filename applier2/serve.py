"""Local UI: the dashboard plus the Journal page, on http://127.0.0.1:<port> (this machine only).

Standard library only. Requests must carry a localhost Host header (blocks DNS rebinding), and writes must be
JSON from this origin (another site can't post to it without a CORS preflight, which is never answered).
"""

from __future__ import annotations

import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse

from . import journal
from .config import ROOT, P, Config

PAGE = ROOT / "templates" / "journal.html"


def _handler(cfg: Config, port: int):
    hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
    origins = {f"http://{h}" for h in hosts}

    class H(BaseHTTPRequestHandler):
        server_version = "applier2"

        def log_message(self, fmt, *args):
            sys.stderr.write("  %s %s\n" % (self.command, self.path))

        def _send(self, code: int, body: bytes, ctype: str):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, code: int, data):
            self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _ok_host(self) -> bool:
            if self.headers.get("Host", "") not in hosts:
                self._json(403, {"error": "localhost only"})
                return False
            return True

        def _ok_write(self) -> bool:
            if not self._ok_host():
                return False
            origin = self.headers.get("Origin")
            if origin and origin not in origins:
                self._json(403, {"error": "cross-origin write refused"})
                return False
            if not self.headers.get("Content-Type", "").startswith("application/json"):
                self._json(415, {"error": "send JSON"})
                return False
            return True

        def _body(self) -> dict:
            n = int(self.headers.get("Content-Length") or 0)
            if n > 100_000:
                raise ValueError("request too large")
            return json.loads(self.rfile.read(n) or b"{}")

        def do_GET(self):
            if not self._ok_host():
                return
            path = urlparse(self.path).path
            if path in ("/", "/dashboard"):
                f = P.matches / "dashboard.html"
                if not f.exists():
                    from . import dashboard
                    dashboard.build(cfg)
                return self._send(200, f.read_bytes(), "text/html; charset=utf-8")
            if path == "/journal":
                return self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            if path == "/api/journal":
                rows = sorted(journal.entries(), key=lambda r: r["ts"], reverse=True)
                return self._json(200, {"entries": [{**r, "hints": journal.hints(r["text"], r["links"])} for r in rows]})
            self._json(404, {"error": "not found"})

        def do_POST(self):
            if not self._ok_write():
                return
            path = urlparse(self.path).path
            try:
                b = self._body()
                if path == "/api/journal":
                    links = b.get("links") or []
                    if isinstance(links, str):
                        links = links.split()
                    return self._json(200, journal.add(str(b.get("text", "")), list(links), b.get("date") or None))
                if path == "/api/journal/delete":
                    journal.remove(str(b.get("id", "")))
                    return self._json(200, {"ok": True})
            except (ValueError, KeyError) as e:
                return self._json(400, {"error": str(e).strip("'\"")})
            self._json(404, {"error": "not found"})

    return H


def run(cfg: Config, port: int = 8765) -> None:
    from . import dashboard
    try:
        dashboard.build(cfg)  # pick up template changes (and the Journal link)
    except SystemExit:
        pass  # no matches yet: "/" says so when opened
    srv = ThreadingHTTPServer(("127.0.0.1", port), _handler(cfg, port))
    print(f"Applier-2 on http://127.0.0.1:{port}/  (journal: http://127.0.0.1:{port}/journal)  Ctrl+C to stop")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
