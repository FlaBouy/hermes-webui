"""Warthog Tailscale Serve device allowlist — production classify_tailscale_serve (private plists)."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

HERMES_ROOT = Path("/Users/rick/hermes-webui")
sys.path.insert(0, str(HERMES_ROOT))

from api.local_trust import classify_tailscale_serve

WARTHOG_V4 = "100.81.92.81"
WARTHOG_V6 = "fd7a:115c:a1e0::435:5c52"

TRUST_ENV_KEYS = (
    "HERMES_WEBUI_TRUST_TAILSCALE_SERVE",
    "HERMES_WEBUI_TAILSCALE_SERVE_HOSTS",
    "HERMES_WEBUI_TAILSCALE_SERVE_OWNERS",
    "HERMES_WEBUI_TAILSCALE_SERVE_DEVICES",
)

REPAIR_DIR = Path(__file__).resolve().parent
PREIMAGE_NAME = "ai.biggy.webui.plist.preimage-20261010T0446CDT"
CANDIDATE_NAME = "ai.biggy.webui.plist.candidate-20261010T0446CDT"


class _ServeHeaders:
    def __init__(self, mapping: dict[str, str]) -> None:
        self._values = {str(k).strip().lower(): str(v) for k, v in mapping.items()}

    def get(self, name: str, default: str = "") -> str:
        return self._values.get(str(name).strip().lower(), default)

    def get_all(self, name: str) -> list[str]:
        value = self.get(name)
        return [value] if value else []

    def keys(self):
        return self._values.keys()


class _ServeHandler:
    def __init__(self, peer: str, headers: dict[str, str]) -> None:
        self.client_address = (peer, 0)
        self.headers = _ServeHeaders(headers)


def _trust_env_from_plist(path: Path) -> dict[str, str]:
    import plistlib

    with path.open("rb") as handle:
        data = plistlib.load(handle)
    env = data.get("EnvironmentVariables") or {}
    out = {key: str(env.get(key, "")).strip() for key in TRUST_ENV_KEYS}
    missing = [key for key, value in out.items() if not value]
    if missing:
        raise AssertionError(f"plist missing trust keys: {missing} ({path.name})")
    return out


def _apply_trust_env(monkeypatch: pytest.MonkeyPatch, env: dict[str, str]) -> None:
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def _valid_serve_headers(
    env: dict[str, str],
    *,
    client_ip: str,
    owner_login: str | None = None,
    host: str | None = None,
    proto: str = "https",
    extra: dict[str, str] | None = None,
) -> dict[str, str]:
    owners = [t.strip() for t in env["HERMES_WEBUI_TAILSCALE_SERVE_OWNERS"].split(",") if t.strip()]
    hosts = [t.strip() for t in env["HERMES_WEBUI_TAILSCALE_SERVE_HOSTS"].split(",") if t.strip()]
    login = owner_login if owner_login is not None else owners[0]
    serve_host = host if host is not None else hosts[0]
    headers = {
        "Host": serve_host,
        "X-Forwarded-Proto": proto,
        "Tailscale-User-Login": login,
        "X-Forwarded-For": client_ip,
    }
    if extra:
        headers.update(extra)
    return headers


@pytest.fixture(scope="module")
def preimage_env() -> dict[str, str]:
    path = REPAIR_DIR / PREIMAGE_NAME
    if not path.is_file():
        pytest.skip(f"private preimage missing: {path}")
    return _trust_env_from_plist(path)


@pytest.fixture(scope="module")
def candidate_env() -> dict[str, str]:
    path = REPAIR_DIR / CANDIDATE_NAME
    if not path.is_file():
        pytest.skip(f"private candidate missing: {path}")
    return _trust_env_from_plist(path)


def test_preimage_device_list_excludes_warthog(preimage_env: dict[str, str]) -> None:
    devices = {
        t.strip().lower()
        for t in preimage_env["HERMES_WEBUI_TAILSCALE_SERVE_DEVICES"].replace(";", ",").split(",")
        if t.strip()
    }
    assert WARTHOG_V4.lower() not in devices
    assert WARTHOG_V6.lower() not in devices


def test_candidate_device_list_includes_warthog_only_as_addition(
    preimage_env: dict[str, str],
    candidate_env: dict[str, str],
) -> None:
    def tokens(raw: str) -> list[str]:
        return [t.strip() for t in raw.replace(";", ",").split(",") if t.strip()]

    old = tokens(preimage_env["HERMES_WEBUI_TAILSCALE_SERVE_DEVICES"])
    new = tokens(candidate_env["HERMES_WEBUI_TAILSCALE_SERVE_DEVICES"])
    assert set(new) - set(old) == {WARTHOG_V4, WARTHOG_V6}
    assert set(old).issubset(set(new))


def test_classify_preimage_denies_warthog_v4(monkeypatch: pytest.MonkeyPatch, preimage_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, preimage_env)
    handler = _ServeHandler("127.0.0.1", _valid_serve_headers(preimage_env, client_ip=WARTHOG_V4))
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-device-rejected"


def test_classify_preimage_denies_warthog_v6(monkeypatch: pytest.MonkeyPatch, preimage_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, preimage_env)
    handler = _ServeHandler("127.0.0.1", _valid_serve_headers(preimage_env, client_ip=WARTHOG_V6))
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-device-rejected"


def test_classify_candidate_admits_warthog_v4(monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler("127.0.0.1", _valid_serve_headers(candidate_env, client_ip=WARTHOG_V4))
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is True
    assert decision["reason"] == "tailscale-serve-owner-device"
    assert decision["peer"] == WARTHOG_V4


def test_classify_candidate_admits_warthog_v6(monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler("127.0.0.1", _valid_serve_headers(candidate_env, client_ip=WARTHOG_V6))
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is True
    assert decision["reason"] == "tailscale-serve-owner-device"
    assert decision["peer"].lower() == WARTHOG_V6.lower()


def test_classify_rejects_wrong_owner(monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler(
        "127.0.0.1",
        _valid_serve_headers(candidate_env, client_ip=WARTHOG_V4, owner_login="not-owner@example.com"),
    )
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-owner-rejected"


def test_classify_rejects_wrong_host(monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler(
        "127.0.0.1",
        _valid_serve_headers(candidate_env, client_ip=WARTHOG_V4, host="evil.example.com"),
    )
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-host-rejected"


def test_classify_rejects_non_https(monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler(
        "127.0.0.1",
        _valid_serve_headers(candidate_env, client_ip=WARTHOG_V4, proto="http"),
    )
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-not-https"


def test_classify_rejects_ambiguous_forwarded_header(
    monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]
) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler(
        "127.0.0.1",
        _valid_serve_headers(
            candidate_env,
            client_ip=WARTHOG_V4,
            extra={"Forwarded": "for=100.81.92.81"},
        ),
    )
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-ambiguous-proxy"


def test_classify_rejects_nonloopback_backend_socket(
    monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]
) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler("192.168.0.50", _valid_serve_headers(candidate_env, client_ip=WARTHOG_V4))
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-nonloopback-backend"


def test_classify_rejects_unknown_device_on_candidate(
    monkeypatch: pytest.MonkeyPatch, candidate_env: dict[str, str]
) -> None:
    _apply_trust_env(monkeypatch, candidate_env)
    handler = _ServeHandler(
        "127.0.0.1",
        _valid_serve_headers(candidate_env, client_ip="203.0.113.50"),
    )
    decision = classify_tailscale_serve(handler)
    assert decision["trusted"] is False
    assert decision["reason"] == "tailscale-serve-device-rejected"
