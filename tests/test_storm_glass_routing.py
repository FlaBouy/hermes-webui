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
    build_gulf_storm_delivery,
    build_gulf_storm_weather_briefing,
    build_radar_view_model,
    fetch_nhc_current_storms,
    format_nhc_issuance_for_speech,
    parse_nhc_public_advisory,
    prioritize_gulf_storm_alerts,
    select_gulf_storm,
)
from api.biggy_pa_sources import _normalize_hal_weather
from api.biggy_myradar_embed import myradar_embed_status
from api.biggy_voice_route import (
    classify_turn_rules,
    is_explicit_myradar_request,
    is_explicit_radar_or_nowcoast_request,
    is_governed_weather_or_storm_request,
    should_use_fast_conversation_route,
)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "gulf_storm"

GULF_UTTERANCE = (
    "Hey Biggy, ask Argus to get me an update on the storm that's in the Gulf."
)
CORRECTION_UTTERANCE = "I said, Argus, get me a storm report."
CHAT_UTTERANCE = "How was your day?"


MYRADAR_UTTERANCES = (
    "Biggy, open MyRadar",
    "Argus, show me MyRadar",
    "Hey Biggy, pull up my radar for the Gulf",
)


def test_explicit_myradar_routes_governed_and_opens_in_gui(monkeypatch):
    def _nhc_forbidden():
        raise AssertionError("NHC should not run for explicit MyRadar")

    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_current_storms", _nhc_forbidden)
    for phrase in MYRADAR_UTTERANCES:
        assert is_explicit_myradar_request(phrase)
        assert is_governed_weather_or_storm_request(phrase)
        assert classify_turn_rules(phrase) == "web"
        assert not should_use_fast_conversation_route(phrase)
        assert not is_explicit_radar_or_nowcoast_request(phrase)
        delivery = build_gulf_storm_delivery(phrase)
        radar = delivery["radar_view_model"]
        assert radar["map_provider"] == "myradar"
        assert radar["auto_open_in_gui_dialog"] is True
        assert delivery.get("ok") is True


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


def test_landfall_parses_across_newline_with_us_abbreviation():
    raw = (
        "Isaias is forecast to make landfall along the northern U.S. Gulf Coast "
        "within the warning area late Friday or\nearly Saturday.\n"
    )
    parsed = parse_nhc_public_advisory(raw)
    landfall = str(parsed.get("landfall_timing") or "")
    assert "U.S." in landfall
    assert "early Saturday" in landfall or "early saturday" in landfall.lower()


def test_nhc_fixture_selects_gulf_storm_and_parses_advisory():
    storms = json.loads((FIXTURES / "nhc_current_storms.json").read_text(encoding="utf-8"))["activeStorms"]
    storm = select_gulf_storm(storms)
    assert storm and storm["name"] == "Isaias"
    advisory_text = (FIXTURES / "nhc_public_advisory.txt").read_text(encoding="utf-8")
    parsed = parse_nhc_public_advisory(advisory_text)
    assert parsed["max_wind_mph"] == 85
    assert parsed.get("mentions_bay_county") is True
    landfall = str(parsed.get("landfall_timing", ""))
    assert "landfall" in landfall.lower()
    assert "late Friday" in landfall or "late friday" in landfall.lower()
    assert "early Saturday" in landfall or "early saturday" in landfall.lower()
    assert "U.S." in landfall
    assert landfall.rstrip(".").endswith("Saturday") or "saturday" in landfall.lower()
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
    assert "late Friday" in spoken or "late friday" in spoken.lower()
    assert "T18:00:00" not in spoken and "2026-10-08T" not in spoken
    assert "Central" in spoken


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


def test_storm_delivery_does_not_auto_open_radar_dialog():
    delivery = build_gulf_storm_delivery(GULF_UTTERANCE)
    radar = delivery["radar_view_model"]
    assert radar["auto_open_in_gui_dialog"] is False


