"""MyRadar native launch — localhost-only POST."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from api.biggy_myradar_native import (
    MYRADAR_APP_PATH,
    launch_installed_myradar_gui,
    myradar_native_launch_allowed,
)


class _LoopbackHandler:
    def __init__(self, host: str = "127.0.0.1:8790", peer: str = "127.0.0.1"):
        self.client_address = (peer, 54321)
        self.headers = {"Host": host}


def test_native_launch_allowed_loopback_host():
    assert myradar_native_launch_allowed(_LoopbackHandler()) is True
    assert myradar_native_launch_allowed(_LoopbackHandler(host="localhost:8790")) is True


def test_native_launch_denied_remote_peer():
    handler = _LoopbackHandler(peer="192.168.0.50")
    assert myradar_native_launch_allowed(handler) is False


def test_native_launch_denied_lan_host_header():
    handler = _LoopbackHandler(host="192.168.0.15:8790")
    assert myradar_native_launch_allowed(handler) is False


def test_launch_installed_myradar_gui_requests_open(monkeypatch, tmp_path):
    app = tmp_path / "MyRadar.app"
    app.mkdir()
    open_bin = tmp_path / "open"
    open_bin.write_text("", encoding="utf-8")
    monkeypatch.setattr("api.biggy_myradar_native.MYRADAR_APP_PATH", app)
    monkeypatch.setattr("api.biggy_myradar_native._OPEN_BIN", open_bin)
    monkeypatch.setattr("api.biggy_myradar_native.sys.platform", "darwin")
    run = MagicMock(return_value=MagicMock(returncode=0))
    monkeypatch.setattr("api.biggy_myradar_native.subprocess.run", run)
    payload = launch_installed_myradar_gui()
    assert payload["ok"] is True
    assert payload["status"] == "launch_requested"
    assert payload["physical_verified"] is False
    run.assert_called_once()
    args = run.call_args[0][0]
    assert args[0] == str(open_bin)
    assert args[1] == "-a"
    assert args[2] == str(app)
    assert run.call_args[1]["shell"] is False
    assert run.call_args[1]["timeout"] == 5.0


def test_launch_missing_app(monkeypatch, tmp_path):
    monkeypatch.setattr("api.biggy_myradar_native.MYRADAR_APP_PATH", tmp_path / "missing.app")
    monkeypatch.setattr("api.biggy_myradar_native.sys.platform", "darwin")
    payload = launch_installed_myradar_gui()
    assert payload["ok"] is False
    assert payload["status"] == "app_not_found"


def test_routes_post_myradar_native_launch_loopback(monkeypatch):
    from urllib.parse import urlparse

    from api import routes

    class _Handler:
        def __init__(self):
            self.client_address = ("127.0.0.1", 1)
            self.headers = {"Host": "127.0.0.1:8790"}
            self.status = None
            self.sent_headers = []
            self.body = bytearray()
            self.wfile = self

        def send_response(self, status):
            self.status = status

        def send_header(self, name, value):
            self.sent_headers.append((name, value))

        def end_headers(self):
            pass

        def write(self, data):
            self.body.extend(data)

    monkeypatch.setattr(
        "api.biggy_myradar_native.launch_installed_myradar_gui",
        lambda: {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": True,
            "status": "launch_requested",
            "physical_verified": False,
        },
    )
    handler = _Handler()
    parsed = urlparse("/api/biggy/pa/myradar-native-launch")
    assert routes.handle_post(handler, parsed) is None
    assert handler.status == 200
    import json

    payload = json.loads(handler.body.decode("utf-8"))
    assert payload["status"] == "launch_requested"
