"""Local GET-only review API. Inputs are fixed by the operator, never the browser."""

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from urllib.parse import urlsplit

from .inventory import InventoryError


def handler(
    evaluate=None,
    dashboard=None,
    *,
    classes=None,
    matches=None,
    shared_matches=None,
    shared_render=None,
):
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
    if shared_matches is not None:
        routes["/v1/shared/matches"] = shared_matches
    if shared_render is not None:
        routes["/v1/shared/render"] = shared_render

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
                if path.startswith(("/v1/classes", "/v1/shared")) and url.query:
                    return self.reply(400, b'{"error":"unexpected_parameters"}')
                try:
                    body = json.dumps(routes[path](), allow_nan=False).encode()
                except InventoryError as error:
                    if path.startswith("/v1/shared/") and str(error) in {
                        "revision_changed",
                        "placement_revision_changed",
                        "publication_revision_mismatch",
                        "binding_withheld",
                        "missing_binding",
                        "ambiguous_published_binding",
                        "expected_one_rhoai_3.6_artifact",
                    }:
                        return self.reply(409, json.dumps({"error": str(error)}).encode())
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


def serve(
    evaluate=None,
    port=8765,
    dashboard=None,
    *,
    classes=None,
    matches=None,
    shared_matches=None,
    shared_render=None,
):
    if dashboard and not all(
        (dashboard / name).is_file() for name in ("index.html", "preview.js", "catalog.json")
    ):
        raise ValueError("Expected a built dashboard directory")
    with ThreadingHTTPServer(
        ("127.0.0.1", port),
        handler(
            evaluate,
            dashboard,
            classes=classes,
            matches=matches,
            shared_matches=shared_matches,
            shared_render=shared_render,
        ),
    ) as server:
        for route, provider in (
            ("preview", evaluate),
            ("classes", classes),
            ("classes/matches", matches),
            ("shared/matches", shared_matches),
            ("shared/render", shared_render),
        ):
            if provider is not None:
                print(f"Review API: http://127.0.0.1:{port}/v1/{route}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
