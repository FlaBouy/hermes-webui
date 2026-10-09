"""nowCOAST WMS catalog + proxy validation."""

from __future__ import annotations

from pathlib import Path
from urllib.parse import urlparse

import pytest

from api import routes
from api.argus_nowcoast_wms import (
    ALLOWED_LAYERS,
    build_catalog_from_fixture_xml,
    build_nowcoast_catalog,
    proxy_nowcoast_wms_getmap,
    _validate_getmap_params,
)

FIXTURE_CAP = Path(__file__).resolve().parent / "fixtures" / "gulf_storm" / "nowcoast_capabilities_snippet.xml"

_TC_WMS_QUERY = (
    "service=WMS&request=GetMap"
    "&layers=tropical_cyclones%3Atropical_cyclone_track_forecast"
    "&styles=&format=image%2Fpng&transparent=true&version=1.1.1"
    "&srs=EPSG%3A3857&width=256&height=256"
    "&bbox=-10018754.171394622,2504688.542848655,-8766409.899970295,3757032.8142729844"
)


class _FakeWmsHandler:
    def __init__(self):
        self.status = None
        self.sent_headers: list[tuple[str, str]] = []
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

    def header(self, name: str):
        for key, value in self.sent_headers:
            if key.lower() == name.lower():
                return value
        return None


def test_nowcoast_wms_route_sets_content_length(monkeypatch):
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 200
    monkeypatch.setattr(
        "api.argus_nowcoast_wms.proxy_nowcoast_wms_getmap",
        lambda _query: (png, "image/png", {"proxied_at": "t", "layer": "tropical_cyclones:tropical_cyclone_track_forecast"}),
    )
    handler = _FakeWmsHandler()
    parsed = urlparse(f"/api/biggy/pa/nowcoast/wms?{_TC_WMS_QUERY}")
    assert routes.handle_get(handler, parsed) is None
    assert handler.status == 200
    assert handler.header("Content-Length") == str(len(png))
    assert bytes(handler.body) == png


def test_validate_getmap_rejects_unknown_layer():
    assert _validate_getmap_params({
        "layers": "not_allowed:layer",
        "width": "256",
        "height": "256",
        "bbox": "-10000000,2000000,-8000000,4000000",
        "crs": "EPSG:3857",
    }) is None


def test_validate_getmap_accepts_srs_111():
    params = _validate_getmap_params({
        "layers": "weather_radar:conus_base_reflectivity_mosaic",
        "width": "256",
        "height": "256",
        "bbox": "-10500000,2500000,-8500000,4500000",
        "srs": "EPSG:3857",
        "version": "1.1.1",
    })
    assert params and params["version"] == "1.1.1"
    assert params.get("srs") == "EPSG:3857"
    assert "crs" not in params


def test_validate_getmap_strips_undefined_time():
    params = _validate_getmap_params({
        "layers": "tropical_cyclones:tropical_cyclone_track_forecast",
        "width": "256",
        "height": "256",
        "bbox": "-10018754,2504688,-8766409,3757032",
        "srs": "EPSG:3857",
        "version": "1.1.1",
        "time": "undefined",
    })
    assert params is not None
    assert "time" not in params


def test_validate_getmap_accepts_radar_layer():
    params = _validate_getmap_params({
        "layers": "weather_radar:conus_base_reflectivity_mosaic",
        "width": "512",
        "height": "512",
        "bbox": "-10000000,2000000,-8000000,4000000",
        "crs": "EPSG:3857",
        "time": "2026-10-08T18:00:00.000Z",
    })
    assert params and params["layers"] == "weather_radar:conus_base_reflectivity_mosaic"
    assert params["time"] == "2026-10-08T18:00:00.000Z"


def test_catalog_fixture_parses_radar_time_dimension():
    xml = FIXTURE_CAP.read_text(encoding="utf-8")
    catalog = build_catalog_from_fixture_xml(xml)
    assert catalog["schema"] == "argus.nowcoast_catalog.v1"
    radar = next(row for row in catalog["layers"] if row["id"] == "weather_radar:conus_base_reflectivity_mosaic")
    assert radar["available"] is True
    assert radar["time"]["default"]
    assert len(radar["time"]["values"]) >= 2
    sat = next(row for row in catalog["layers"] if row["id"] == "satellite:goes_longwave_imagery")
    assert sat["time"]["values"]


@pytest.mark.integration
def test_live_catalog_has_allowlisted_layers():
    catalog = build_nowcoast_catalog(force_refresh=True)
    assert catalog["ok"] is True
    ids = {row["id"] for row in catalog["layers"]}
    assert ids == set(ALLOWED_LAYERS.keys())
    radar = next(row for row in catalog["layers"] if row["id"] == "weather_radar:conus_base_reflectivity_mosaic")
    assert radar.get("available") is True
    assert radar.get("time", {}).get("values")


@pytest.mark.integration
def test_live_tc_track_getmap_omits_time_is_png():
    data, content_type, meta = proxy_nowcoast_wms_getmap({
        "layers": "tropical_cyclones:tropical_cyclone_track_forecast",
        "width": "256",
        "height": "256",
        "bbox": "-10018754.171394622,2504688.542848655,-8766409.899970295,3757032.8142729844",
        "srs": "EPSG:3857",
        "version": "1.1.1",
    })
    assert data.startswith(b"\x89PNG")
    assert content_type.startswith("image/")
    assert meta.get("layer") == "tropical_cyclones:tropical_cyclone_track_forecast"
    assert "time" not in (meta.get("time") or "")


@pytest.mark.integration
def test_live_wms_proxy_getmap_png():
    data, content_type, meta = proxy_nowcoast_wms_getmap({
        "layers": "weather_radar:conus_base_reflectivity_mosaic",
        "width": "256",
        "height": "256",
        "bbox": "-10500000,2500000,-8500000,4500000",
        "crs": "EPSG:3857",
    })
    assert content_type.startswith("image/")
    assert len(data) > 500
    assert meta.get("layer") == "weather_radar:conus_base_reflectivity_mosaic"


@pytest.mark.integration
def test_live_nowcoast_wms_http_response_framed_with_content_length():
    """Regression: missing Content-Length left curl/browsers waiting for EOF (tile load hang)."""
    import urllib.request

    url = f"http://127.0.0.1:8790/api/biggy/pa/nowcoast/wms?{_TC_WMS_QUERY}"
    with urllib.request.urlopen(url, timeout=8) as response:
        content_length = response.headers.get("Content-Length")
        data = response.read()
    assert content_length == str(len(data))
    assert data.startswith(b"\x89PNG")
    assert len(data) > 500
