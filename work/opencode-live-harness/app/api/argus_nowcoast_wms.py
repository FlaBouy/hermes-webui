"""Bounded NOAA nowCOAST WMS catalog + same-origin GetMap proxy for in-GUI ARGUS radar."""

from __future__ import annotations

import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

_WMS_NS = "http://www.opengis.net/wms"
_CAPABILITIES_URL = (
    "https://nowcoast.noaa.gov/geoserver/ows?service=WMS&version=1.3.0&request=GetCapabilities"
)
_UPSTREAM_WMS = "https://nowcoast.noaa.gov/geoserver/ows"
_USER_AGENT = "Biggy-ARGUS/1.0 (nowcoast WMS proxy)"
_CACHE_TTL_S = 300
_MAX_TIME_VALUES = 96
_MAX_MAP_DIM = 2048

GULF_EXTENT = {
    "south": 18.0,
    "west": -100.0,
    "north": 35.0,
    "east": -78.0,
    "crs": "EPSG:4326",
    "label": "Gulf of Mexico / Northern Gulf Coast",
}

ALLOWED_LAYERS: dict[str, str] = {
    "weather_radar:conus_base_reflectivity_mosaic": "MRMS base reflectivity (CONUS)",
    "satellite:goes_longwave_imagery": "GOES longwave imagery",
    "tropical_cyclones:tropical_cyclone_cone_of_uncertainty_forecast": "Tropical cyclone cone",
    "tropical_cyclones:tropical_cyclone_track_forecast": "Tropical cyclone track forecast",
    "tropical_cyclones:tropical_cyclone_watches_warnings": "Tropical cyclone watches/warnings",
    "tropical_storm_surge:inundation": "Storm surge inundation",
    "alerts:watches_warnings_advisories": "NWS watches, warnings, and advisories",
}

_catalog_cache: dict[str, Any] | None = None
_catalog_fetched_at: float = 0.0


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _fetch_capabilities_xml() -> str:
    request = Request(
        _CAPABILITIES_URL,
        headers={"User-Agent": _USER_AGENT, "Accept": "text/xml,application/xml"},
    )
    with urlopen(request, timeout=25) as response:
        return response.read().decode("utf-8", errors="replace")


def _layer_blocks(xml_text: str) -> dict[str, ET.Element]:
    root = ET.fromstring(xml_text)
    blocks: dict[str, ET.Element] = {}
    for layer in root.iter(f"{{{_WMS_NS}}}Layer"):
        name_el = layer.find(f"{{{_WMS_NS}}}Name")
        if name_el is None or not (name_el.text or "").strip():
            continue
        blocks[str(name_el.text).strip()] = layer
    return blocks


def _parse_time_dimension(layer_el: ET.Element) -> dict[str, Any]:
    dim_el = layer_el.find(f"{{{_WMS_NS}}}Dimension")
    if dim_el is None or str(dim_el.get("name") or "").lower() != "time":
        return {}
    default = str(dim_el.get("default") or "").strip()
    raw = (dim_el.text or "").strip()
    values = [v.strip() for v in raw.split(",") if v.strip()]
    if len(values) > _MAX_TIME_VALUES:
        values = values[-_MAX_TIME_VALUES:]
    return {
        "default": default,
        "units": str(dim_el.get("units") or "ISO8601"),
        "values": values,
        "count": len(values),
    }


def _legend_url(layer_id: str) -> str:
    params = urlencode({
        "service": "WMS",
        "version": "1.3.0",
        "request": "GetLegendGraphic",
        "format": "image/png",
        "width": "20",
        "height": "20",
        "layer": layer_id,
    })
    return f"{_UPSTREAM_WMS}?{params}"


def build_nowcoast_catalog(force_refresh: bool = False) -> dict[str, Any]:
    """Discover allowlisted layers + TIME dimensions from live GetCapabilities."""
    global _catalog_cache, _catalog_fetched_at
    now = time.monotonic()
    if (
        not force_refresh
        and _catalog_cache is not None
        and (now - _catalog_fetched_at) < _CACHE_TTL_S
    ):
        return dict(_catalog_cache)

    layers_out: list[dict[str, Any]] = []
    capabilities_error: str | None = None
    fetched_at = _utc_now()
    try:
        xml_text = _fetch_capabilities_xml()
        blocks = _layer_blocks(xml_text)
        for layer_id, title in ALLOWED_LAYERS.items():
            layer_el = blocks.get(layer_id)
            if layer_el is None:
                layers_out.append({
                    "id": layer_id,
                    "title": title,
                    "available": False,
                    "time": {},
                })
                continue
            title_el = layer_el.find(f"{{{_WMS_NS}}}Title")
            time_dim = _parse_time_dimension(layer_el)
            layers_out.append({
                "id": layer_id,
                "title": str(title_el.text or title).strip(),
                "available": True,
                "time": time_dim,
                "legend_url": _legend_url(layer_id),
                "time_enabled": bool(time_dim.get("values")),
            })
    except Exception as exc:
        logger.debug("nowCOAST capabilities fetch failed", exc_info=True)
        capabilities_error = type(exc).__name__
        for layer_id, title in ALLOWED_LAYERS.items():
            layers_out.append({
                "id": layer_id,
                "title": title,
                "available": False,
                "time": {},
            })

    payload = {
        "schema": "argus.nowcoast_catalog.v1",
        "ok": capabilities_error is None,
        "fetched_at": fetched_at,
        "capabilities_url": _CAPABILITIES_URL,
        "wms_proxy_path": "/api/biggy/pa/nowcoast/wms",
        "extent": GULF_EXTENT,
        "layers": layers_out,
        "error": capabilities_error,
    }
    _catalog_cache = payload
    _catalog_fetched_at = now
    return dict(payload)