def test_explicit_nowcast_request_auto_opens_radar_once_in_view_model():
    delivery = build_gulf_storm_delivery("Biggy, open nowCOAST radar for the Gulf")
    assert delivery["radar_view_model"]["auto_open_in_gui_dialog"] is True
    assert is_explicit_radar_or_nowcoast_request("show me the weather radar") is True
    assert is_explicit_radar_or_nowcoast_request(GULF_UTTERANCE) is False
    assert not is_explicit_myradar_request(GULF_UTTERANCE)


LIVE_NOWCAST_UTTERANCE = "Biggy, open the Gulf NowCast radar in the GUI."


def test_live_nowcast_gui_utterance_sets_auto_open_in_view_model():
    assert is_explicit_radar_or_nowcoast_request(LIVE_NOWCAST_UTTERANCE) is True
    delivery = build_gulf_storm_delivery(LIVE_NOWCAST_UTTERANCE)
    assert delivery["radar_view_model"]["auto_open_in_gui_dialog"] is True


def test_ask_jarvis_handoff_scopes_by_correlation_and_live_nowcoast_fallback():
    root = Path(__file__).resolve().parents[1]
    brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    messages = (root / "static" / "messages.js").read_text(encoding="utf-8")
    handoff = brand.split("async function handoffTravelVisualsFromMessages", 1)[1].split(
        "window.__biggyHandoffTravelVisualsFromMessages", 1
    )[0]
    assert "corrFilter" in handoff
    assert "corrFilter && String(m._correlation_id || '') !== corrFilter" in handoff
    assert "__biggyTryLiveNowcoastAutoOpen" in brand
    assert "_ajScopedAssistant" in messages
    assert "__askArgusActiveCorrelation" in messages.split("_ajApplyFinalVisual", 1)[1][:1200]
    assert "_ajTryLiveNowcoastOpen" in messages
    mapjs = (root / "static" / "argus-nowcoast-map.js").read_text(encoding="utf-8")
    assert "global.document.dispatchEvent" in mapjs
    index = (root / "static" / "index.html").read_text(encoding="utf-8")
    assert "storm-glass-home-20261008-v10" in index
    assert "biggy_fast_voice_completion.js?v=storm-glass-home-20261008-v10" in index
    assert "messages.js?v=storm-glass-home-20261008-v11" in index
    for line in index.splitlines():
        if "biggy-brand" in line:
            assert "storm-glass-home" not in line
    assert "__BIGGY_BRAND_ASSET_TAG__" not in brand
    assert "BRAND_ASSET_VERSION" in brand
    assert "document.currentScript" in brand


def test_clean_home_suppresses_live_dialog_and_core_monitor():
    root = Path(__file__).resolve().parents[1]
    brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    live = (root / "static" / "biggy-live-dialog.js").read_text(encoding="utf-8")
    monitor = (root / "static" / "core-monitor.js").read_text(encoding="utf-8")
    assert "suppressBiggyStartupAsyncPanels" in brand
    assert "suppressBiggyStartupAsyncPanels();" in brand.split("function presentBiggyCleanHomeVisuals", 1)[1][:800]
    assert "hideForCleanHome" in live
    assert "stored === null ? false" in live
    assert live.rstrip().endswith("})();")
    assert "mount();" not in live.split("window.__biggyLiveDialogue", 1)[1]
    assert "stored === null ? false" in monitor
    assert "hideForCleanHome" in monitor
    assert "let overlayVisible = false" in monitor


def test_biggy_startup_home_blocks_historical_visual_hydration():
    root = Path(__file__).resolve().parents[1]
    brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    handoff = brand.split("async function handoffTravelVisualsFromMessages", 1)[1].split(
        "window.__biggyHandoffTravelVisualsFromMessages", 1
    )[0]
    reconcile = brand.split("async function reconcileActiveBiggySessionCompletion", 1)[1].split(
        "window.__biggyReconcileActiveSessionCompletion", 1
    )[0]
    assert "presentBiggyCleanHomeVisuals" in brand
    assert "closeBiggyOverlayDialogs" in brand
    assert "if (!liveCompletion && window.__biggyBootHydrationPhase) return false" in handoff
    assert "if (primeOnly || window.__biggyBootHydrationPhase) return false" in reconcile
    assert "__biggyBootHydrationPhase) return" in brand.split("function showDocumentProgress", 1)[1][:400]


