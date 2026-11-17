"""Resolve native-plan weatherLocation for PA Core / n8n (no silent home ZIP)."""

from __future__ import annotations

import re
from typing import Any

_ZIP_IN_LABEL = re.compile(r"\b(\d{5})(?:-\d{4})?\b")


def resolve_n8n_weather_location(weather_operation: str, weather_parameters: Any) -> tuple[str, str | None]:
    """Return (weatherLocation zip string, error_code or None)."""
    params = weather_parameters if isinstance(weather_parameters, dict) else {}
    postal = str(params.get("postal_code") or "").strip()
    if postal:
        return postal, None
    label = str(params.get("location_label") or "").strip()
    match = _ZIP_IN_LABEL.search(label)
    if match:
        return match.group(1), None
    op = str(weather_operation or "none").strip()
    if op == "gulf_storm_tracking":
        return "", None
    if op in {"regional_forecast", "current_conditions"}:
        return "", "weather_location_required"
    return "", None


def n8n_resolve_native_weather_location_js() -> str:
    """Shared n8n inline helper (kept in sync with resolve_n8n_weather_location)."""
    return (
        "const resolveNativeWeatherLocation=(weatherOp,weatherParams)=>{"
        "const params=weatherParams&&typeof weatherParams==='object'?weatherParams:{};"
        "const postal=String(params.postal_code||'').trim();"
        "if(postal) return postal;"
        "const label=String(params.location_label||'').trim();"
        "const m=label.match(/\\b(\\d{5})(?:-\\d{4})?\\b/);"
        "if(m) return m[1];"
        "if(String(weatherOp||'none')==='gulf_storm_tracking') return '';"
        "return '';"
        "};"
    )


def pa_weather_zip_from_request_body(body: dict | None) -> str:
    """PA weather HTTP adapter: never substitute owner home ZIP when zip is omitted."""
    if not isinstance(body, dict):
        raise ValueError("weather_location_required")
    raw = str(body.get("zip") or body.get("postal_code") or "").strip()
    if not raw:
        raise ValueError("weather_location_required")
    return raw