def _validate_getmap_params(query: dict[str, str]) -> dict[str, str] | None:
    layer = str(query.get("layers") or query.get("LAYERS") or "").strip()
    if layer not in ALLOWED_LAYERS:
        return None
    try:
        width = int(str(query.get("width") or query.get("WIDTH") or "0"))
        height = int(str(query.get("height") or query.get("HEIGHT") or "0"))
    except ValueError:
        return None
    if width <= 0 or height <= 0 or width > _MAX_MAP_DIM or height > _MAX_MAP_DIM:
        return None
    bbox = str(query.get("bbox") or query.get("BBOX") or "").strip()
    if not bbox or not re.match(r"^[-\d.eE+,]+$", bbox):
        return None
    crs = str(
        query.get("crs")
        or query.get("CRS")
        or query.get("srs")
        or query.get("SRS")
        or "EPSG:3857"
    ).strip()
    if crs not in {"EPSG:3857", "CRS:84", "EPSG:4326"}:
        return None
    version = str(query.get("version") or query.get("VERSION") or "1.3.0").strip()
    if version not in {"1.1.1", "1.3.0"}:
        version = "1.3.0"
    fmt = str(query.get("format") or query.get("FORMAT") or "image/png").strip().lower()
    if fmt not in {"image/png", "image/png; mode=8bit", "image/jpeg"}:
        return None
    params: dict[str, str] = {
        "service": "WMS",
        "version": version,
        "request": "GetMap",
        "layers": layer,
        "styles": str(query.get("styles") or query.get("STYLES") or ""),
        "format": fmt,
        "transparent": str(query.get("transparent") or query.get("TRANSPARENT") or "true"),
        "width": str(width),
        "height": str(height),
        "bbox": bbox,
    }
    if version == "1.1.1":
        params["srs"] = crs
    else:
        params["crs"] = crs
    time_val = str(query.get("time") or query.get("TIME") or "").strip()
    if time_val and time_val.lower() not in {"undefined", "null", "none"}:
        params["time"] = time_val
    return params


def proxy_nowcoast_wms_getmap(query: dict[str, str]) -> tuple[bytes, str, dict[str, Any]]:
    """Forward validated GetMap to NOAA; returns body, content-type, meta."""
    params = _validate_getmap_params(query)
    if params is None:
        raise ValueError("invalid_wms_getmap_params")
    url = f"{_UPSTREAM_WMS}?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": _USER_AGENT, "Accept": "image/png,image/jpeg,*/*"})
    with urlopen(request, timeout=20) as response:
        data = response.read()
        content_type = str(response.headers.get("Content-Type") or "image/png").split(";")[0].strip()
    if data.lstrip()[:1] == b"<" or b"ServiceException" in data[:500]:
        raise ValueError("wms_upstream_service_exception")
    if not (data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8\xff")):
        raise ValueError("wms_not_image_response")
    meta = {
        "proxied_at": _utc_now(),
        "layer": params["layers"],
        "time": params.get("time"),
        "upstream": _UPSTREAM_WMS,
    }
    return data, content_type or "image/png", meta


def build_catalog_from_fixture_xml(xml_text: str) -> dict[str, Any]:
    """Test helper: build catalog slice from capabilities XML fixture."""
    blocks = _layer_blocks(xml_text)
    layers_out: list[dict[str, Any]] = []
    for layer_id, title in ALLOWED_LAYERS.items():
        layer_el = blocks.get(layer_id)
        if layer_el is None:
            layers_out.append({"id": layer_id, "title": title, "available": False, "time": {}})
            continue
        title_el = layer_el.find(f"{{{_WMS_NS}}}Title")
        time_dim = _parse_time_dimension(layer_el)
        layers_out.append({
            "id": layer_id,
            "title": str(title_el.text or title).strip(),
            "available": True,
            "time": time_dim,
            "legend_url": _legend_url(layer_id),
            "time_enabled": bool(time_dim.get("values")),
        })
    return {
        "schema": "argus.nowcoast_catalog.v1",
        "ok": True,
        "fetched_at": _utc_now(),
        "capabilities_url": _CAPABILITIES_URL,
        "wms_proxy_path": "/api/biggy/pa/nowcoast/wms",
        "extent": GULF_EXTENT,
        "layers": layers_out,
        "error": None,
    }
