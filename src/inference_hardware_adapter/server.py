"""Local GET-only review API. Inputs are fixed by the operator, never the browser."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from urllib.parse import urlsplit

from .inventory import InventoryError


def handler(evaluate=None, dashboard=None, *, classes=None, matches=None):
    root = dashboard.resolve() if dashboard else None
    routes = {}
    if evaluate is not None:
        routes["/v1/preview"] = evaluate
        if root:
            routes["/fixture.json"] = evaluate
    if classes is not None:
        routes["/v1/classes"] = classes
    if matches is not None:
        routes["/v1/classes/matches"] = matches

    class ReviewHandler(BaseHTTPRequestHandler):
        def reply(self, status, body, content_type="application/json"):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            host = f"127.0.0.1:{self.server.server_port}"
            if (
                self.headers.get("Host") != host
                or self.headers.get("Origin", "http://" + host) != "http://" + host
                or self.headers.get("Sec-Fetch-Site") not in (None, "none", "same-origin")
            ):
                return self.reply(403, b'{"error":"forbidden"}')
            url = urlsplit(self.path)
            path = url.path
            if path in routes:
                if path.startswith("/v1/classes") and url.query:
                    return self.reply(400, b'{"error":"unexpected_parameters"}')
                try:
                    body = json.dumps(routes[path](), allow_nan=False).encode()
                except InventoryError as error:
                    code = 403 if str(error) == "forbidden" else 503
                    return self.reply(code, b'{"error":"inventory_unavailable"}')
                except (ValueError, KeyError, IndexError, AttributeError, TypeError):
                    return self.reply(422, b'{"error":"invalid_review_inputs"}')
                return self.reply(200, body)
            if root:
                target = (root / (path.lstrip("/") or "index.html")).resolve()
                if (
                    target.is_relative_to(root)
                    and target.is_file()
                    and target.name != "fixture.json"
                ):
                    return self.reply(
                        200,
                        target.read_bytes(),
                        mimetypes.guess_type(target.name)[0] or "application/octet-stream",
                    )
            self.reply(404, b'{"error":"not_found"}')

    return ReviewHandler


def serve(evaluate=None, port=8765, dashboard=None, *, classes=None, matches=None):
    if dashboard and not all(
        (dashboard / name).is_file() for name in ("index.html", "preview.js", "catalog.json")
    ):
        raise ValueError("Expected a built dashboard directory")
    with ThreadingHTTPServer(
        ("127.0.0.1", port), handler(evaluate, dashboard, classes=classes, matches=matches)
    ) as server:
        for route, provider in (
            ("preview", evaluate),
            ("classes", classes),
            ("classes/matches", matches),
        ):
            if provider is not None:
                print(f"Review API: http://127.0.0.1:{port}/v1/{route}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