def test_historical_auto_open_flag_ignored_without_live_completion_gate():
    root = Path(__file__).resolve().parents[1]
    brand = (root / "static" / "biggy-brand.js").read_text(encoding="utf-8")
    assert "shouldAutoOpenNowcoastDialog" in brand
    assert "liveCompletion" in brand
    assert "nowcoastAutoOpenedCorrelations" in brand


def test_myradar_gulf_embed_preset_matches_storm_glass_framing():
    from api.biggy_myradar_embed import myradar_embed_status

    status = myradar_embed_status()
    assert status["gulf_center"] == "25.5,-89.0"
    assert status["gulf_zoom"] == "5"
    assert status["layer"] in (
        None,
        "2minMRMSPrecipRate",
        "15minMRMSPrecipRate",
    )
    assert "time_control" in status
    assert "valid_time_note" in status
    assert "embed_key_configured" in status


def test_myradar_embed_reports_native_launch_only_for_loopback_handler():
    class _Loopback:
        client_address = ("127.0.0.1", 1)
        headers = {"Host": "127.0.0.1:8790"}

    class _Remote:
        client_address = ("192.168.0.50", 1)
        headers = {"Host": "192.168.0.15:8790"}

    assert myradar_embed_status(_Loopback()).get("native_launch_available") in {True, False}
    assert myradar_embed_status(_Remote()).get("native_launch_available") is False


def test_gulf_map_framing_constants():
    vm = build_radar_view_model()
    assert vm["gulf_extent"] == {
        "south": 19.0,
        "west": -100.0,
        "north": 32.0,
        "east": -78.0,
    }
    root = Path(__file__).resolve().parents[1]
    mapjs = (root / "static" / "argus-nowcoast-map.js").read_text(encoding="utf-8")
    assert "[[19, -100], [32, -78]]" in mapjs
    assert "[25.5, -89]" in mapjs
    assert "zoomSnap: 0.25" in mapjs
    assert "fitGulfBounds" in mapjs


def test_nowcoast_view_model_honest_sameorigin_no_iframe():
    vm = build_radar_view_model()
    assert vm["schema"] == "argus.nowcoast_view_model.v1"
    assert vm["embed_in_dom_iframe"] is False
    assert vm["embed_blocked"]["header"] == "X-Frame-Options: SAMEORIGIN"
    assert "z=5.67738" in vm["viewer_url"]
    assert vm.get("auto_present_gui_modal") is False
    assert vm.get("presentation") == "native_in_gui_dialog_below_rail"
    assert vm.get("catalog_url") == "/api/biggy/pa/nowcoast/catalog"
    assert vm.get("wms_proxy_url") == "/api/biggy/pa/nowcoast/wms"
    assert vm.get("auto_open_in_gui_dialog") is False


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


def test_alert_priority_prefers_hurricane_warning_over_rip_current():
    alerts = prioritize_gulf_storm_alerts([
        {"event": "Rip Current Statement", "headline": "Rip Current Statement for Texas", "area": "Kenedy Island"},
        {"event": "Hurricane Warning", "headline": "Hurricane Warning issued for Bay County", "area": "Bay County"},
    ])
    assert alerts[0]["event"] == "Hurricane Warning"


def test_transport_fallback_natural_storm_no_regex_shortcut_when_pa_core_disabled(monkeypatch):
    """Natural-language storm asks must not bypass GPT; PA-off uses briefing fallback."""
    from api.routes import _run_argus_with_transport_fallback

    briefing_called = {"n": 0}

    def _briefing(*_a, **_k):
        briefing_called["n"] += 1
        return {"ok": True, "transport": "governed_briefing_fallback", "reply": "brief"}

    result = _run_argus_with_transport_fallback(
        GULF_UTTERANCE,
        pa_core_enabled=False,
        biggy_ingress_ts=0.0,
        correlation_id="storm-fallback-corr",
        session_id="sess",
        try_pa_core=lambda *_a, **_k: None,
        try_briefing=_briefing,
    )
    assert briefing_called["n"] == 1
    assert result.get("transport") != "gulf_storm_direct_nhc"


