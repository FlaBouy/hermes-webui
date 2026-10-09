"""Weather-card contracts for Biggy's persistent PA rail."""

import json
from pathlib import Path

import pytest

from api import biggy_pa_sources as sources


ROOT = Path(__file__).resolve().parents[1]
BRAND = (ROOT / "static" / "biggy-brand.js").read_text(encoding="utf-8")
CSS = (ROOT / "static" / "biggy-brand.css").read_text(encoding="utf-8")
ROUTES = (ROOT / "api" / "routes.py").read_text(encoding="utf-8")


def _clear_weather_state() -> None:
    with sources._LOCK:
        sources._CACHE.clear()
        sources._WEATHER_LAST_GOOD.clear()


def test_default_zip_uses_the_same_normalized_hal_weather_feed(monkeypatch):
    _clear_weather_state()

    def fake_json(url, **_kwargs):
        assert url == sources._HAL_WEATHER_URL
        return {
            "updated": "2026-08-25T08:00:00-05:00",
            "location": "Lynn Haven, FL",
            "current": {"temp": 76, "cond": "Clear"},
            "forecast": [
                {"day": day, "hi": 90, "lo": 72, "pop": 20, "short": "Sunny"}
                for day in ("Tue", "Wed", "Thu", "Fri", "Sat")
            ],
        }

    monkeypatch.setattr(sources, "_weather_json", fake_json)
    payload = sources.weather_snapshot()

    assert payload["ok"] is True
    assert payload["zip"] == "32444"
    assert payload["location"] == "Lynn Haven, FL"
    assert len(payload["forecast"]) == 5
    assert "HAL weather feed" in payload["source"]


def test_weather_snapshot_rejects_non_zip_input():
    with pytest.raises(ValueError, match="five digits"):
        sources.weather_snapshot("Auburn")


def test_refresh_failure_returns_last_good_forecast_instead_of_blank(monkeypatch):
    _clear_weather_state()
    good = {
        "schema": "biggy.pa.weather.v1",
        "ok": True,
        "zip": "32444",
        "location": "Lynn Haven, FL",
        "source": "test",
        "updated": "now",
        "current": {"temp_f": 75},
        "forecast": [{"day": "Tue", "high_f": 88, "low_f": 70, "summary": "Clear"}],
        "stale": False,
        "warning": "",
    }
    with sources._LOCK:
        sources._WEATHER_LAST_GOOD["32444"] = good
    monkeypatch.setattr(sources, "_weather_json", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")))
    monkeypatch.setattr(sources, "_nws_weather", lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("offline")))

    payload = sources.weather_snapshot("32444")

    assert payload["ok"] is True
    assert payload["stale"] is True
    assert payload["forecast"]
    assert "last good forecast" in payload["warning"]


def test_weather_card_is_persistent_with_zip_and_myradar_controls():
    assert "const BIGGY_DEFAULT_WEATHER_ZIP = '32444'" in BRAND
    assert 'id="biggyWeatherZip"' in BRAND
    assert 'id="biggyWeatherForecast"' in BRAND
    assert 'id="biggyWeatherNowcoastBtn"' in BRAND
    assert 'id="biggyWeatherMyradarBtn"' in BRAND
    radar_row = BRAND.split("biggy-weather-radar-row", 1)[1][:500]
    assert radar_row.index("biggyWeatherNowcoastBtn") < radar_row.index("biggyWeatherMyradarBtn")
    assert 'data-testid="biggy-weather-nowcoast-primary"' in BRAND
    assert "if (href === 'radar://open') return 'myradar://open'" not in BRAND
    assert "isInGuiNowcoastRadarHref" in BRAND
    assert "openArgusNowcoastInGui();" in BRAND.split("wireArgusGuiRadarActionLink", 1)[1][:600]
    assert "/api/biggy/pa/weather?zip=" in BRAND
    assert "renderArgusWeatherBriefing" in BRAND
    assert ".biggy-weather-forecast" in CSS


def test_governed_radar_auto_open_defaults_to_nowcoast_only():
    assert "function radarMapAutoOpenProvider" in BRAND
    block = BRAND.split("function radarMapAutoOpenProvider", 1)[1].split("function shouldAutoOpenNowcoastDialog", 1)[0]
    assert "myradar" not in block.lower()
    assert "return 'nowcoast'" in block


def test_weather_route_is_same_origin_and_validated_server_side():
    assert 'parsed.path == "/api/biggy/pa/weather"' in ROUTES
    assert "weather_snapshot(zip_code)" in ROUTES


