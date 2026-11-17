"""Synthetic tests for same-origin Biggy Workspace session embed proxy."""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import pytest

from api import biggy_workspace_embed as embed


ROOT = Path(__file__).resolve().parents[1]
BRAND = (ROOT / "static" / "biggy-brand.js").read_text(encoding="utf-8")
ROUTES = (ROOT / "api" / "routes.py").read_text(encoding="utf-8")


def test_open_workspace_uses_same_origin_embed_path():
    assert "const BIGGY_WORKSPACE_URL = '/biggy-workspace/';" in BRAND
    assert "`${BIGGY_VISION_ORIGIN}/`" not in BRAND or "BIGGY_WORKSPACE_URL = `${BIGGY_VISION_ORIGIN}" not in BRAND
    assert "BIGGY_WORKSPACE_URL = `${BIGGY_VISION_ORIGIN}" not in BRAND
    assert "/biggy-workspace/" in BRAND
    assert "office-planner/index.html?workspace=1" in BRAND


def test_routes_wire_embed_for_all_verbs():
    assert "def _handle_biggy_workspace_embed" in ROUTES
    for verb in ("GET", "POST", "PATCH", "DELETE", "PUT"):
        assert f'_handle_biggy_workspace_embed(handler, parsed, "{verb}")' in ROUTES


def test_config_loaders_validate_and_optional():
    assert embed.load_upstream_origin({}) is None
    assert embed.load_bridge_secret({}) is None
    assert (
        embed.load_upstream_origin(
            {"HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM": "https://plato.example.ts.net"}
        )
        == "https://plato.example.ts.net"
    )
    with pytest.raises(embed.EmbedConfigError):
        embed.load_upstream_origin(
            {"HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM": "https://plato.example.ts.net/path"}
        )
    with pytest.raises(embed.EmbedConfigError):
        embed.load_bridge_secret(
            {"HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET": "short"}
        )
    assert (
        embed.load_bridge_secret(
            {"HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET": "sixteen-chars-ok"}
        )
        == "sixteen-chars-ok"
    )


def test_path_mapping_rejects_traversal():
    assert embed._map_upstream_path("/biggy-workspace/") == "/"
    assert embed._map_upstream_path("/biggy-workspace/api/v1/today") == "/api/v1/today"
    assert embed._map_upstream_path("/biggy-workspace/static/app.js") == "/static/app.js"
    assert embed._map_upstream_path("/biggy-workspace/../etc/passwd") is None
    assert embed._map_upstream_path("/other") is None


class _FakeWorkspace(BaseHTTPRequestHandler):
    bridge_secret = "hermes-bridge-test-secret"
    sessions: set[str] = set()

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _json(self, status, payload):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):  # noqa: N802
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length") or 0)
        _ = self.rfile.read(length) if length else b""
        if parsed.path == "/api/v1/session/hermes-bridge":
            auth = self.headers.get("Authorization") or ""
            if auth != f"Bearer {self.bridge_secret}":
                return self._json(401, {"error": "unauthorized"})
            token = "synthetic-owner-session-token"
            self.sessions.add(token)
            return self._json(
                200,
                {"state": "authenticated", "session_token": token, "ttl_seconds": 3600},
            )
        return self._json(404, {"error": "not_found"})

    def do_GET(self):  # noqa: N802
        parsed = urlparse(self.path)
        cookie = self.headers.get("Cookie") or ""
        authed = "biggy_owner_session=synthetic-owner-session-token" in cookie
        if parsed.path == "/api/v1/session":
            return self._json(
                200, {"state": "authenticated" if authed else "login_required"}
            )
        if parsed.path == "/":
            body = b"<html><body>workspace-ok</body></html>"
            self.send_response(200 if authed else 401)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        return self._json(404, {"error": "not_found"})


class _Handler:
    def __init__(self, method="GET", path="/biggy-workspace/", body=b"", headers=None):
        self.command = method
        self.path = path
        self.headers = headers or {"Accept": "text/html"}
        self.rfile = _Bytes(body)
        self.wfile = _Bytes()
        self.status = None
        self.sent_headers = {}

    def send_response(self, status):
        self.status = status

    def send_header(self, name, value):
        self.sent_headers[name.lower()] = value

    def end_headers(self):
        return


class _Bytes:
    def __init__(self, data=b""):
        self._data = data
        self.written = b""

    def read(self, n=-1):
        if n < 0:
            out, self._data = self._data, b""
            return out
        out, self._data = self._data[:n], self._data[n:]
        return out

    def write(self, data):
        self.written += data


@pytest.fixture()
def fake_upstream(monkeypatch):
    embed._reset_session_cache_for_tests()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FakeWorkspace)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv(
        "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM", f"http://127.0.0.1:{port}"
    )
    monkeypatch.setenv(
        "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET", _FakeWorkspace.bridge_secret
    )
    try:
        yield f"http://127.0.0.1:{port}"
    finally:
        server.shutdown()
        server.server_close()
        embed._reset_session_cache_for_tests()


def test_embed_proxy_mints_and_injects_session(fake_upstream):
    from types import SimpleNamespace

    handler = _Handler(path="/biggy-workspace/")
    parsed = SimpleNamespace(path="/biggy-workspace/", query="")
    assert embed.handle_biggy_workspace_embed(handler, parsed, "GET") is True
    assert handler.status == 200
    assert b"workspace-ok" in handler.wfile.written


def test_embed_proxy_session_probe_authenticated(fake_upstream):
    from types import SimpleNamespace

    handler = _Handler(
        path="/biggy-workspace/api/v1/session",
        headers={"Accept": "application/json"},
    )
    parsed = SimpleNamespace(path="/biggy-workspace/api/v1/session", query="")
    assert embed.handle_biggy_workspace_embed(handler, parsed, "GET") is True
    assert handler.status == 200
    payload = json.loads(handler.wfile.written.decode("utf-8"))
    assert payload["state"] == "authenticated"
    # Token must not leak into browser-facing URL path.
    assert "synthetic-owner-session-token" not in handler.path


def test_embed_unavailable_without_config(monkeypatch):
    from types import SimpleNamespace

    embed._reset_session_cache_for_tests()
    monkeypatch.delenv("HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM", raising=False)
    monkeypatch.delenv("HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET", raising=False)
    handler = _Handler(path="/biggy-workspace/")
    parsed = SimpleNamespace(path="/biggy-workspace/", query="")
    assert embed.handle_biggy_workspace_embed(handler, parsed, "GET") is True
    assert handler.status == 503
