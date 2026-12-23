import json
from collections.abc import Mapping
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Protocol

from sim.journal import Journal
from sim.topology import DASHBOARD_PORT

ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1"})
PAGE = Path(__file__).with_name("dashboard.html")
MAX_BODY_BYTES = 4096
ACTIONS = frozenset({"motion", "room", "cpu", "lamp", "photo"})
SECURITY_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; img-src 'self'; style-src 'unsafe-inline'; "
        "script-src 'unsafe-inline'; connect-src 'self'; base-uri 'none'; "
        "form-action 'none'; frame-ancestors 'none'"
    ),
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


class Hub(Protocol):
    def snapshot(self) -> dict[str, Any]: ...
    def act(self, action: str, body: dict[str, Any]) -> tuple[int, dict[str, Any]]: ...


@dataclass(frozen=True)
class Response:
    status: int
    content_type: str
    body: bytes


def host_allowed(host_header: str | None) -> bool:
    if not host_header:
        return False
    name, _, port = host_header.rpartition(":")
    if not name or not port.isdecimal():
        name = host_header
    return name in ALLOWED_HOSTS


def json_response(status: int, document: Mapping[str, Any]) -> Response:
    return Response(status, "application/json", json.dumps(document).encode())


def is_json_content_type(value: str | None) -> bool:
    if value is None:
        return False
    media_type, _, parameters = value.partition(";")
    return media_type.strip().lower() == "application/json" and (
        not parameters.strip() or parameters.strip().lower().startswith("charset=")
    )


class DashboardApp:
    def __init__(self, hub: Hub, journal: Journal) -> None:
        self._hub = hub
        self._journal = journal

    def handle(
        self, method: str, path: str, headers: Mapping[str, str], body: bytes
    ) -> Response:
        if not host_allowed(headers.get("Host")):
            return json_response(403, {"error": "host not allowed"})
        route = path.partition("?")[0]
        if method == "GET":
            return self._get(route)
        if method == "POST" and route.startswith("/api/"):
            return self._post(route.removeprefix("/api/"), headers, body)
        return json_response(405 if route.startswith("/api/") else 404, {"error": "no"})

    def _get(self, route: str) -> Response:
        if route == "/":
            return Response(200, "text/html; charset=utf-8", PAGE.read_bytes())
        if route == "/api/state":
            return json_response(200, self._hub.snapshot())
        if route == "/api/photo":
            photo = self._journal.photo_bytes()
            if photo is None:
                return json_response(404, {"error": "no photo yet"})
            return Response(200, "image/jpeg", photo)
        return json_response(404, {"error": "not found"})

    def _post(self, action: str, headers: Mapping[str, str], body: bytes) -> Response:
        if action not in ACTIONS:
            return json_response(404, {"error": "not found"})
        if not is_json_content_type(headers.get("Content-Type")):
            return json_response(415, {"error": "send application/json"})
        try:
            document = json.loads(body or b"{}")
        except (ValueError, UnicodeDecodeError):
            return json_response(400, {"error": "invalid JSON"})
        if not isinstance(document, dict):
            return json_response(400, {"error": "body must be an object"})
        status, result = self._hub.act(action, document)
        return json_response(status, result)


def make_handler(app: DashboardApp) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def serve(self, method: str) -> None:
            length = int(self.headers.get("Content-Length", "0") or 0)
            body = self.rfile.read(min(length, MAX_BODY_BYTES)) if length else b""
            response = app.handle(
                method,
                self.path,
                {key: value for key, value in self.headers.items()},
                body,
            )
            self.send_response(response.status)
            self.send_header("Content-Type", response.content_type)
            self.send_header("Content-Length", str(len(response.body)))
            for name, value in SECURITY_HEADERS.items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(response.body)

        def do_GET(self) -> None:
            self.serve("GET")

        def do_POST(self) -> None:
            self.serve("POST")

        def log_message(self, format: str, *args: Any) -> None:
            return None

    return Handler


def serve_dashboard(app: DashboardApp) -> None:
    ThreadingHTTPServer(("0.0.0.0", DASHBOARD_PORT), make_handler(app)).serve_forever()
