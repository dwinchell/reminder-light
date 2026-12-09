"""Serve the web app and forward /api/ to a reminder server, on one origin.

The app expects the API at the same origin (docs/api-v2.md), as Caddy does in
production. For local work:

    python web/tools/dev_server.py --api http://127.0.0.1:8080 --port 8000

then open http://localhost:8000. Stdlib only. Not for production.
"""

import argparse
import http.server
import urllib.error
import urllib.request
from functools import partial
from pathlib import Path

WEB_ROOT = Path(__file__).resolve().parent.parent


class Handler(http.server.SimpleHTTPRequestHandler):
    api = "http://127.0.0.1:8080"

    def _proxy(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() in ("authorization", "content-type")}
        request = urllib.request.Request(self.api + self.path, data=body, headers=headers, method=self.command)
        try:
            with urllib.request.urlopen(request, timeout=10) as response:
                status, data, kind = response.status, response.read(), response.headers.get("Content-Type")
        except urllib.error.HTTPError as error:
            status, data, kind = error.code, error.read(), error.headers.get("Content-Type")
        except OSError:
            self.send_error(502, "API server unreachable")
            return
        self.send_response(status)
        if kind:
            self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _route(self, fallback):
        if self.path.startswith("/api/"):
            self._proxy()
        else:
            fallback()

    def do_GET(self):
        self._route(super().do_GET)

    def do_HEAD(self):
        self._route(super().do_HEAD)

    def do_POST(self):
        self._route(lambda: self.send_error(405))

    def do_PATCH(self):
        self._route(lambda: self.send_error(405))

    def do_PUT(self):
        self._route(lambda: self.send_error(405))

    def do_DELETE(self):
        self._route(lambda: self.send_error(405))

    def end_headers(self):
        if not self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-cache")
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--api", default="http://127.0.0.1:8080", help="reminder server origin")
    parser.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    Handler.api = args.api.rstrip("/")
    Handler.extensions_map[".webmanifest"] = "application/manifest+json"
    Handler.extensions_map[".js"] = "text/javascript"
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), partial(Handler, directory=str(WEB_ROOT)))
    print(f"Web app on http://localhost:{args.port}, API at {Handler.api}")
    server.serve_forever()


if __name__ == "__main__":
    main()
