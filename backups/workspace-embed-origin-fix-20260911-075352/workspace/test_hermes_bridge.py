"""Hermes GUI ↔ Workspace short-lived owner session bridge (S2S)."""

from __future__ import annotations

import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from http.cookies import SimpleCookie
from pathlib import Path

from biggy_workspace.app import create_app_state, serve
from biggy_workspace.auth import SESSION_COOKIE_NAME, load_hermes_bridge_secret, load_hermes_embed_origins
from biggy_workspace.auth import AuthConfigError


CRED = "local-foundation-test-credential"
OWNER_PW = "owner-controlled-test-pw"
BRIDGE = "hermes-bridge-test-secret"
HERMES_ORIGIN = "https://smedley.example.ts.net"
DEV_ONLY = CRED


def _env(**extra: str) -> dict[str, str]:
    env = {"BIGGY_WORKSPACE_DEV_CREDENTIAL": CRED}
    env.update(extra)
    return env


def _cookie_header(set_cookie: str | None) -> str:
    jar = SimpleCookie()
    if set_cookie:
        jar.load(set_cookie)
    return "; ".join(f"{m.key}={m.value}" for m in jar.values())


class HermesBridgeConfigTests(unittest.TestCase):
    def test_bridge_secret_optional_and_validated(self) -> None:
        self.assertIsNone(load_hermes_bridge_secret({}))
        with self.assertRaises(AuthConfigError):
            load_hermes_bridge_secret({"BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET": "short"})
        self.assertEqual(
            load_hermes_bridge_secret({"BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET": BRIDGE}),
            BRIDGE,
        )

    def test_embed_origins_parse_exact_https(self) -> None:
        self.assertEqual(load_hermes_embed_origins({}), frozenset())
        origins = load_hermes_embed_origins(
            {"BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS": f"{HERMES_ORIGIN}, https://other.example.ts.net"}
        )
        self.assertEqual(origins, frozenset({HERMES_ORIGIN, "https://other.example.ts.net"}))
        with self.assertRaises(AuthConfigError):
            load_hermes_embed_origins({"BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS": "http://insecure.example"})


class HermesBridgeHttpTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmpdir = tempfile.TemporaryDirectory()
        self.db_path = Path(self._tmpdir.name) / "workspace.sqlite3"
        self.state = create_app_state(
            db_path=self.db_path,
            environ=_env(
                BIGGY_WORKSPACE_OWNER_CREDENTIAL=OWNER_PW,
                BIGGY_WORKSPACE_HOST="127.0.0.1",
                BIGGY_WORKSPACE_PORT="0",
                BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET=BRIDGE,
                BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS=HERMES_ORIGIN,
            ),
        )
        self.server = serve(self.state)
        self.port = self.server.server_address[1]
        self.state.port = self.port
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self._thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self._tmpdir.cleanup()

    def _request(self, method, path, *, body=None, headers=None):
        conn = HTTPConnection("127.0.0.1", self.port, timeout=5)
        hdrs = dict(headers or {})
        payload = None
        if body is not None:
            payload = json.dumps(body).encode("utf-8")
            hdrs.setdefault("Content-Type", "application/json")
        conn.request(method, path, body=payload, headers=hdrs)
        resp = conn.getresponse()
        raw = resp.read()
        data = json.loads(raw.decode("utf-8") or "{}")
        conn.close()
        return resp.status, data, resp.getheader("Set-Cookie")

    def test_bridge_refuses_missing_and_wrong_secret(self) -> None:
        status, data, _ = self._request("POST", "/api/v1/session/hermes-bridge", body={})
        self.assertEqual(status, 401)
        self.assertEqual(data["error"], "unauthorized")

        status, data, _ = self._request(
            "POST",
            "/api/v1/session/hermes-bridge",
            body={},
            headers={"Authorization": f"Bearer {DEV_ONLY}", "X-Biggy-Client": "api"},
        )
        self.assertEqual(status, 401)
        self.assertEqual(data["error"], "unauthorized")

    def test_bridge_mints_session_usable_as_owner_cookie(self) -> None:
        status, data, set_cookie = self._request(
            "POST",
            "/api/v1/session/hermes-bridge",
            body={},
            headers={"Authorization": f"Bearer {BRIDGE}", "X-Biggy-Client": "api"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(data["state"], "authenticated")
        self.assertIn("session_token", data)
        self.assertGreaterEqual(int(data["ttl_seconds"]), 1)
        # Token is for Hermes S2S inject — not a browser Set-Cookie on this path.
        self.assertIsNone(set_cookie)
        token = data["session_token"]
        self.assertNotIn(token, ("", BRIDGE, OWNER_PW, CRED))

        status, probe, _ = self._request(
            "GET",
            "/api/v1/session",
            headers={"Cookie": f"{SESSION_COOKIE_NAME}={token}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(probe["state"], "authenticated")

        status, today, _ = self._request(
            "GET",
            "/api/v1/today",
            headers={"Cookie": f"{SESSION_COOKIE_NAME}={token}"},
        )
        self.assertEqual(status, 200)
        self.assertIn("open_tasks", today)

    def test_bridge_refuses_foreign_origin(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/v1/session/hermes-bridge",
            body={},
            headers={
                "Authorization": f"Bearer {BRIDGE}",
                "Origin": "https://evil.example",
            },
        )
        self.assertEqual(status, 403)
        self.assertEqual(data["error"], "origin_refused")

    def test_embed_origin_allows_mutated_planner_write(self) -> None:
        status, data, _ = self._request(
            "POST",
            "/api/v1/session/hermes-bridge",
            body={},
            headers={"Authorization": f"Bearer {BRIDGE}", "X-Biggy-Client": "api"},
        )
        token = data["session_token"]
        status, created, _ = self._request(
            "POST",
            "/api/v1/tasks",
            body={"title": "bridge-synthetic-task", "priority": "normal"},
            headers={
                "Cookie": f"{SESSION_COOKIE_NAME}={token}",
                "Origin": HERMES_ORIGIN,
                "Content-Type": "application/json",
            },
        )
        self.assertEqual(status, 201)
        self.assertEqual(created["task"]["title"], "bridge-synthetic-task")

    def test_bridge_disabled_when_secret_unset(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        try:
            state = create_app_state(
                db_path=Path(tmp.name) / "db.sqlite3",
                environ=_env(
                    BIGGY_WORKSPACE_OWNER_CREDENTIAL=OWNER_PW,
                    BIGGY_WORKSPACE_HOST="127.0.0.1",
                    BIGGY_WORKSPACE_PORT="0",
                ),
            )
            server = serve(state)
            port = server.server_address[1]
            state.port = port
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                conn = HTTPConnection("127.0.0.1", port, timeout=5)
                conn.request(
                    "POST",
                    "/api/v1/session/hermes-bridge",
                    body=b"{}",
                    headers={
                        "Authorization": f"Bearer {BRIDGE}",
                        "Content-Type": "application/json",
                        "X-Biggy-Client": "api",
                    },
                )
                resp = conn.getresponse()
                data = json.loads(resp.read().decode("utf-8"))
                conn.close()
                self.assertEqual(resp.status, 503)
                self.assertEqual(data["error"], "bridge_not_configured")
            finally:
                server.shutdown()
                server.server_close()
        finally:
            tmp.cleanup()


class HermesEmbedAssetTests(unittest.TestCase):
    def test_index_uses_relative_static_assets(self) -> None:
        html = (Path(__file__).resolve().parents[1] / "biggy_workspace/static/index.html").read_text()
        self.assertIn('href="static/app.css"', html)
        self.assertIn('src="static/app.js"', html)
        self.assertNotIn('href="/static/app.css"', html)

    def test_app_js_prefixes_api_when_embedded(self) -> None:
        js = (Path(__file__).resolve().parents[1] / "biggy_workspace/static/app.js").read_text()
        self.assertIn("const EMBED_ROOT", js)
        self.assertIn("function apiUrl(path)", js)
        self.assertIn("apiUrl(path)", js)
        self.assertIn("Boolean(EMBED_ROOT)", js)


if __name__ == "__main__":
    unittest.main()
