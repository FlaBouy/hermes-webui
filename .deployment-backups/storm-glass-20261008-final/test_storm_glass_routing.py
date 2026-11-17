"""Regression: Gulf storm (NHC), nowCOAST UI, routing, and speech."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from api.argus_route import build_weather_briefing_spoken, is_argus_command, try_argus_pa_core
from api.argus_storm_report import (
    _alerts_from_geojson,
    _freshness_label,
    _gulf_state_from_alert,
    apply_gulf_storm_to_pa_response,
    build_gulf_storm_weather_briefing,
    build_radar_view_model,
    fetch_nhc_current_storms,
    parse_nhc_public_advisory,
    select_gulf_storm,
)
from api.biggy_pa_sources import _normalize_hal_weather
from api.biggy_voice_route import (
    classify_turn_rules,
    is_governed_weather_or_storm_request,
    should_use_fast_conversation_route,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gulf_storm"

GULF_UTTERANCE = (
    "Hey Biggy, ask Argus to get me an update on the storm that's in the Gulf."
)
CORRECTION_UTTERANCE = "I said, Argus, get me a storm report."
CHAT_UTTERANCE = "How was your day?"


def test_gulf_storm_utterances_route_to_web_not_fast_chat():
    assert is_governed_weather_or_storm_request(GULF_UTTERANCE)
    assert classify_turn_rules(GULF_UTTERANCE) == "web"
    assert not should_use_fast_conversation_route(GULF_UTTERANCE)


def test_correction_argus_storm_hard_bind():
    assert is_argus_command(CORRECTION_UTTERANCE)
    assert is_governed_weather_or_storm_request(CORRECTION_UTTERANCE)
    assert not should_use_fast_conversation_route(CORRECTION_UTTERANCE)


def test_ordinary_chat_stays_conversation_lane():
    assert not is_governed_weather_or_storm_request(CHAT_UTTERANCE)
    assert classify_turn_rules(CHAT_UTTERANCE) == "chat"
    assert should_use_fast_conversation_route(CHAT_UTTERANCE)


def test_hal_adapter_retains_tropical_without_relabeling_as_nhc():
    payload = {
        "updated": "2026-10-08T17:41:05Z",
        "location": "Lynn Haven, FL",
        "current": {"temp": 81, "cond": "Mostly Cloudy"},
        "forecast": [{"day": "Friday", "hi": 77, "lo": 68, "pop": 94, "short": "Tropical Storm Conditions Expected"}],
        "tropical": {"areas": [{"loc": "Isaias", "basin": "Gulf", "cat": "HU"}]},
        "alerts": None,
    }
    norm = _normalize_hal_weather(payload, "32444")
    assert norm["tropical"]["areas"][0]["loc"] == "Isaias"
    assert norm["alerts_missing"] is True


def test_nhc_fixture_selects_gulf_storm_and_parses_advisory():
    storms = json.loads((FIXTURES / "nhc_current_storms.json").read_text(encoding="utf-8"))["activeStorms"]
    storm = select_gulf_storm(storms)
    assert storm and storm["name"] == "Isaias"
    advisory_text = (FIXTURES / "nhc_public_advisory.txt").read_text(encoding="utf-8")
    parsed = parse_nhc_public_advisory(advisory_text)
    assert parsed["max_wind_mph"] == 85
    assert parsed.get("mentions_bay_county") is True
    assert "landfall" in str(parsed.get("landfall_timing", "")).lower()
    assert any("Ocean Springs" in w for w in (parsed.get("warnings") or []))
    assert "Ocean Springs" in str(parsed.get("storm_surge_ft", ""))


def test_nhc_briefing_uses_official_issuance_not_local_temp():
    storms = json.loads((FIXTURES / "nhc_current_storms.json").read_text(encoding="utf-8"))["activeStorms"]
    storm = select_gulf_storm(storms)
    advisory = parse_nhc_public_advisory((FIXTURES / "nhc_public_advisory.txt").read_text(encoding="utf-8"))
    advisory["url"] = storm["publicAdvisory"]["url"]
    advisory["issuance"] = storm["publicAdvisory"]["issuance"]
    briefing = build_gulf_storm_weather_briefing(
        storm=storm,
        advisory=advisory,
        advisory_issuance=storm["publicAdvisory"]["issuance"],
        nhc_failed=False,
        advisory_failed=False,
        nws_alerts=[{"headline": "Hurricane Warning for Bay County", "event": "Hurricane Warning"}],
        alerts_failed=False,
        local_hazards={"schema": "biggy.pa.local_hazards.v1", "zip": "32444"},
    )
    assert briefing["briefing_kind"] == "gulf_storm_report"
    assert briefing["nhc"]["name"] == "Isaias"
    assert briefing["currents"].get("temp_f") is None
    assert briefing["local_hazards"]["zip"] == "32444"
    spoken = build_weather_briefing_spoken(briefing)
    assert "85" in spoken or "eighty" in spoken.lower() or "85 miles" in spoken
    assert "Isaias" in spoken
    assert "Bay County" in spoken or "Hurricane Warning" in spoken
    assert "Lynn Haven" not in spoken


def test_no_active_gulf_storm_reports_error_not_fake_forecast(monkeypatch):
    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_current_storms", lambda: ([], False))
    monkeypatch.setattr("api.argus_storm_report._fetch_nws_gulf_alerts_once", lambda: ([], True))
    monkeypatch.setattr("api.argus_storm_report._optional_local_hazards_snapshot", lambda: None)
    spoken, briefing, radar = apply_gulf_storm_to_pa_response(
        objective=GULF_UTTERANCE,
        spoken="I loaded the destination forecast for Lynn Haven, FL on the weather card.",
        weather_briefing=None,
    )
    assert briefing["outcome"] == "no_active_storm"
    assert briefing["provenance"]["nhc_fetch_failed"] is False
    assert "Lynn Haven" not in spoken
    assert radar and radar.get("embed_in_dom_iframe") is False


def test_unreachable_nhc_marks_partial_or_error(monkeypatch):
    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_current_storms", lambda: ([], True))
    monkeypatch.setattr("api.argus_storm_report._fetch_nws_gulf_alerts_once", lambda: ([], True))
    monkeypatch.setattr("api.argus_storm_report._optional_local_hazards_snapshot", lambda: None)
    _, briefing, _ = apply_gulf_storm_to_pa_response(
        objective=GULF_UTTERANCE,
        spoken="",
        weather_briefing=None,
    )
    assert briefing["provenance"]["nhc_fetch_failed"] is True


def test_nowcoast_view_model_honest_sameorigin_no_iframe():
    vm = build_radar_view_model()
    assert vm["schema"] == "argus.nowcoast_view_model.v1"
    assert vm["embed_in_dom_iframe"] is False
    assert vm["embed_blocked"]["header"] == "X-Frame-Options: SAMEORIGIN"
    assert "z=5.67738" in vm["viewer_url"]
    assert vm.get("auto_present_gui_modal") is False


def test_nws_alert_keeps_bay_county_via_geocode_not_state_name_in_area_desc():
    props = {
        "event": "Hurricane Warning",
        "headline": "Hurricane Warning issued for Bay County",
        "areaDesc": "Bay County",
        "geocode": {"UGC": ["FLZ112"], "SAME": ["012007"]},
        "description": "Hurricane conditions expected.",
    }
    assert _gulf_state_from_alert(props) is True
    alerts = _alerts_from_geojson(
        {"features": [{"properties": props}]},
        source_url="https://api.weather.gov/alerts/active?area=FL",
    )
    assert alerts and "Bay County" in alerts[0]["area"]


def test_stale_advisory_outcome_distinct_from_ok():
    storms = json.loads((FIXTURES / "nhc_current_storms.json").read_text(encoding="utf-8"))["activeStorms"]
    storm = select_gulf_storm(storms)
    advisory = parse_nhc_public_advisory((FIXTURES / "nhc_public_advisory.txt").read_text(encoding="utf-8"))
    advisory["issuance"] = "2020-01-01T12:00:00Z"
    briefing = build_gulf_storm_weather_briefing(
        storm=storm,
        advisory=advisory,
        advisory_issuance=advisory["issuance"],
        nhc_failed=False,
        advisory_failed=False,
        nws_alerts=[],
        alerts_failed=False,
        local_hazards=None,
    )
    assert briefing["outcome"] == "stale"
    assert _freshness_label(advisory["issuance"]) == "stale"


def test_try_argus_pa_core_storm_bypasses_pa_token_and_n8n(monkeypatch):
    monkeypatch.setattr("api.argus_route._pa_core_token", lambda: None)
    calls = {"urlopen": 0}

    def _boom(*_a, **_k):
        calls["urlopen"] += 1
        raise AssertionError("n8n should not run for governed Gulf storm")

    monkeypatch.setattr("urllib.request.urlopen", _boom)
    storms = json.loads((FIXTURES / "nhc_current_storms.json").read_text(encoding="utf-8"))["activeStorms"]
    storm = select_gulf_storm(storms)
    advisory_text = (FIXTURES / "nhc_public_advisory.txt").read_text(encoding="utf-8")

    def _storms():
        return storms, False

    def _advisory(_storm):
        parsed = parse_nhc_public_advisory(advisory_text)
        parsed["url"] = _storm["publicAdvisory"]["url"]
        parsed["issuance"] = _storm["publicAdvisory"]["issuance"]
        return parsed, _storm["publicAdvisory"]["issuance"], False

    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_current_storms", _storms)
    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_public_advisory", _advisory)
    monkeypatch.setattr("api.argus_storm_report._fetch_nws_gulf_alerts_once", lambda: ([], False))
    monkeypatch.setattr("api.argus_storm_report._optional_local_hazards_snapshot", lambda: None)

    result = try_argus_pa_core(GULF_UTTERANCE, correlation_id="storm-test-corr")
    assert calls["urlopen"] == 0
    assert result.get("transport") == "gulf_storm_direct_nhc"
    assert result.get("ok") is True
    assert result.get("weather_briefing", {}).get("briefing_kind") == "gulf_storm_report"
    assert "Isaias" in str(result.get("spoken_text") or "")


def test_weather_card_nowcast_button_and_dialog_contract():
    root = Path(__file__).resolve().parents[1]
    brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    css = (root / "static" / "biggy-brand.css").read_text(encoding="utf-8")
    routes = (root / "api" / "routes.py").read_text(encoding="utf-8")
    assert 'id="biggyWeatherNowcoastBtn"' in brand
    assert 'data-testid="biggy-weather-nowcoast"' in brand
    assert "NOWCOAST_GULF_PRESET_URL" in brand
    assert "openNowcoastControlledWindow" in brand
    assert "biggy-nowcoast-dialog" in css
    assert "/api/biggy/pa/gulf-storm-report" in routes
    assert "radar_view_model" in routes
    assert 'Open MyRadar</a>` +\n      `<button type="button" class="biggy-weather-radar-link" id="biggyWeatherNowcoastBtn"' in brand


@pytest.mark.integration
def test_live_nhc_current_storms_reachable():
    storms, failed = fetch_nhc_current_storms()
    assert failed is False
    assert isinstance(storms, list)
