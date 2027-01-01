"""A local stand-in for CloudFront: the built site, its data files and the API on one port."""

from __future__ import annotations

import contextlib
import mimetypes
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, unquote, urlsplit

from .api import Api
from .storage import LocalStore, NotFound


def make_server(store: LocalStore, web: Path, port: int) -> ThreadingHTTPServer:
    api, site = Api(store), LocalStore(web)

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            url = urlsplit(self.path)
            path = unquote(url.path)
            kind = "application/json; charset=utf-8"
            if path.startswith("/api/"):
                query = dict(parse_qsl(url.query, keep_blank_values=True))
                status, body = api.respond(self.command, path, query, int(time.time() // 5))
            else:
                try:
                    if path.startswith("/data/"):
                        body = store.get(f"site{path}")
                    else:
                        name = path.lstrip("/") or "index.html"
                        body = site.get(name)
                        kind = mimetypes.guess_type(name)[0] or "application/octet-stream"
                    status = 200
                except NotFound:
                    status, body, kind = 404, b"not found", "text/plain"
            self.send_response(status)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        do_HEAD = do_POST = do_PUT = do_DELETE = do_GET

        def log_message(self, *args) -> None:
            pass

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(store: LocalStore, web: Path, port: int) -> None:
    if not (web / "index.html").is_file():
        print(
            f"{web} has no built site. Run: npm --prefix web ci && npm --prefix web run build",
            file=sys.stderr,
        )
    with make_server(store, web, port) as httpd:
        print(f"http://127.0.0.1:{httpd.server_port}  (Ctrl-C to stop)")
        with contextlib.suppress(KeyboardInterrupt):
            httpd.serve_forever()