def test_argus_weather_followup_executes_destination_forecast_branch():
    workflow = json.loads(
        (ROOT / "workflows" / "jarvis-ii-pa-core-poc.json").read_text(encoding="utf-8")
    )[0]
    nodes = {node["name"]: node for node in workflow["nodes"]}
    governed = nodes["Governed PA Response"]["parameters"]["jsCode"]
    rendered = nodes["Render Destination Forecast"]["parameters"]["jsCode"]
    prepared = nodes["Prepare Destination Weather"]["parameters"]["jsCode"]
    finalized = nodes["Finalize Destination Weather"]["parameters"]["jsCode"]

    assert "explicitWeatherZip" in governed
    assert "contextWeatherZip" in governed
    assert "ownerRequestMatch" in governed
    assert "routingObjective" in governed
    assert "MyRadar is ready" not in governed
    assert "weatherLocation" in governed
    assert "explicitWeatherZips" in governed
    assert "explicitWeatherZips[explicitWeatherZips.length-1]" in governed
    assert "Weather Tool Requested?" in nodes
    assert "Retrieve Destination Forecast" in nodes
    assert "/api/jarvis-ii/pa-weather" in nodes["Retrieve Destination Forecast"]["parameters"]["url"]
    assert "Authorization" in str(nodes["Retrieve Destination Forecast"]["parameters"])
    assert "weather_briefing" in rendered
    assert "National Weather Service" in rendered
    assert "destination.postal_code" in prepared
    assert "did not substitute the home forecast" in prepared
    assert "requested_date_covered" in finalized
    assert "currently authorized destination outlook" in finalized

    calendar_read = nodes["Retrieve Calendar Evidence"]
    assert calendar_read["type"] == "n8n-nodes-base.httpRequest"
    assert calendar_read["parameters"]["url"].endswith("/api/jarvis-ii/pa-calendar")
    assert "neverError" in str(calendar_read["parameters"])
    calendar_window = nodes["Prepare Calendar Window"]["parameters"]["jsCode"]
    assert "base.routingObjective||base.destinationQuery||base.destination" in calendar_window
    assert "routingObjective,origin,destination" in governed

    calendar_false = workflow["connections"]["Calendar Tool Requested?"]["main"][1][0]["node"]
    calendar_merge = workflow["connections"]["Merge Calendar Evidence"]["main"][0][0]["node"]
    travel_false = workflow["connections"]["Travel Tool Requested?"]["main"][1][0]["node"]
    travel_render = workflow["connections"]["Render Travel Evidence"]["main"][0][0]["node"]
    weather_false = workflow["connections"]["Weather Tool Requested?"]["main"][1][0]["node"]
    weather_render = workflow["connections"]["Render Destination Forecast"]["main"][0][0]["node"]
    weather_finalize = workflow["connections"]["Finalize Destination Weather"]["main"][0][0]["node"]
    assert calendar_false == "Destination Evidence Required?"
    assert calendar_merge == "Destination Evidence Required?"
    assert travel_false == "Prepare Destination Weather"
    assert travel_render == "Prepare Destination Weather"
    assert weather_false == "Return PA Response"
    assert weather_render == "Finalize Destination Weather"
    assert weather_finalize == "Return PA Response"


def test_legacy_trip_followup_recovers_destination_zip_from_map_label():
    from api.routes import _argus_travel_followup_objective

    class Session:
        messages = [
            {
                "role": "assistant",
                "ask_jarvis_hard_bind": True,
                "map_view_model": {
                    "destination": {
                        "label": "Mercedes-Benz Stadium, Atlanta, GA 30313",
                    }
                },
            }
        ]

    objective = _argus_travel_followup_objective(
        Session(),
        "What will the weather look like for that game?",
    )

    assert objective is not None
    assert "Destination ZIP is 30313" in objective


def test_game_opinion_does_not_reopen_prior_travel_task():
    from api.routes import _argus_travel_followup_objective

    class Session:
        messages = [
            {
                "role": "assistant",
                "ask_jarvis_hard_bind": True,
                "map_view_model": {
                    "destination": {
                        "label": "Jordan-Hare Stadium, Auburn, AL 36849",
                    }
                },
            }
        ]

    assert _argus_travel_followup_objective(
        Session(),
        "Okay, then what's your thoughts on the upcoming Auburn versus Baylor game this weekend?",
    ) is None


def test_biggy_story_lock_does_not_reopen_prior_travel_task():
    from api.routes import _argus_travel_followup_objective

    class Session:
        messages = [
            {
                "role": "assistant",
                "ask_jarvis_hard_bind": True,
                "map_view_model": {
                    "destination": {
                        "label": "Jordan-Hare Stadium, Auburn, AL 36849",
                    }
                },
            }
        ]

    assert _argus_travel_followup_objective(
        Session(),
        "Tell me a story about the Auburn versus Baylor game this weekend.",
    ) is None


def test_biggy_opinion_lock_does_not_reopen_prior_travel_task():
    from api.routes import _argus_travel_followup_objective

    class Session:
        messages = [
            {
                "role": "assistant",
                "ask_jarvis_hard_bind": True,
                "map_view_model": {
                    "destination": {
                        "label": "Jordan-Hare Stadium, Auburn, AL 36849",
                    }
                },
            }
        ]

    assert _argus_travel_followup_objective(
        Session(),
        "What's your opinion of the Auburn versus Baylor game this weekend?",
    ) is None