def test_transport_explicit_ui_storm_direct_when_pa_core_disabled(monkeypatch):
    from api.routes import _run_argus_with_transport_fallback

    monkeypatch.setattr("api.argus_storm_report.fetch_nhc_current_storms", lambda: ([], False))
    monkeypatch.setattr("api.argus_storm_report._fetch_nws_gulf_alerts_once", lambda: ([], False))
    monkeypatch.setattr("api.argus_storm_report._optional_local_hazards_snapshot", lambda: None)

    def _briefing_should_not_run(*_a, **_k):
        raise AssertionError("try_briefing must not run for explicit UI storm launch")

    result = _run_argus_with_transport_fallback(
        "nowcoast://open",
        pa_core_enabled=False,
        biggy_ingress_ts=0.0,
        correlation_id="storm-ui-corr",
        session_id="sess",
        try_pa_core=lambda *_a, **_k: None,
        try_briefing=_briefing_should_not_run,
    )
    assert result.get("transport") == "gulf_storm_direct_nhc"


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
    assert 'data-testid="biggy-weather-nowcoast-primary"' in brand
    assert "openArgusNowcoastInGui" in brand
    assert (root / "static" / "argus-nowcoast-map.js").is_file()
    assert "biggy-nowcoast-below-rail" in css
    assert "/api/biggy/pa/nowcoast/catalog" in routes
    assert "/api/biggy/pa/nowcoast/wms" in routes
    assert 'handler.send_header("Content-Length", str(len(data)))' in routes.split("/api/biggy/pa/nowcoast/wms")[1][:800]
    assert "biggy-nowcoast-map-loading[hidden]" in css
    assert "biggy-nowcoast-sidepanel[hidden]" in css
    assert "/api/biggy/pa/gulf-storm-report" in routes
    assert "radar_view_model" in routes
    assert 'id="biggyWeatherMyradarBtn"' in brand
    assert 'openArgusMyradarInGui' in brand
    assert 'radarMapAutoOpenProvider' in brand
    assert 'window.location.href = href' not in brand.split('wireMyradarWeatherButton')[1].split('function wireNowcoast')[0]
    mapjs = (root / "static" / "argus-nowcoast-map.js").read_text(encoding="utf-8")
    assert "TIME=undefined" not in mapjs
    assert "opts.time || undefined" not in mapjs
    assert "sanitizeWmsTileUrl" in mapjs
    assert "nowcoastWms" in mapjs
    assert 'static/argus-myradar-dialog.js' in brand
    myradarjs = (root / "static" / "argus-myradar-dialog.js").read_text(encoding="utf-8")
    assert "myradar-native-launch" in myradarjs
    assert "myradar://open" not in myradarjs
    assert "biggyMyradarOpenNowcoast" in myradarjs
    assert "clientAllowsNativeMyradarLaunch" in myradarjs
    assert "ArgusMyradarDialog.close" in myradarjs
    assert "biggy-weather-radar-row" in css
    messages = (root / "static" / "messages.js").read_text(encoding="utf-8")
    assert "_streamJustFinished" in messages
    assert "liveCompletion:true" in messages.replace(" ", "")
    assert "__biggyOpenArgusNowcoastInGui" in brand
    assert "/api/biggy/pa/myradar-native-launch" in routes
    assert "updateLayerTimeLabels" in mapjs
    assert '`<button type="button" class="biggy-weather-radar-link" id="biggyWeatherNowcoastBtn"' in brand


@pytest.mark.integration
def test_live_nhc_current_storms_reachable():
    storms, failed = fetch_nhc_current_storms()
    assert failed is False
    assert isinstance(storms, list)
