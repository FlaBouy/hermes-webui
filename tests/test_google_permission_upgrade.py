"""The Calendar panel offers one Google reconnect when the sign-in works but lacks a permission the gate now asks for."""

import json
from pathlib import Path

import pytest

from api import biggy_pa_sources as S


ROOT = Path(__file__).resolve().parents[1]
BRAND = (ROOT / "static" / "biggy-brand.js").read_text(encoding="utf-8")
P = "https://www.googleapis.com/auth/"


@pytest.fixture
def home(tmp_path, monkeypatch):
    scripts = tmp_path / "skills" / "productivity" / "google-workspace" / "scripts"
    scripts.mkdir(parents=True)
    (scripts / "google_api.py").write_text("", encoding="utf-8")
    (tmp_path / "google_client_secret.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("HERMES_HOME", str(tmp_path))
    monkeypatch.setattr(S, "_GATE_SCOPES", (-1.0, ()))

    def write(asked, granted):
        body = "import os\nSCOPES = [\n" + "".join(f'    "{P}{s}",\n' for s in asked) + "]\nraise SystemExit('must never be executed')\n"
        (scripts / "setup.py").write_text(body, encoding="utf-8")
        if granted is not None:
            (tmp_path / "google_token.json").write_text(json.dumps({"scopes": [P + s for s in granted], "token": "secret-value"}), encoding="utf-8")
        monkeypatch.setattr(S, "_GATE_SCOPES", (-1.0, ()))

    return write


def test_nothing_to_upgrade_when_the_approval_covers_everything(home):
    home(["gmail.readonly", "contacts.readonly"], ["gmail.readonly", "contacts.readonly"])
    payload = S._connection_payload()
    assert payload["connected"] is True and payload["permission_upgrade"] == []


def test_a_newly_asked_permission_is_named_in_plain_words(home):
    home(["gmail.readonly", "contacts.readonly", "contacts"], ["gmail.readonly", "contacts.readonly"])
    payload = S._connection_payload()
    assert payload["permission_upgrade"] == ["add and label contacts"]
    assert "secret-value" not in json.dumps(payload) and "googleapis" not in json.dumps(payload["permission_upgrade"])


def test_an_unknown_permission_still_gets_a_short_name(home):
    home(["gmail.readonly", "tasks"], ["gmail.readonly"])
    assert S._permission_upgrade() == ["tasks"]


def test_no_upgrade_is_offered_without_a_sign_in_or_a_readable_list(home, tmp_path, monkeypatch):
    home(["gmail.readonly", "contacts"], None)
    payload = S._connection_payload()
    assert payload["connected"] is False and payload["permission_upgrade"] == []
    home(["gmail.readonly"], ["gmail.readonly"])
    (tmp_path / "skills" / "productivity" / "google-workspace" / "scripts" / "setup.py").write_text("SCOPES = [", encoding="utf-8")
    monkeypatch.setattr(S, "_GATE_SCOPES", (-1.0, ()))
    assert S._permission_upgrade() == []


def test_panel_offers_the_same_reconnect_in_both_places():
    assert BRAND.count("operatorButton('Reconnect Google', 'primary')") == 1
    assert BRAND.count("googleReconnectButton(panel, dlg)") == 3
    assert "Google sign-in needs one more approval." in BRAND
    assert "calendar.permission_upgrade" in BRAND
