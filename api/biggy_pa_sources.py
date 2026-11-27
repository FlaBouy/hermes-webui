"""Profile-scoped Google PA sources and guarded write actions for Biggy.

Credentials remain under ``HERMES_HOME`` and are never returned to the
browser.  Mail is draft-first: creating a draft is separate from the explicit,
confirmed send action.  Calendar writes are validated here and destructive
actions require an explicit confirmation flag.
"""

from __future__ import annotations

import base64
import copy
import hashlib
import stat
import uuid
from zoneinfo import ZoneInfo
import json
import os
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime, timedelta, timezone
from email.mime.text import MIMEText
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen


_CACHE_TTL = 30.0
_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_LOCK = threading.Lock()
_GOOGLE_AUTH_LOCK = threading.Lock()
_PENDING: dict[tuple[str, int], Future] = {}
_CACHE_GENERATION = 0
_CALENDAR_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="calendar-read")

GMAIL_READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
GMAIL_COMPOSE_SCOPE = "https://www.googleapis.com/auth/gmail.compose"
CALENDAR_EVENTS_SCOPE = "https://www.googleapis.com/auth/calendar.events"
CALENDAR_LIST_SCOPE = "https://www.googleapis.com/auth/calendar.calendarlist.readonly"
REQUIRED_WRITE_SCOPES = frozenset((GMAIL_COMPOSE_SCOPE, CALENDAR_EVENTS_SCOPE))
_SAFE_GOOGLE_ID = re.compile(r"^[A-Za-z0-9_-]{1,256}$")
_SAFE_CALENDAR_ID = re.compile(r"^[^\x00-\x20\x7f]{1,512}$")
_SAFE_ZIP = re.compile(r"^\d{5}$")
_WEATHER_CACHE_TTL = 600.0
_WEATHER_LAST_GOOD: dict[str, dict[str, Any]] = {}
_HAL_WEATHER_URL = "http://192.168.0.13:8088/weather_status.json"
_WEATHER_USER_AGENT = "Biggy-ARGUS/1.0 (local weather card)"


def _hermes_home() -> Path:
    value = os.environ.get("HERMES_HOME", "").strip()
    return Path(value) if value else Path.home() / ".hermes"


def _google_paths() -> tuple[Path, Path, Path]:
    home = _hermes_home()
    script = home / "skills" / "productivity" / "google-workspace" / "scripts" / "google_api.py"
    return script, home / "google_token.json", home / "google_client_secret.json"


def _connection_payload() -> dict[str, Any]:
    script, token, client = _google_paths()
    connected = script.is_file() and token.is_file()
    reason = "configured_not_verified" if connected else ("missing_token" if script.is_file() else "skill_unavailable")
    return {
        "connected": connected,
        "configured": connected,
        "operational_state": "unverified" if connected else "not_configured",
        "reason": reason,
        "oauth_ready": client.is_file(),
        "profile": _hermes_home().name,
        "write_ready": connected and not _missing_write_scopes(),
        "missing_write_scopes": _missing_write_scopes() if connected else [],
        "permission_upgrade": _permission_upgrade() if connected else [],
    }


_GATE_SCOPES: tuple[float, tuple[str, ...]] = (-1.0, ())
_PERMISSION_WORDS = {
    "gmail.readonly": "read mail", "gmail.compose": "draft mail", "calendar.events": "edit the calendar",
    "calendar.calendarlist.readonly": "list calendars", "contacts.readonly": "read contacts",
    "contacts": "add and label contacts", "youtube.readonly": "read YouTube subscriptions",
}


def _gate_scopes() -> tuple[str, ...]:
    """Every permission the Google sign-in asks for. The skill's setup helper holds the one list (SCOPES);
    it is read as text, never imported or run."""
    global _GATE_SCOPES
    setup = _google_paths()[0].with_name("setup.py")
    try:
        stamp = setup.stat().st_mtime
        if stamp == _GATE_SCOPES[0]:
            return _GATE_SCOPES[1]
        import ast
        scopes: tuple[str, ...] = ()
        for node in ast.parse(setup.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "SCOPES" for t in node.targets):
                scopes = tuple(str(s) for s in ast.literal_eval(node.value))
                break
        _GATE_SCOPES = (stamp, scopes)
        return scopes
    except Exception:
        return ()


def _permission_upgrade() -> list[str]:
    """Plain words for what the sign-in asks for but the saved approval does not cover yet. One reconnect grants them."""
    have = _token_scopes()
    if not have:
        return []
    return [_PERMISSION_WORDS.get(scope.rsplit("/", 1)[-1], scope.rsplit("/", 1)[-1]) for scope in _gate_scopes() if scope not in have]


def _token_payload() -> dict[str, Any]:
    _script, token, _client = _google_paths()
    try:
        payload = json.loads(token.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return payload if isinstance(payload, dict) else {}


def _token_scopes() -> set[str]:
    payload = _token_payload()
    raw = payload.get("scopes") or payload.get("scope") or []
    if isinstance(raw, str):
        return {scope for scope in raw.split() if scope}
    if isinstance(raw, list):
        return {str(scope) for scope in raw if str(scope).strip()}
    return set()


def _missing_write_scopes() -> list[str]:
    return sorted(REQUIRED_WRITE_SCOPES - _token_scopes())


def _reconnect_required(error: Any) -> bool:
    text = str(error or "").lower()
    return any(marker in text for marker in (
        "invalid_grant", "expired or revoked", "token has been expired",
        "authorization must be refreshed", "token is invalid",
    ))


def begin_google_reconnect() -> dict[str, Any]:
    """Create a new profile-scoped Google consent URL without exposing secrets."""
    script, _token, client = _google_paths()
    setup = script.with_name("setup.py")
    if not setup.is_file() or not client.is_file():
        raise RuntimeError("Biggy's Google OAuth client is not configured")
    proc = subprocess.run(
        [sys.executable, str(setup), "--auth-url"],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
        env={**os.environ, "HERMES_HOME": str(_hermes_home())},
    )
    url = next((line.strip() for line in reversed((proc.stdout or "").splitlines())
                if line.strip().startswith("https://accounts.google.com/")), "")
    if proc.returncode != 0 or not url:
        raise RuntimeError("Google reconnect could not be started")
    return {"ok": True, "auth_url": url, "profile": _hermes_home().name}


def complete_google_reconnect(code: Any) -> dict[str, Any]:
    """Exchange the owner-provided OAuth code or callback URL in Biggy's profile."""
    global _CACHE_GENERATION
    value = str(code or "").strip()
    if "://" in value:
        # Preserve the complete callback URL. The profile-scoped setup helper
        # validates OAuth state and records the scopes Google actually granted;
        # reducing it to the code would discard both protections. Browsers may
        # refuse to load localhost:1, but the URL remains available to copy.
        parsed = urlparse(value)
        if parsed.scheme not in {"http", "https"} or not parse_qs(parsed.query).get("code"):
            raise ValueError("authorization callback URL is invalid")
    if not value or len(value) > 4096 or "\x00" in value:
        raise ValueError("authorization code is required")
    script, _token, _client = _google_paths()
    setup = script.with_name("setup.py")
    proc = subprocess.run(
        [sys.executable, str(setup), "--auth-code", value],
        capture_output=True,
        text=True,
        timeout=45,
        check=False,
        env={**os.environ, "HERMES_HOME": str(_hermes_home())},
    )
    if proc.returncode != 0:
        raise RuntimeError("Google authorization was not accepted")
    with _LOCK:
        _CACHE_GENERATION += 1
        _CACHE.clear()
    # One sign-in covers every service behind this gate: bring YouTube and the Rolodex along.
    extra: dict[str, Any] = {}
    try:
        from api.google_unified_connect import after_reconnect
        extra = after_reconnect()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("post-reconnect service adoption failed")
    return {"ok": True, "connected": True, "profile": _hermes_home().name, **extra}


def _invalidate(*keys: str) -> None:
    global _CACHE_GENERATION
    with _LOCK:
        _CACHE_GENERATION += 1
        for key in keys:
            _CACHE.pop(key, None)


def _invalidate_prefix(prefix: str) -> None:
    global _CACHE_GENERATION
    with _LOCK:
        _CACHE_GENERATION += 1
        for key in tuple(_CACHE):
            if key.startswith(prefix):
                _CACHE.pop(key, None)


def _google_service(api: str, version: str):
    """Build an authenticated Google service without exposing credentials."""
    _script, token, _client = _google_paths()
    if not token.is_file():
        raise RuntimeError("Google authorization is required")
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
        from googleapiclient.discovery import build
        from google_auth_httplib2 import AuthorizedHttp
        import httplib2
    except Exception as exc:  # pragma: no cover - depends on optional runtime extra
        raise RuntimeError("Google Workspace runtime is unavailable") from exc

    with _GOOGLE_AUTH_LOCK:
        scopes = sorted(_token_scopes()) or None
        creds = Credentials.from_authorized_user_file(str(token), scopes=scopes)
        if creds.expired and creds.refresh_token:
            request = Request()
            creds.refresh(lambda *args, **kwargs: request(*args, **{**kwargs, "timeout": 10}))
            refreshed = json.loads(creds.to_json())
            refreshed["type"] = refreshed.get("type") or "authorized_user"
            tmp = token.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(refreshed, indent=2), encoding="utf-8")
            os.chmod(tmp, 0o600)
            os.replace(tmp, token)
    if not creds.valid:
        raise RuntimeError("Google authorization must be refreshed")
    # Each worker owns its transport; httplib2 clients are not shared across threads.
    http = AuthorizedHttp(creds, http=httplib2.Http(timeout=10))
    return build(api, version, http=http, cache_discovery=False)


def _require_scope(scope: str) -> None:
    if scope not in _token_scopes():
        raise PermissionError("Google authorization must be upgraded before this action is available")


def _clean_text(value: Any, name: str, *, maximum: int, required: bool = False) -> str:
    text = str(value or "").strip()
    if required and not text:
        raise ValueError(f"{name} is required")
    if len(text) > maximum:
        raise ValueError(f"{name} is too long")
    return text


def _safe_id(value: Any, name: str) -> str:
    item_id = _clean_text(value, name, maximum=256, required=True)
    if not _SAFE_GOOGLE_ID.fullmatch(item_id):
        raise ValueError(f"invalid {name}")
    return item_id


def _email_list(value: Any, name: str, *, required: bool = False) -> list[str]:
    raw = _clean_text(value, name, maximum=4096, required=required)
    if not raw:
        return []
    addresses = [address.strip() for _display, address in getaddresses([raw]) if address.strip()]
    if not addresses or len(addresses) > 20:
        raise ValueError(f"invalid {name}")
    for address in addresses:
        parsed = parseaddr(address)[1]
        if parsed != address or "@" not in address or address.startswith("@") or address.endswith("@"):
            raise ValueError(f"invalid {name}")
    return addresses


def _event_time(value: Any, name: str) -> str:
    text = _clean_text(value, name, maximum=80, required=True)
    normalized = text[:-1] + "+00:00" if text.endswith("Z") else text
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise ValueError(f"{name} must be an ISO 8601 date and time") from exc
    if parsed.tzinfo is None:
        raise ValueError(f"{name} must include a timezone")
    return text


def _cached(key: str, loader) -> dict[str, Any]:
    now = time.monotonic()
    with _LOCK:
        prior = _CACHE.get(key)
        if prior and now - prior[0] < _CACHE_TTL:
            return copy.deepcopy(prior[1])
        generation = _CACHE_GENERATION
        pending_key = (key, generation)
        pending = _PENDING.get(pending_key)
        owner = pending is None
        if owner:
            pending = Future()
            _PENDING[pending_key] = pending
    if not owner:
        return copy.deepcopy(pending.result(timeout=45))
    try:
        value = loader()
        with _LOCK:
            if generation == _CACHE_GENERATION:
                _CACHE[key] = (time.monotonic(), copy.deepcopy(value))
        pending.set_result(value)
        return copy.deepcopy(value)
    except BaseException as exc:
        pending.set_exception(exc)
        raise
    finally:
        with _LOCK:
            _PENDING.pop(pending_key, None)


def _weather_json(url: str, *, timeout: float = 4.0) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": _WEATHER_USER_AGENT, "Accept": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except (HTTPError, URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"weather source unavailable: {type(exc).__name__}") from exc
    if not isinstance(payload, dict):
        raise RuntimeError("weather source returned an invalid response")
    return payload


def _number(value: Any) -> int | float | None:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number.is_integer() else round(number, 1)


def _normalize_hal_tropical(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict):
        return None
    areas: list[dict[str, Any]] = []
    for row in raw.get("areas") or []:
        if not isinstance(row, dict):
            continue
        areas.append({
            "kind": str(row.get("kind") or "").strip(),
            "loc": str(row.get("loc") or row.get("name") or "").strip(),
            "basin": str(row.get("basin") or "").strip(),
            "cat": str(row.get("cat") or "").strip(),
            "kt": _number(row.get("kt")),
            "move": str(row.get("move") or "").strip(),
        })
    return {
        "status": str(raw.get("status") or "").strip(),
        "not_expected": bool(raw.get("not_expected")),
        "areas": areas,
    }


def _normalize_hal_alerts(raw: Any) -> tuple[list[dict[str, Any]] | None, bool]:
    """Return (alerts, alerts_missing). None means the feed omitted the alerts field."""
    if raw is None:
        return None, True
    if not isinstance(raw, list):
        return None, True
    alerts: list[dict[str, Any]] = []
    for row in raw:
        if isinstance(row, dict):
            alerts.append({
                "event": str(row.get("event") or row.get("type") or "").strip(),
                "headline": str(row.get("headline") or row.get("title") or row.get("summary") or "").strip(),
                "severity": str(row.get("severity") or "").strip(),
                "expires": str(row.get("expires") or row.get("ends") or "").strip(),
                "source": "HAL weather feed",
            })
        elif str(row or "").strip():
            alerts.append({"headline": str(row).strip(), "source": "HAL weather feed"})
    return alerts, False


def _normalize_hal_weather(payload: dict[str, Any], zip_code: str) -> dict[str, Any]:
    forecast: list[dict[str, Any]] = []
    for row in payload.get("forecast") or []:
        if not isinstance(row, dict):
            continue
        forecast.append({
            "day": str(row.get("day") or "").strip(),
            "date": str(row.get("date") or "").strip(),
            "high_f": _number(row.get("hi")),
            "low_f": _number(row.get("lo")),
            "precip_percent": _number(row.get("pop")),
            "summary": str(row.get("short") or row.get("summary") or "").strip(),
        })
    current = payload.get("current") if isinstance(payload.get("current"), dict) else {}
    if not forecast:
        raise RuntimeError("HAL weather feed returned no forecast")
    alerts, alerts_missing = _normalize_hal_alerts(payload.get("alerts"))
    tropical = _normalize_hal_tropical(payload.get("tropical"))
    feed_updated = str(payload.get("updated") or "").strip()
    return {
        "schema": "biggy.pa.weather.v1",
        "ok": True,
        "zip": zip_code,
        "location": str(payload.get("location") or "Lynn Haven, FL"),
        "source": "HAL weather feed · National Weather Service",
        "updated": feed_updated,
        "feed_updated": feed_updated,
        "current": {
            "temp_f": _number(current.get("temp")),
            "summary": str(current.get("cond") or current.get("summary") or "").strip(),
            "humidity_percent": _number(current.get("humidity")),
            "wind_mph": _number(current.get("wind_mph")),
        },
        "forecast": forecast[:7],
        "tropical": tropical,
        "alerts": alerts,
        "alerts_missing": alerts_missing,
        "stale": False,
        "warning": "",
    }


def _nws_weather(zip_code: str) -> dict[str, Any]:
    postal = _weather_json(f"https://api.zippopotam.us/us/{quote(zip_code)}")
    places = postal.get("places") or []
    place = places[0] if places and isinstance(places[0], dict) else {}
    latitude = float(place.get("latitude"))
    longitude = float(place.get("longitude"))
    location = ", ".join(filter(None, (
        str(place.get("place name") or "").strip(),
        str(place.get("state abbreviation") or "").strip(),
    ))) or zip_code

    return _nws_weather_at(latitude, longitude, location, zip_code)


def _nws_weather_at(latitude: float, longitude: float, location: str, zip_code: str) -> dict[str, Any]:
    point = _weather_json(f"https://api.weather.gov/points/{latitude:.4f},{longitude:.4f}")
    properties = point.get("properties") if isinstance(point.get("properties"), dict) else {}
    forecast_url = str(properties.get("forecast") or "")
    stations_url = str(properties.get("observationStations") or "")
    if not forecast_url:
        raise RuntimeError("National Weather Service forecast is unavailable for this location")

    forecast_payload = _weather_json(forecast_url)
    forecast_props = forecast_payload.get("properties") if isinstance(forecast_payload.get("properties"), dict) else {}
    periods = [row for row in (forecast_props.get("periods") or []) if isinstance(row, dict)]
    days: list[dict[str, Any]] = []
    for period in periods:
        is_day = bool(period.get("isDaytime"))
        name = str(period.get("name") or "").strip()
        if is_day or not days:
            if len(days) >= 7:
                break
            days.append({
                "day": name,
                "date": str(period.get("startTime") or "")[:10],
                "high_f": _number(period.get("temperature")) if is_day else None,
                "low_f": None if is_day else _number(period.get("temperature")),
                "precip_percent": _number((period.get("probabilityOfPrecipitation") or {}).get("value")),
                "summary": str(period.get("shortForecast") or "").strip(),
            })
            continue
        current_day = days[-1]
        current_day["low_f"] = _number(period.get("temperature"))
        night_pop = _number((period.get("probabilityOfPrecipitation") or {}).get("value"))
        if night_pop is not None:
            current_day["precip_percent"] = max(current_day.get("precip_percent") or 0, night_pop)

    current: dict[str, Any] = {"temp_f": None, "summary": "", "humidity_percent": None, "wind_mph": None}
    if stations_url:
        try:
            stations = _weather_json(stations_url)
            features = stations.get("features") or []
            station_id = ""
            if features and isinstance(features[0], dict):
                station_id = str((features[0].get("properties") or {}).get("stationIdentifier") or "")
            if station_id:
                observation = _weather_json(f"https://api.weather.gov/stations/{quote(station_id)}/observations/latest")
                obs = observation.get("properties") if isinstance(observation.get("properties"), dict) else {}
                celsius = _number((obs.get("temperature") or {}).get("value"))
                wind_kph = _number((obs.get("windSpeed") or {}).get("value"))
                current = {
                    "temp_f": round((float(celsius) * 9 / 5) + 32) if celsius is not None else None,
                    "summary": str(obs.get("textDescription") or "").strip(),
                    "humidity_percent": _number((obs.get("relativeHumidity") or {}).get("value")),
                    "wind_mph": round(float(wind_kph) * 0.621371, 1) if wind_kph is not None else None,
                }
        except Exception:
            pass
    if not days:
        raise RuntimeError("National Weather Service returned no forecast periods")
    return {
        "schema": "biggy.pa.weather.v1",
        "ok": True,
        "zip": zip_code,
        "location": location,
        "source": "National Weather Service",
        "updated": str(forecast_props.get("updated") or ""),
        "current": current,
        "forecast": days[:7],
        "stale": False,
        "warning": "",
    }


def weather_snapshot(zip_code: str = "32444") -> dict[str, Any]:
    """Return a durable 5–7 day weather card for the requested US ZIP."""
    zip_code = str(zip_code or "32444").strip()
    if not _SAFE_ZIP.fullmatch(zip_code):
        raise ValueError("ZIP must be five digits")
    cache_key = f"weather:{zip_code}"
    now = time.monotonic()
    with _LOCK:
        cached = _CACHE.get(cache_key)
        if cached and now - cached[0] < _WEATHER_CACHE_TTL:
            return cached[1]
    try:
        if zip_code == "32444":
            try:
                result = _normalize_hal_weather(_weather_json(_HAL_WEATHER_URL, timeout=2.5), zip_code)
            except Exception:
                result = _nws_weather(zip_code)
        else:
            result = _nws_weather(zip_code)
        with _LOCK:
            _CACHE[cache_key] = (now, result)
            _WEATHER_LAST_GOOD[zip_code] = copy.deepcopy(result)
        return result
    except Exception as exc:
        with _LOCK:
            prior = _WEATHER_LAST_GOOD.get(zip_code)
        if prior:
            stale = dict(prior)
            stale["stale"] = True
            stale["warning"] = "Live weather refresh failed; showing the last good forecast."
            return stale
        return {
            "schema": "biggy.pa.weather.v1",
            "ok": False,
            "zip": zip_code,
            "location": zip_code,
            "source": "National Weather Service",
            "updated": "",
            "current": {},
            "forecast": [],
            "stale": False,
            "warning": "",
            "error": str(exc),
        }



def weather_snapshot_for_place(location_label: str) -> dict[str, Any]:
    """Resolve only the selected public place, then use the existing NWS forecast."""
    import math
    from api.argus_travel import resolve_place

    if not isinstance(location_label, str):
        raise ValueError("weather_location_required")
    label = location_label.strip()
    if not label or len(label) > 200 or any(ord(ch) < 32 or ord(ch) == 127 for ch in label):
        raise ValueError("weather_location_required")
    resolved = resolve_place(query=label)
    place = resolved.get("place") if resolved.get("ok") is True else None
    if not isinstance(place, dict) or not isinstance(place.get("label"), str) or not place["label"].strip():
        return {"ok": False, "error": "weather_location_unverified"}
    latitude, longitude = place.get("lat"), place.get("lon")
    if (type(latitude) not in (int, float) or type(longitude) not in (int, float)
            or not math.isfinite(latitude) or not math.isfinite(longitude)
            or not -90 <= latitude <= 90 or not -180 <= longitude <= 180):
        return {"ok": False, "error": "weather_location_unverified"}
    postal = place.get("postal_code")
    zip_code = postal if isinstance(postal, str) and _SAFE_ZIP.fullmatch(postal) else ""
    return _nws_weather_at(latitude, longitude, place["label"], zip_code)

def _run_google(args: list[str]) -> list[dict[str, Any]]:
    script, token, _client = _google_paths()
    if not script.is_file() or not token.is_file():
        return []
    proc = subprocess.run(
        [os.environ.get("PYTHON") or sys.executable, str(script), *args],
        cwd=str(_hermes_home()),
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        timeout=12,
        check=False,
    )
    if proc.returncode != 0:
        message = (proc.stderr or proc.stdout or "Google source unavailable").strip().splitlines()[-1]
        raise RuntimeError(message[:240])
    raw = proc.stdout.strip()
    if not raw or raw == "No messages found.":
        return []
    data = json.loads(raw)
    return data if isinstance(data, list) else []


def _mail_row(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": str(item.get("id") or ""),
        "thread_id": str(item.get("threadId") or item.get("thread_id") or ""),
        "from": str(item.get("from") or ""),
        "subject": str(item.get("subject") or "(no subject)"),
        "date": str(item.get("date") or ""),
        "snippet": str(item.get("snippet") or ""),
        "unread": "UNREAD" in (item.get("labels") or []),
    }


def mail_snapshot(*, _briefing_namespace: str = "") -> dict[str, Any]:
    def load() -> dict[str, Any]:
        connection = _connection_payload()
        rows: list[dict[str, Any]] = []
        error = ""
        if connection["connected"]:
            try:
                for item in _run_google(["gmail", "search", "in:inbox newer_than:7d", "--max", "10"]):
                    rows.append(_mail_row(item))
            except Exception as exc:
                error = str(exc)
        drafts: list[dict[str, Any]] = []
        if connection["write_ready"]:
            try:
                service = _google_service("gmail", "v1")
                result = service.users().drafts().list(userId="me", maxResults=5).execute()
                for item in result.get("drafts", []):
                    draft_id = str(item.get("id") or "")
                    message_id = str((item.get("message") or {}).get("id") or "")
                    if not draft_id:
                        continue
                    detail = service.users().drafts().get(
                        userId="me", id=draft_id, format="metadata"
                    ).execute()
                    headers = {
                        str(header.get("name") or "").lower(): str(header.get("value") or "")
                        for header in ((detail.get("message") or {}).get("payload") or {}).get("headers", [])
                    }
                    drafts.append({
                        "id": draft_id,
                        "message_id": message_id or str((detail.get("message") or {}).get("id") or ""),
                        "to": headers.get("to", ""),
                        "subject": headers.get("subject", "(no subject)"),
                        "snippet": str((detail.get("message") or {}).get("snippet") or ""),
                    })
            except Exception as exc:
                error = error or str(exc)
        return {
            "schema": "biggy.pa.mail.v2",
            **connection,
            "operational_state": ("unavailable" if error else "verified_read") if connection["connected"] else "not_connected",
            "messages": rows,
            "drafts": drafts,
            "error": error,
        }

    def bounded_load():
        packet = load()
        if _briefing_namespace:
            packet["briefing_acquired_at"] = datetime.now(timezone.utc).isoformat()
        return packet
    return _cached("mail" if not _briefing_namespace else "briefing:" + _briefing_namespace + ":mail", bounded_load)


_MAIL_QUERY_MAX = 200
_MAIL_SEARCH_MAX = 20
_THREAD_MESSAGE_MAX = 25
_THREAD_BODY_MAX = 20000
_HTML_DROP = re.compile(r"<(script|style|head)\b.*?</\1\s*>", re.IGNORECASE | re.DOTALL)
_HTML_BREAK = re.compile(r"<\s*(br|/p|/div|/li|/tr|/h[1-6])\b[^>]*>", re.IGNORECASE)
_HTML_TAG = re.compile(r"<[^>]+>")


def mail_search(query: Any) -> dict[str, Any]:
    """Read-only Gmail search through the Biggy profile; never changes labels."""
    text = _clean_text(query, "query", maximum=_MAIL_QUERY_MAX, required=True)
    if any(ord(ch) < 32 for ch in text):
        raise ValueError("invalid query")

    def load() -> dict[str, Any]:
        connection = _connection_payload()
        rows: list[dict[str, Any]] = []
        error = ""
        if connection["connected"]:
            try:
                for item in _run_google(["gmail", "search", "--max", str(_MAIL_SEARCH_MAX), "--", text]):
                    rows.append(_mail_row(item))
            except Exception as exc:
                error = str(exc)
        return {
            "schema": "biggy.pa.mail.search.v1",
            **connection,
            "operational_state": ("unavailable" if error else "verified_read") if connection["connected"] else "not_connected",
            "query": text,
            "max": _MAIL_SEARCH_MAX,
            "messages": rows,
            "error": error,
        }

    return _cached(f"mail:search:{text}", load)


def _html_text(value: str) -> str:
    import html as html_lib

    text = _HTML_DROP.sub("", value)
    text = _HTML_BREAK.sub("\n", text)
    text = html_lib.unescape(_HTML_TAG.sub("", text))
    return re.sub(r"\n{3,}", "\n\n", re.sub(r"[ \t]+", " ", text)).strip()


def _decode_part(data: Any) -> str:
    raw = str(data or "")
    if not raw:
        return ""
    try:
        return base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode("utf-8", errors="replace")
    except (ValueError, TypeError):
        return ""


def _message_text(payload: dict[str, Any]) -> tuple[str, str]:
    """Return (text, source_mime) preferring text/plain, falling back to stripped HTML."""
    plain: list[str] = []
    html_parts: list[str] = []

    def walk(part: dict[str, Any], depth: int = 0) -> None:
        if depth > 8 or not isinstance(part, dict):
            return
        mime = str(part.get("mimeType") or "").lower()
        body = part.get("body") if isinstance(part.get("body"), dict) else {}
        if (part.get("filename") or "") and body.get("attachmentId"):
            return
        if mime == "text/plain":
            plain.append(_decode_part(body.get("data")))
        elif mime == "text/html":
            html_parts.append(_decode_part(body.get("data")))
        for child in part.get("parts") or []:
            walk(child, depth + 1)

    walk(payload or {})
    if any(p.strip() for p in plain):
        return "\n".join(p for p in plain if p.strip()).strip(), "text/plain"
    if html_parts:
        return _html_text("\n".join(html_parts)), "text/html"
    return "", ""


def mail_thread(thread_id: Any) -> dict[str, Any]:
    """Read one Gmail thread (format=full) without marking it read or writing drafts."""
    safe = _safe_id(thread_id, "thread id")

    def load() -> dict[str, Any]:
        connection = _connection_payload()
        base = {"schema": "biggy.pa.mail.thread.v1", **connection, "thread_id": safe, "messages": [], "error": ""}
        if not connection["connected"]:
            return {**base, "operational_state": "not_connected"}
        try:
            service = _google_service("gmail", "v1")
            thread = service.users().threads().get(userId="me", id=safe, format="full").execute()
        except Exception as exc:
            return {**base, "operational_state": "unavailable", "error": str(exc)[:240]}
        messages: list[dict[str, Any]] = []
        all_messages = [m for m in (thread.get("messages") or []) if isinstance(m, dict)]
        for message in all_messages[-_THREAD_MESSAGE_MAX:]:
            payload = message.get("payload") if isinstance(message.get("payload"), dict) else {}
            headers = {
                str(h.get("name") or "").lower(): str(h.get("value") or "")
                for h in payload.get("headers") or []
                if isinstance(h, dict)
            }
            body, mime = _message_text(payload)
            messages.append({
                "id": str(message.get("id") or ""),
                "thread_id": safe,
                "from": headers.get("from", ""),
                "to": headers.get("to", ""),
                "cc": headers.get("cc", ""),
                "date": headers.get("date", ""),
                "subject": headers.get("subject", "(no subject)"),
                "message_id_header": headers.get("message-id", ""),
                "snippet": str(message.get("snippet") or ""),
                "unread": "UNREAD" in (message.get("labelIds") or []),
                "body": body[:_THREAD_BODY_MAX],
                "body_truncated": len(body) > _THREAD_BODY_MAX,
                "body_mime": mime,
            })
        return {
            **base,
            "operational_state": "verified_read",
            "messages": messages,
            "message_count": len(all_messages),
            "omitted_earlier": max(0, len(all_messages) - _THREAD_MESSAGE_MAX),
        }

    return _cached(f"mail:thread:{safe}", load)


_HAL_FEED_BASE = "http://192.168.0.13:8088"
_HAL_DASH_TTL = 120.0


def _hal_feed(name: str) -> dict[str, Any]:
    return _weather_json(f"{_HAL_FEED_BASE}/{name}", timeout=2.5)


def _hal_entry(entry_id: str, name: str, loader) -> dict[str, Any]:
    try:
        return {"id": entry_id, "name": name, "state": "ready", "error": "", **loader()}
    except Exception as exc:
        return {"id": entry_id, "name": name, "state": "error", "updated": "", "error": f"HAL feed unavailable: {type(exc).__name__}"}


def _hal_metals() -> dict[str, Any]:
    feed = _hal_feed("silver_status.json")
    return {
        "updated": str(feed.get("updated") or ""),
        "source": str(feed.get("source") or ""),
        "unit": str(feed.get("unit") or ""),
        "silver": {"spot": _number(feed.get("spot")), "change": _number(feed.get("change")), "pct": _number(feed.get("pct"))},
        "gold": {"spot": _number(feed.get("gold_spot")), "change": _number(feed.get("gold_change")), "pct": _number(feed.get("gold_pct"))},
    }


def _hal_football() -> dict[str, Any]:
    feed = _hal_feed("football_status.json")
    team = feed.get("team") if isinstance(feed.get("team"), dict) else {}
    nxt = team.get("next") if isinstance(team.get("next"), dict) else {}
    return {
        "updated": str(feed.get("updated") or ""),
        "team": "Auburn",
        "record": str(team.get("record") or ""),
        "rank": str(team.get("rank") or ""),
        "next": {key: str(nxt.get(key) or "") for key in ("opp", "date", "time", "ha", "venue", "net")},
    }


_FOOTBALL_GAME_KEYS = ("id", "opp", "date", "time", "ha", "city", "net", "venue", "status", "time_valid", "neutral")
_FOOTBALL_MAX_GAMES = 30
_FOOTBALL_MAX_STORIES = 20


def _football_game(row: Any) -> dict[str, Any] | None:
    if not isinstance(row, dict):
        return None
    game: dict[str, Any] = {}
    for key in _FOOTBALL_GAME_KEYS:
        value = row.get(key)
        if key in ("neutral", "time_valid"):
            if isinstance(value, bool):
                game[key] = value
        elif value is not None and not isinstance(value, (dict, list)):
            game[key] = str(value)[:200]
    return game if game.get("opp") or game.get("date") else None


def football_feed() -> dict[str, Any]:
    """Schedule-relevant subset of HAL's existing football_status.json (read on request; no collector)."""

    def load() -> dict[str, Any]:
        url = f"{_HAL_FEED_BASE}/football_status.json"
        base = {"schema": "biggy.pa.football.v1", "source": "hal_football_status", "source_url": url}
        try:
            feed = _hal_feed("football_status.json")
        except Exception as exc:
            return {**base, "state": "error", "error": f"HAL feed unavailable: {type(exc).__name__}", "updated": "", "games": [], "stories": []}
        team = feed.get("team") if isinstance(feed.get("team"), dict) else {}
        games = []
        nxt = _football_game(team.get("next"))
        if nxt:
            games.append({**nxt, "feed_role": "next"})
        schedule = team.get("schedule") if isinstance(team.get("schedule"), list) else []
        for row in schedule[:_FOOTBALL_MAX_GAMES]:
            game = _football_game(row)
            if game:
                games.append({**game, "feed_role": "schedule"})
        stories = []
        for row in (feed.get("stories") or [])[:_FOOTBALL_MAX_STORIES]:
            if not isinstance(row, dict):
                continue
            link = str(row.get("link") or "")
            title = str(row.get("title") or "").strip()
            if not title or not link.startswith("https://"):
                continue
            stories.append({"title": title[:300], "source": str(row.get("source") or "")[:120], "link": link[:2000]})
        return {
            **base,
            "state": "ready",
            "error": "",
            "updated": str(feed.get("updated") or ""),
            "team": "Auburn",
            "record": str(team.get("record") or ""),
            "rank": str(team.get("rank") or ""),
            "schedule_provided": bool(schedule),
            "games": games,
            "stories": stories,
        }

    return _cached("hal:football", load)


def _hal_weather() -> dict[str, Any]:
    snap = weather_snapshot("32444")
    if not snap.get("ok"):
        raise RuntimeError("weather unavailable")
    today = (snap.get("forecast") or [{}])[0]
    return {
        "updated": str(snap.get("updated") or ""),
        "source": str(snap.get("source") or ""),
        "location": str(snap.get("location") or ""),
        "stale": bool(snap.get("stale")),
        "current": snap.get("current") or {},
        "today": today,
        "radar": "glass_only",
    }


def hal_dashboards() -> dict[str, Any]:
    """Summaries of existing HAL collector outputs; Oura stays on HAL Glass only (private)."""
    now = time.monotonic()
    with _LOCK:
        prior = _CACHE.get("hal:dashboards")
        if prior and now - prior[0] < _HAL_DASH_TTL:
            return prior[1]
    result = {
        "schema": "biggy.pa.hal_dashboards.v1",
        "entries": [
            _hal_entry("weather", "Weather & radar", _hal_weather),
            _hal_entry("metals", "Metals", _hal_metals),
            {"id": "oura", "name": "Oura", "state": "glass_only", "private": True, "updated": "", "error": ""},
            _hal_entry("football", "Auburn football", _hal_football),
        ],
    }
    with _LOCK:
        _CACHE["hal:dashboards"] = (now, result)
    return result


def _calendar_range(start_value: str = "", end_value: str = "") -> tuple[datetime, datetime]:
    now = datetime.now(timezone.utc)
    start = now
    end = now + timedelta(days=10)
    if start_value:
        start = datetime.fromisoformat(start_value.replace("Z", "+00:00"))
    if end_value:
        end = datetime.fromisoformat(end_value.replace("Z", "+00:00"))
    if start.tzinfo is None or end.tzinfo is None:
        raise ValueError("calendar range must include a timezone")
    if end <= start:
        raise ValueError("calendar range end must be after start")
    if end - start > timedelta(days=62):
        raise ValueError("calendar range cannot exceed 62 days")
    return start, end


def _calendar_id(value: Any) -> str:
    calendar_id = str(value or "primary").strip()
    if not _SAFE_CALENDAR_ID.fullmatch(calendar_id):
        raise ValueError("invalid calendar id")
    return calendar_id


def _calendar_pages(resource, params: dict, *, deadline: float) -> dict:
    rows, seen = [], set()
    token = None
    for _ in range(10):
        if time.monotonic() >= deadline:
            return {"items": rows, "complete": False, "error": "Calendar read deadline exceeded"}
        page = resource.list(**params, **({"pageToken": token} if token else {})).execute(num_retries=0)
        if not isinstance(page, dict) or not isinstance(page.get("items", []), list):
            raise RuntimeError("Invalid calendar response")
        rows.extend(page.get("items", []))
        token = page.get("nextPageToken")
        if not token:
            return {"items": rows, "complete": True, "error": ""}
        if token in seen:
            break
        seen.add(token)
    return {"items": rows, "complete": False, "error": "Calendar result is truncated"}


def _calendar_sources(*, _briefing_namespace: str = "", _force_refresh: bool = False) -> tuple[list[dict[str, Any]], str]:
    def load():
        fallback = [{"id": "primary", "summary": "Primary calendar", "primary": True,
                     "selected": True, "access_role": "owner", "background_color": "#34d399"}]
        if CALENDAR_LIST_SCOPE not in _token_scopes():
            return {"sources": fallback, "error": "Reconnect Google to verify all enabled calendars."}
        try:
            page = _calendar_pages(_google_service("calendar", "v3").calendarList(),
                                   {"maxResults": 250, "showHidden": False}, deadline=time.monotonic() + 20)
            found = []
            for item in page["items"]:
                if not isinstance(item, dict):
                    continue
                primary = bool(item.get("primary"))
                ident = "primary" if primary else _calendar_id(item.get("id"))
                found.append({"id": ident, "summary": str(item.get("summaryOverride") or item.get("summary") or ident),
                              "primary": primary, "selected": item.get("selected") is True,
                              "access_role": str(item.get("accessRole") or "reader"),
                              "background_color": str(item.get("backgroundColor") or "#334155"),
                              "foreground_color": str(item.get("foregroundColor") or "#f8fafc")})
            found.sort(key=lambda row: (not row["primary"], row["summary"].lower()))
            return {"sources": found or fallback, "error": page["error"]}
        except Exception as exc:
            return {"sources": fallback, "error": str(exc)}
    result = load() if _force_refresh else _cached("calendar:sources" if not _briefing_namespace else "briefing:" + _briefing_namespace + ":calendar:sources", load)
    return result["sources"], result["error"]


def _read_calendar_events(calendar_id: str, start: str, end: str, *, _briefing_namespace: str = "") -> dict:
    # Use the existing authenticated client directly: the old CLI projection lost
    # transparency and nextPageToken and spawned a process for each calendar.
    def load():
        result = _calendar_pages(_google_service("calendar", "v3").events(),
            {"calendarId": calendar_id, "timeMin": start, "timeMax": end,
             "maxResults": 250, "singleEvents": True, "orderBy": "startTime"},
            deadline=time.monotonic() + 25)
        events = []
        for item in result["items"]:
            if not isinstance(item, dict):
                continue
            events.append({**item,
                "start": (item.get("start") or {}).get("dateTime") or (item.get("start") or {}).get("date", ""),
                "end": (item.get("end") or {}).get("dateTime") or (item.get("end") or {}).get("date", ""),
                # Google Calendar defaults omitted transparency to opaque.
                "transparency": item.get("transparency") or "opaque"})
        return {"events": events, "complete": result["complete"], "error": result["error"]}
    return _cached(("briefing:" + _briefing_namespace + ":" if _briefing_namespace else "") + "calendar:events:" + "|".join((calendar_id, start, end)), load)


def _calendar_projection(item: dict, calendar_id: str, source: dict) -> dict:
    """One stable projection for ranged intake and exact occurrence reads."""
    normalized = dict(item)
    for name in ("start", "end"):
        value = item.get(name)
        if isinstance(value, dict):
            normalized[name] = value.get("dateTime") or value.get("date", "")
    normalized["transparency"] = item.get("transparency") or "opaque"
    return {**{key: str(normalized.get(key) or "") for key in
        ("id", "summary", "start", "end", "location", "description", "status", "transparency")},
        "calendar_id": calendar_id, "calendar_summary": source.get("summary") or calendar_id,
        "calendar_color": source.get("background_color") or "#34d399",
        "recurringEventId": str(item.get("recurringEventId") or ""),
        "originalStartTime": item.get("originalStartTime") if isinstance(item.get("originalStartTime"),dict) else None,
        "editable": calendar_id == "primary", "url": str(item.get("htmlLink") or "")}


def _briefing_calendar_occurrence(calendar_id: str, event_id: str, namespace: str) -> dict:
    calendar_id = _calendar_id(calendar_id)
    event_id = _safe_id(event_id, "event id")
    def load():
        connection = _connection_payload()
        if not connection.get("connected"):
            raise RuntimeError("Calendar is not connected")
        sources, error = _calendar_sources(_briefing_namespace=namespace)
        if error:
            raise RuntimeError("Calendar authority could not be verified")
        matches = [source for source in sources if source["id"] == calendar_id]
        if len(matches) != 1:
            raise RuntimeError("Calendar is not authorized")
        item = _google_service("calendar", "v3").events().get(calendarId=calendar_id, eventId=event_id).execute(num_retries=0)
        if not isinstance(item, dict) or item.get("id") != event_id or item.get("status") == "cancelled":
            raise RuntimeError("Calendar event is no longer available")
        return {**connection, "operational_state": "verified_read", "error": "", "events": [_calendar_projection(item, calendar_id, matches[0])],
                "coverage": {"complete": True}, "range": None,
                "briefing_acquired_at": datetime.now(timezone.utc).isoformat()}
    return _cached("briefing:" + namespace + ":calendar:occurrence:" + json.dumps([calendar_id, event_id], separators=(",", ":")), load)


def calendar_snapshot(start_value: str = "", end_value: str = "", calendar_ids: list[str] | None = None,
                      *, selected_only: bool = False, _briefing_namespace: str = "") -> dict[str, Any]:
    start, end = _calendar_range(start_value, end_value)
    requested = list(dict.fromkeys(_calendar_id(value) for value in (calendar_ids or ["primary"])))
    cache_key = ("calendar:selected:" if selected_only else "calendar:") + "|".join((start.isoformat(), end.isoformat(), *requested))

    def load():
        connection = _connection_payload()
        selected, sources, rows = requested, [], []
        overlay_error, errors, loaded, truncated = "", {}, [], []
        if connection["connected"]:
            sources, overlay_error = _calendar_sources(_briefing_namespace=_briefing_namespace) if _briefing_namespace else _calendar_sources()
            if selected_only:
                selected = list(dict.fromkeys(["primary"] + [str(source["id"]) for source in sources
                    if source.get("selected") is True and source.get("id")]))
            omitted = selected[12:]
            selected = selected[:12]
            by_id = {source["id"]: source for source in sources}
            deadline = time.monotonic() + 30
            futures = {ident: _CALENDAR_POOL.submit(_read_calendar_events, ident, start.isoformat(), end.isoformat(), **({"_briefing_namespace": _briefing_namespace} if _briefing_namespace else {}))
                       for ident in selected}
            for ident, future in futures.items():
                try:
                    result = future.result(timeout=max(0, deadline - time.monotonic()))
                    source = by_id.get(ident, {})
                    for item in result["events"]:
                        rows.append(_calendar_projection(item, ident, source))
                    if result["complete"]:
                        loaded.append(ident)
                    else:
                        truncated.append(ident)
                        errors[ident] = result.get("error") or "Calendar result is incomplete"
                except FutureTimeout:
                    future.cancel()
                    errors[ident] = "Calendar read deadline exceeded"
                except Exception as exc:
                    errors[ident] = str(exc)
        else:
            omitted = requested[12:]
            selected = requested[:12]
        error = "; ".join(f"{ident}: {message}" for ident, message in errors.items())
        if omitted:
            error = (error + "; " if error else "") + "Calendar limit reached; additional calendars were not checked"
        if _reconnect_required(error) or _reconnect_required(overlay_error):
            connection = {**connection, "connected": False, "write_ready": False,
                          "reason": "token_expired_or_revoked", "reconnect_required": True}
            error = "Google authorization expired. Reconnect Biggy to Google."
        complete = bool(connection["connected"] and not error and not overlay_error and len(loaded) == len(selected))
        rows.sort(key=lambda row: row["start"])
        return {"schema": "biggy.pa.calendar.v3", **connection,
            "operational_state": ("verified_read" if complete else "degraded") if connection["connected"] else "not_connected",
            "range": {"start": start.isoformat(), "end": end.isoformat()}, "calendar_sources": sources,
            "selected_calendar_ids": selected, "overlays_ready": not overlay_error, "overlay_error": overlay_error,
            "coverage": {"complete": complete, "requested": selected + omitted, "loaded": loaded,
                         "failed": errors, "truncated": truncated, "omitted": omitted},
            "events": rows, "error": error}
    def bounded_load():
        packet = load()
        if _briefing_namespace:
            packet["briefing_acquired_at"] = datetime.now(timezone.utc).isoformat()
        return packet
    return _cached(cache_key if not _briefing_namespace else "briefing:" + _briefing_namespace + ":" + cache_key, bounded_load)


def create_mail_draft(payload: dict[str, Any]) -> dict[str, Any]:
    if _mail_panel_requested(payload):return _mail_panel_action(payload,"draft")
    _require_scope(GMAIL_COMPOSE_SCOPE)
    recipients = _email_list(payload.get("to"), "to", required=True)
    cc = _email_list(payload.get("cc"), "cc")
    subject = _clean_text(payload.get("subject"), "subject", maximum=998, required=True)
    body_text = _clean_text(payload.get("body"), "body", maximum=50_000, required=True)

    message = MIMEText(body_text, "plain", "utf-8")
    message["To"] = ", ".join(recipients)
    message["Subject"] = subject
    if cc:
        message["Cc"] = ", ".join(cc)
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
    result = _google_service("gmail", "v1").users().drafts().create(
        userId="me", body={"message": {"raw": raw}}
    ).execute()
    draft_id = _safe_id(result.get("id"), "draft_id")
    _invalidate("mail")
    return {
        "schema": "biggy.pa.mail_draft.v1",
        "ok": True,
        "status": "drafted",
        "draft": {
            "id": draft_id,
            "to": ", ".join(recipients),
            "cc": ", ".join(cc),
            "subject": subject,
            "body": body_text,
        },
    }


def send_mail_draft(payload: dict[str, Any], *, _owner_review=None) -> dict[str, Any]:
    if _mail_panel_requested(payload):return _mail_panel_action(payload,"send",_owner_review=_owner_review)
    raise PermissionError("Send requires the exact signed-in owner Mail review")


def discard_mail_draft(payload: dict[str, Any], *, _owner_review=None) -> dict[str, Any]:
    if _mail_panel_requested(payload):return _mail_panel_action(payload,"discard",_owner_review=_owner_review)
    raise PermissionError("Discard requires the exact signed-in owner Mail review")


def _calendar_event_body(payload: dict[str, Any], *, partial: bool = False) -> dict[str, Any]:
    body: dict[str, Any] = {}
    if partial and ("start" in payload) != ("end" in payload):
        raise ValueError("start and end must be updated together")
    if not partial or "summary" in payload:
        body["summary"] = _clean_text(payload.get("summary"), "summary", maximum=500, required=True)
    for key, maximum in (("location", 1000), ("description", 10_000)):
        if key in payload:
            body[key] = _clean_text(payload.get(key), key, maximum=maximum)
    if not partial or "start" in payload:
        body["start"] = {"dateTime": _event_time(payload.get("start"), "start")}
    if not partial or "end" in payload:
        body["end"] = {"dateTime": _event_time(payload.get("end"), "end")}
    if "start" in body and "end" in body:
        start = datetime.fromisoformat(body["start"]["dateTime"].replace("Z", "+00:00"))
        end = datetime.fromisoformat(body["end"]["dateTime"].replace("Z", "+00:00"))
        if end <= start:
            raise ValueError("end must be after start")
    if partial and not body:
        raise ValueError("at least one calendar field is required")
    return body


def create_calendar_event(payload: dict[str, Any], *, _authority_check=None) -> dict[str, Any]:
    if payload.get("schema") == "daily-appointment-create-v1":
        try:return _create_daily_appointment(payload)
        except (ValueError,PermissionError) as exc:
            return {"schema":"biggy.daily.appointment-receipt.v1","status":"not_submitted","effect_started":False,"operation_id":payload.get("operation_id"),"error":str(exc)}
    from api.pa_calendar_writes import action
    import sys
    return action(sys.modules[__name__], payload, 'create', _authority_check)


def update_calendar_event(payload: dict[str, Any], *, _authority_check=None) -> dict[str, Any]:
    from api.pa_calendar_writes import action
    import sys
    return action(sys.modules[__name__], payload, 'update', _authority_check)


def delete_calendar_event(payload: dict[str, Any], *, _owner_check=None) -> dict[str, Any]:
    if not callable(_owner_check):
        raise PermissionError("Calendar deletion is unavailable to workers; no event was deleted")
    _owner_check()
    _require_scope(CALENDAR_EVENTS_SCOPE)
    event_id = _safe_id(payload.get("event_id"), "event_id")
    if payload.get("confirmed") is not True:
        raise ValueError("Explicit owner delete confirmation required")
    _owner_check()
    _google_service("calendar", "v3").events().delete(calendarId="primary", eventId=event_id, sendUpdates="none").execute(num_retries=0)
    _daily_invalidate_calendar_cache()
    return {"schema":"biggy.pa.calendar_event.v1", "ok":True, "status":"deleted", "event_id":event_id}


def calendar_write_context(calendar_id='primary', event_id=None):
    from api.pa_calendar_writes import context
    import sys
    return context(sys.modules[__name__], calendar_id, event_id)


def briefing_snapshot(kind: str, profile_home: Path, start: str = "", end: str = "", *, calendar_id: str | None = None, event_id: str | None = None, calendar_ids: list[str] | None = None) -> dict[str, Any]:
    """Owner UI read with account-bound cache and acquisition-generation fences.

    No credential contents are hashed or returned. The file stat identity is a
    private change fence only; the public account binding derives from Google.
    Legacy snapshot calls and their cache keys remain unchanged.
    """
    if kind not in {"mail", "calendar"}:
        raise ValueError("Unsupported briefing Google source")
    if (calendar_id is not None or event_id is not None) and (kind != "calendar" or not isinstance(calendar_id, str) or not calendar_id or not isinstance(event_id, str) or not event_id):
        raise ValueError("Exact calendar and event IDs are required")
    if calendar_ids is not None and (kind != "calendar" or not isinstance(calendar_ids, list) or len(calendar_ids)>12 or any(not isinstance(value,str) or not value or len(value)>512 for value in calendar_ids) or len(set(calendar_ids))!=len(calendar_ids)):
        raise ValueError("Invalid selected calendars")
    home = Path(profile_home).resolve()
    if home != _hermes_home().resolve():
        raise RuntimeError("Google source profile is not qualified")
    def fence():
        _script, token, _client = _google_paths()
        info = token.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise RuntimeError("Google authorization file is not qualified")
        with _LOCK:
            generation = _CACHE_GENERATION
        return (generation, info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)
    before = fence()
    service = _google_service("gmail", "v1")
    def identity():
        data = service.users().getProfile(userId="me").execute(num_retries=0)
        value = data.get("emailAddress")
        if not isinstance(value, str) or not value.strip() or len(value) > 512 or any(ord(c) < 33 for c in value):
            raise RuntimeError("Google account identity is not qualified")
        return value, None
    ident, zone = identity()
    if fence() != before:
        raise RuntimeError("Google authorization changed during qualification")
    account_id = "google:" + hashlib.sha256(ident.encode()).hexdigest()[:24]
    private_namespace = hashlib.sha256(repr((str(home), account_id, before)).encode()).hexdigest()
    if calendar_ids is not None:
        sources, error = _calendar_sources(_briefing_namespace=private_namespace)
        if error or any(value not in {row["id"] for row in sources} for value in calendar_ids):
            raise RuntimeError("Selected calendars could not be authorized")
        packet = calendar_snapshot(start, end, calendar_ids, _briefing_namespace=private_namespace) if calendar_ids else {
            "connected":True,"operational_state":"verified_read","error":"","calendar_sources":sources,"events":[],
            "coverage":{"complete":True,"requested":[],"loaded":[],"failed":{},"truncated":[],"omitted":[]},"range":{"start":start,"end":end},"briefing_acquired_at":datetime.now(timezone.utc).isoformat()}
    else:
        packet = (_briefing_calendar_occurrence(calendar_id, event_id, private_namespace) if event_id is not None else
                  mail_snapshot(_briefing_namespace=private_namespace) if kind == "mail" else calendar_snapshot(start, end, ["primary"], _briefing_namespace=private_namespace))
    after_ident, after_zone = identity()
    if fence() != before or after_ident != ident or after_zone != zone:
        raise RuntimeError("Google account changed during source acquisition")
    if not packet.get("connected") or (packet.get("error") and calendar_ids is None) or packet.get("operational_state") not in {"verified_read", "degraded"}:
        raise RuntimeError("Google source read is unavailable")
    if kind == "mail":
        # All Workspace/PA Email acquisitions feed the same enabled local rule.
        # Account and credential fences above have already qualified these bytes.
        try:
            from api.email_subscriptions import observe_pane
            packet["subscription_filter"]=observe_pane(home,packet.get("messages",[]),{"binding_id":_daily_profile(home),"account_id":account_id})
        except Exception:
            packet["subscription_filter"]={"state":"unavailable","message":"Email filtering is unavailable; mail remains readable."}
    return {**packet, "briefing_account_id": account_id, "briefing_primary_calendar_id": "primary" if kind == "calendar" else None,
            "briefing_timezone": zone, "briefing_cache_ttl_seconds": _CACHE_TTL,
            "briefing_checked_at": datetime.now(timezone.utc).isoformat()}


# Daily's explicit account-bound read/create contract. Legacy Calendar operations above are unchanged.
def _daily_fence():
    _script, token, _client = _google_paths()
    info=token.lstat()
    if not stat.S_ISREG(info.st_mode):raise RuntimeError("Calendar authorization is unavailable")
    with _LOCK:generation=_CACHE_GENERATION
    return (generation,info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns)


def _daily_profile(home):
    home=Path(home).resolve()
    if home!=_hermes_home().resolve():raise PermissionError("Calendar profile changed")
    return "profile:"+hashlib.sha256(str(home).encode()).hexdigest()[:24]


def _daily_account():
    item=_google_service("gmail","v1").users().getProfile(userId="me").execute(num_retries=0)
    value=item.get("emailAddress")
    if not isinstance(value,str) or not value or len(value)>512 or any(ord(c)<33 for c in value):raise RuntimeError("Calendar account is unavailable")
    return "google:"+hashlib.sha256(value.encode()).hexdigest()[:24]


def _daily_generation(home,account,fence):
    return hashlib.sha256(repr((str(Path(home).resolve()),account,fence)).encode()).hexdigest()


def _daily_destination(sources):
    matches=[row for row in sources if row.get("summary")=="Scheduled Chaos"]
    if len(matches)!=1 or matches[0].get("id")!="primary" or matches[0].get("primary") is not True or matches[0].get("access_role")!="owner":
        raise PermissionError("Scheduled Chaos is not uniquely available as your writable primary calendar")
    return matches[0]


def daily_calendar_snapshot(home,day,zone_name,calendar_ids):
    if not isinstance(calendar_ids,list) or len(calendar_ids)>12 or any(not isinstance(value,str) or not value or len(value)>512 for value in calendar_ids) or len(set(calendar_ids))!=len(calendar_ids):raise ValueError("Choose valid calendar IDs")
    profile=_daily_profile(home)
    if not isinstance(day,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",day) or not isinstance(zone_name,str) or len(zone_name)>100:raise ValueError("Choose a valid date and timezone")
    zone=ZoneInfo(zone_name);date=datetime.strptime(day,"%Y-%m-%d").date();start=datetime.combine(date,datetime.min.time(),zone);end=datetime.combine(date+timedelta(days=1),datetime.min.time(),zone)
    before=_daily_fence();packet=briefing_snapshot("calendar",Path(home),start.isoformat(),end.isoformat(),calendar_ids=calendar_ids)
    account=packet["briefing_account_id"]
    if _daily_fence()!=before:raise RuntimeError("Calendar authorization changed; refresh before continuing")
    destination=None;destination_error=""
    try:destination=_daily_destination(packet.get("calendar_sources",[]))
    except PermissionError as exc:destination_error=str(exc)
    return {"schema":"biggy.daily.calendar.v1","binding_id":profile,"account_id":account,"generation":_daily_generation(home,account,before),
        "date":day,"timezone":zone_name,"range":{"start":start.isoformat(),"end":end.isoformat()},"calendar_ids":calendar_ids,"selected_calendar_ids":calendar_ids,
        "calendar_sources":packet.get("calendar_sources",[]),"events":packet.get("events",[]),"coverage":packet.get("coverage",{}),
        "destination":{ "available":destination is not None,"id":destination["id"] if destination else None,"summary":"Scheduled Chaos","reason":destination_error},
        "checked_at":datetime.now(timezone.utc).isoformat(),"cache_ttl_seconds":_CACHE_TTL}


def _daily_local_time(date_value,time_value,zone):
    if not isinstance(date_value,str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}",date_value) or not isinstance(time_value,str) or not re.fullmatch(r"\d{2}:\d{2}",time_value):raise ValueError("Choose a valid appointment date and time")
    wall=datetime.fromisoformat(date_value+"T"+time_value);first=wall.replace(tzinfo=zone,fold=0);second=wall.replace(tzinfo=zone,fold=1)
    valid=[value for value in (first,second) if value.astimezone(timezone.utc).astimezone(zone).replace(tzinfo=None)==wall]
    if not valid:raise ValueError("This time does not exist because the clocks change; choose another time")
    if len({value.utcoffset() for value in valid})>1:raise ValueError("This time is ambiguous because the clocks change; choose an unambiguous time")
    return valid[0]


def _create_daily_appointment(payload):
    if set(payload)!={"schema","mode","operation_id","expected","appointment"} or payload.get("mode") not in {"save","check"}:raise ValueError("Invalid Daily appointment request")
    operation=str(uuid.UUID(payload["operation_id"]))
    if operation!=payload["operation_id"]:raise ValueError("Invalid appointment operation identity")
    expected=payload["expected"];appointment=payload["appointment"]
    if not isinstance(expected,dict) or set(expected)!={"binding_id","account_id","calendar_id","generation"} or any(not isinstance(v,str) or not v or len(v)>256 for v in expected.values()):raise ValueError("Calendar identity is required")
    if not isinstance(appointment,dict) or set(appointment) not in ({"summary","date","start_time","end_date","end_time","location","description","timezone"},{"summary","date","start_time","end_date","end_time","location","description","timezone","recurrence"}):raise ValueError("Invalid appointment fields")
    if any(not isinstance(value,str) or len(value)>10000 for value in appointment.values()):raise ValueError("Invalid appointment field")
    recurrence=appointment.get("recurrence","none")
    if recurrence not in {"none","daily","weekly","monthly"}:raise ValueError("Choose a valid repeat frequency")
    zone_name=appointment["timezone"]
    if not isinstance(zone_name,str) or len(zone_name)>100:raise ValueError("Appointment timezone is required")
    zone=ZoneInfo(zone_name);start=_daily_local_time(appointment["date"],appointment["start_time"],zone);end=_daily_local_time(appointment["end_date"],appointment["end_time"],zone)
    body=_calendar_event_body({"summary":appointment["summary"],"start":start.isoformat(),"end":end.isoformat(),"location":appointment["location"],"description":appointment["description"]})
    if recurrence!="none":
        body["recurrence"]=["RRULE:FREQ="+recurrence.upper()]
        for key in ("start","end"):body[key]["timeZone"]=zone_name
    from api.profiles import get_active_hermes_home
    home=get_active_hermes_home();profile=_daily_profile(home);before=_daily_fence();account=_daily_account()
    private_namespace=hashlib.sha256(repr((str(Path(home).resolve()),account,before)).encode()).hexdigest();sources,error=_calendar_sources(_briefing_namespace=private_namespace,_force_refresh=True)
    if error:raise PermissionError("Calendar authority could not be verified")
    destination=_daily_destination(sources)
    if expected["binding_id"]!=profile or expected["account_id"]!=account or expected["calendar_id"]!=destination["id"]:raise PermissionError("Calendar account or destination changed; refresh before saving")
    if _daily_fence()!=before:raise RuntimeError("Calendar authorization changed; check the saved result before continuing")
    event_id="bdda"+hashlib.sha256(operation.encode()).hexdigest();fingerprint=hashlib.sha256(json.dumps({"body":body,"account":account,"calendar":destination["id"],"profile":profile},sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    request_hash=hashlib.sha256(json.dumps({"operation_id":operation,"appointment":appointment,"expected":{k:expected[k] for k in ("binding_id","account_id","calendar_id")}},sort_keys=True,separators=(",",":"),ensure_ascii=False).encode()).hexdigest()
    private={"biggy_daily_operation":operation,"biggy_daily_payload":fingerprint,"biggy_daily_request":request_hash};resource=_google_service("calendar","v3").events()
    def still_bound():
        try:
            if _daily_profile(get_active_hermes_home())!=profile or Path(get_active_hermes_home()).resolve()!=Path(home).resolve() or _daily_fence()!=before or _daily_account()!=account:raise RuntimeError("changed")
        except Exception:raise RuntimeError("Calendar authorization changed; save status is uncertain. Check the saved result") from None
    def existing():
        try:return resource.get(calendarId=destination["id"],eventId=event_id).execute(num_retries=0)
        except Exception as exc:
            if getattr(getattr(exc,"resp",None),"status",None)==404:return None
            raise RuntimeError("The saved result could not be checked; nothing was resent") from None
    def verified(item):
        if not isinstance(item,dict) or item.get("id")!=event_id or item.get("status")=="cancelled" or (item.get("extendedProperties")or{}).get("private")!=private:raise ValueError("This operation has a different or unavailable saved appointment; nothing was resent")
        for key in ("summary","location","description"):
            if str(item.get(key)or"")!=str(body.get(key)or""):raise ValueError("The saved appointment differs from this draft; nothing was resent")
        if item.get("recurrence",[])!=body.get("recurrence",[]):raise ValueError("The saved appointment repeat frequency differs; nothing was resent")
        for key in ("start","end"):
            if recurrence!="none" and (item.get(key)or{}).get("timeZone")!=zone_name:raise ValueError("The saved recurring appointment timezone differs; nothing was resent")
            actual=(item.get(key)or{}).get("dateTime")
            if not isinstance(actual,str) or datetime.fromisoformat(actual.replace("Z","+00:00"))!=datetime.fromisoformat(body[key]["dateTime"]):raise ValueError("The saved appointment time differs; nothing was resent")
        try:
            fresh_sources,fresh_error=_calendar_sources(_briefing_namespace=private_namespace,_force_refresh=True)
            if fresh_error or _daily_destination(fresh_sources)["id"]!=destination["id"]:raise RuntimeError("changed")
        except Exception:raise RuntimeError("Calendar destination changed; save status is uncertain. Check the saved result") from None
        still_bound();_daily_invalidate_calendar_cache()
        return {"schema":"biggy.daily.appointment-receipt.v1","status":"saved","operation_id":operation,"payload_hash":fingerprint,"request_hash":request_hash,"binding_id":profile,"account_id":account,"calendar_id":destination["id"],"event":{"id":event_id,"summary":body["summary"]}}
    item=existing()
    if item is not None:
        try:return verified(item)
        except Exception:raise RuntimeError("Saved appointment could not be verified; status is uncertain. Nothing was resent") from None
    still_bound()
    if payload["mode"]=="check":return {"schema":"biggy.daily.appointment-receipt.v1","status":"not_found","operation_id":operation,"request_hash":request_hash,"binding_id":profile,"account_id":account,"calendar_id":destination["id"],"event":{"id":event_id}}
    if expected["generation"]!=_daily_generation(home,account,before):raise PermissionError("Calendar connection changed; refresh before saving")
    _require_scope(CALENDAR_EVENTS_SCOPE);still_bound()
    try:item=resource.insert(calendarId=destination["id"],body={**body,"id":event_id,"extendedProperties":{"private":private}},sendUpdates="none").execute(num_retries=0)
    except Exception as exc:
        if getattr(getattr(exc,"resp",None),"status",None)==409:
            item=existing()
            if item is None:raise RuntimeError("Save status is uncertain; check the saved result") from None
        else:raise RuntimeError("Save status is uncertain; check the saved result before continuing") from None
    try:return verified(item)
    except Exception:raise RuntimeError("Save status is uncertain. Check the saved result before continuing") from None



def _daily_invalidate_calendar_cache():
    global _CACHE_GENERATION
    with _LOCK:
        _CACHE_GENERATION+=1
        for key in tuple(_CACHE):
            if key.startswith("calendar:") or (key.startswith("briefing:") and ":calendar:" in key):_CACHE.pop(key,None)


def calendar_visual_context():
    """Read-only account/calendar qualification; returns local commit fence."""
    from api.profiles import get_active_hermes_home
    home=get_active_hermes_home();profile=_daily_profile(home);before=_daily_fence();account=_daily_account()
    private_namespace=hashlib.sha256(repr((str(Path(home).resolve()),account,before)).encode()).hexdigest()
    sources,error=_calendar_sources(_briefing_namespace=private_namespace)
    if error:raise RuntimeError('Calendar colors could not be qualified')
    def still_bound():
        if _daily_profile(get_active_hermes_home())!=profile or _daily_fence()!=before:raise PermissionError('Calendar account changed; refresh colors')
    still_bound()
    return {'binding_id':profile,'account_id':account,'generation':_daily_generation(home,account,before),'calendar_ids':[str(s['id']) for s in sources if s.get('id')]},still_bound


def verify_created_calendar_visual(context,created,calendar_id,still_bound):
    """READ exact saved Daily master and markers; never trusts a browser receipt."""
    if not isinstance(created,dict) or set(created)!={'operation_id','payload_hash','request_hash','event_id'}:raise ValueError('Exact saved appointment identity required')
    operation=str(uuid.UUID(created['operation_id']))
    if operation!=created['operation_id']:raise ValueError('Invalid saved operation')
    event_id='bdda'+hashlib.sha256(operation.encode()).hexdigest()
    if created['event_id']!=event_id or any(not isinstance(created[k],str) or not re.fullmatch('[a-f0-9]{64}',created[k]) for k in ('payload_hash','request_hash')):raise ValueError('Saved appointment identity mismatch')
    if calendar_id!='primary' or calendar_id not in context['calendar_ids']:raise PermissionError('Saved appointment calendar changed')
    still_bound()
    item=_google_service('calendar','v3').events().get(calendarId=calendar_id,eventId=event_id).execute(num_retries=0)
    private={'biggy_daily_operation':operation,'biggy_daily_payload':created['payload_hash'],'biggy_daily_request':created['request_hash']}
    if not isinstance(item,dict) or item.get('id')!=event_id or item.get('status')=='cancelled' or item.get('recurringEventId') or (item.get('extendedProperties')or{}).get('private')!=private:raise ValueError('Saved appointment markers could not be verified')
    still_bound()
    return event_id


def calendar_visual_snapshot(start,end,calendar_ids):
    """Opt-in Workspace READ; account-scoped cache and additive row identity."""
    context,fence=calendar_visual_context()
    namespace='workspace-visual:'+hashlib.sha256(repr(context).encode()).hexdigest()
    packet=calendar_snapshot(start,end,calendar_ids,_briefing_namespace=namespace)
    fence()
    identity={key:context[key] for key in ('binding_id','account_id','generation')}
    # Failed/unknown rows remain visible with provider colors, never a false account tag.
    qualified=(packet.get('schema')=='biggy.pa.calendar.v3' and packet.get('connected') is True
        and packet.get('reconnect_required') is not True)
    rows=[]
    for row in packet.get('events',[]):
        if not isinstance(row,dict):rows.append(row);continue
        safe=(qualified and isinstance(row.get('id'),str) and bool(row['id']) and len(row['id'])<=512
            and row.get('calendar_id') in (calendar_ids or ['primary']) and row.get('calendar_id') in context['calendar_ids'])
        rows.append({**row,'visual_context':identity if safe else None})
    return {**packet,'visual_context':identity if qualified else None,'events':rows}


# Shared PA/Workspace Mail opt-in. Legacy mail functions remain separate.
def _mail_panel_requested(payload):
    return isinstance(payload,dict) and bool(set(payload)&{'schema','operation_id','expected','action','review_hash','message'})


def mail_panel_snapshot(home):
    home=Path(home).resolve();binding=_daily_profile(home)
    connection=_connection_payload()
    if not connection.get('connected'):
        from api.profiles import get_active_hermes_home
        if Path(get_active_hermes_home()).resolve()!=home:raise PermissionError('Mail profile changed')
        return {'schema':'biggy.mail.panel.v1','context':None,'connected':False,'write_ready':False,'oauth_ready':bool(connection.get('oauth_ready')),'operational_state':'not_connected','messages':[],'drafts':[],'error':False,'inbox_limit':10,'draft_limit':5,'inbox_days':7}
    before=_daily_fence()
    packet=briefing_snapshot('mail',home)
    account=packet['briefing_account_id']
    _mail_panel_bound(home,binding,account,before)
    return {'subscription_filter':packet.get('subscription_filter'),'schema':'biggy.mail.panel.v1','context':{'binding_id':binding,'account_id':account,'generation':_daily_generation(home,account,before)},
            'connected':packet.get('connected') is True,'write_ready':packet.get('write_ready') is True,'operational_state':packet.get('operational_state'),
            'messages':packet.get('messages',[]),'drafts':packet.get('drafts',[]),'error':bool(packet.get('error')),
            'checked_at':packet.get('briefing_checked_at'),'cache_ttl_seconds':_CACHE_TTL,'inbox_limit':10,'draft_limit':5,'inbox_days':7}


def _mail_panel_bound(home,binding,account,fence):
    from api.profiles import get_active_hermes_home
    if Path(get_active_hermes_home()).resolve()!=home or _daily_profile(home)!=binding or _daily_fence()!=fence or _daily_account()!=account or _daily_fence()!=fence:
        raise PermissionError('Mail account or authorization changed; refresh before continuing')


def _mail_panel_invalidate():
    global _CACHE_GENERATION
    with _LOCK:
        _CACHE_GENERATION+=1
        for key in tuple(_CACHE):
            if key=='mail' or key.startswith('mail:') or key.startswith('briefing:') and (key.endswith(':mail') or ':mail:' in key):_CACHE.pop(key,None)


def _mail_panel_review(resource,draft_id):
    from email import policy
    from email.parser import BytesParser
    result=resource.get(userId='me',id=draft_id,format='raw').execute(num_retries=0)
    if not isinstance(result,dict) or result.get('id')!=draft_id or not isinstance(result.get('message'),dict):raise ValueError('Draft identity could not be verified')
    raw=result['message'].get('raw')
    if not isinstance(raw,str) or not raw or len(raw)>400000:raise ValueError('Draft content could not be verified')
    try:content=base64.b64decode(raw.replace('-','+').replace('_','/')+'='*(-len(raw)%4),validate=True)
    except Exception:raise ValueError('Draft content could not be verified') from None
    if not content or len(content)>256000:raise ValueError('Draft content is too large to review')
    message_id=_safe_id(result['message'].get('id'),'message id');thread_id=_safe_id(result['message'].get('threadId'),'thread id')
    fingerprint=hashlib.sha256(json.dumps({'raw_sha256':hashlib.sha256(content).hexdigest(),'message_id':message_id,'thread_id':thread_id},sort_keys=True,separators=(',',':')).encode()).hexdigest();message=BytesParser(policy=policy.default).parsebytes(content)
    supported=not message.defects and not message.is_multipart() and message.get_content_type()=='text/plain' and not message.get_filename() and message.get_content_disposition() not in ('attachment',)
    # No hidden recipients or ambiguous duplicate headers can pass this review.
    for name in ('To','Cc','Bcc','Subject','Content-Type','Content-Transfer-Encoding','From','In-Reply-To','References'):
        values=message.get_all(name,[])
        if len(values)>1 or name=='Bcc' and values:supported=False
    encoding=str(message.get('Content-Transfer-Encoding')or'7bit').lower()
    if encoding not in ('7bit','8bit','quoted-printable','base64'):supported=False
    try:
        encoded=message.get_payload(decode=False)
        decoded=message.get_payload(decode=True)or b''
        if encoding=='base64':
            if not isinstance(encoded,str) or base64.b64decode(re.sub(r'\s+','',encoded).encode('ascii'),validate=True)!=decoded:supported=False
        if encoding=='quoted-printable' and (not isinstance(encoded,str) or any(ord(ch)>126 for ch in encoded) or re.search(r'=(?![0-9a-fA-F]{2}|\r?\n)',encoded)):supported=False
        if encoding=='7bit' and any(value>127 for value in decoded):supported=False
        body=decoded.decode(message.get_content_charset()or'utf-8',errors='strict') if not message.is_multipart() else ''
        if len(body)>50000:supported=False
    except (LookupError,UnicodeError,ValueError):body='';supported=False
    if message.get_all('Reply-To',[]) or any(str(name).lower().startswith('resent-') for name in message.keys()):supported=False
    try:_email_list(str(message.get('To')or''),'to',required=True);_email_list(str(message.get('Cc')or''),'cc')
    except ValueError:supported=False
    if message.defects:supported=False
    for name in ('To','Cc','Subject','From'):
        if any(getattr(header,'defects',()) for header in message.get_all(name,[])):supported=False
    return {'id':draft_id,'message_id':message_id,'thread_id':thread_id,'in_reply_to':str(message.get('In-Reply-To')or'').strip(),'references':' '.join(str(message.get('References')or'').split()),'review_hash':fingerprint,'supported':bool(supported),
            'from':str(message.get('From')or''),'to':str(message.get('To')or''),'cc':str(message.get('Cc')or''),'subject':str(message.get('Subject')or''),'body':body if supported else '',
            'reason':'' if supported else 'This draft has content or headers this screen cannot safely review. Keep it and review it in Gmail.'}


def _mail_panel_action(payload,action,*,_owner_review=None):
    started=False;operation=payload.get('operation_id');expected=payload.get('expected');digest=None
    try:
        if not isinstance(operation,str) or str(uuid.UUID(operation))!=operation:raise ValueError('Invalid mail operation identity')
        if action not in ('draft','reply','send','discard'):raise ValueError('Unsupported mail action')
        if action in ('send','discard'):
            from api.pa_mail_owner import check
            check(_owner_review,action,payload)
        allowed=({'schema','operation_id','expected','action','message'} if action=='draft' else {'schema','operation_id','expected','action','reply_context','body'} if action=='reply' else {'schema','operation_id','expected','action','draft_id','review_hash','confirmed'})
        if payload.get('schema')!='workspace-mail-action-v1' or set(payload)!=allowed or payload.get('action')!=action or not isinstance(expected,dict) or set(expected)!={'binding_id','account_id','generation'} or any(not isinstance(value,str) or not 0<len(value)<=256 for value in expected.values()):raise ValueError('Invalid bound mail request')
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
        if action=='draft':
            values=payload['message']
            if not isinstance(values,dict) or set(values)!={'to','cc','subject','body'}:raise ValueError('Invalid mail fields')
            recipients=_email_list(values['to'],'to',required=True);cc=_email_list(values['cc'],'cc');subject=_clean_text(values['subject'],'subject',maximum=998,required=True);body_text=_clean_text(values['body'],'body',maximum=50000,required=True)
            message=MIMEText(body_text,'plain','utf-8');message['To']=', '.join(recipients);message['Subject']=subject
            if cc:message['Cc']=', '.join(cc)
            raw=base64.urlsafe_b64encode(message.as_bytes()).decode('ascii')
        elif action=='reply':
            if not isinstance(payload['body'],str):raise ValueError('Plain-text reply body required')
            body_text=_clean_text(payload['body'],'body',maximum=50000,required=True)
        else:
            draft_id=_safe_id(payload['draft_id'],'draft_id')
            if payload.get('confirmed') is not True:raise ValueError('Explicit confirmation is required')
            if not isinstance(payload['review_hash'],str) or not re.fullmatch(r'[0-9a-f]{64}',payload['review_hash']):raise ValueError('Qualified draft review is required')
        from api.profiles import get_active_hermes_home
        home=Path(get_active_hermes_home()).resolve()
        from api.pa_mail_operations import existing
        if existing(home,operation):raise BlockingIOError('Original operation retained; outcome may exist, never resend')
        binding=_daily_profile(home);before=_daily_fence();account=_daily_account()
        if expected!={'binding_id':binding,'account_id':account,'generation':_daily_generation(home,account,before)}:raise PermissionError('Mail account or authorization changed; refresh and review before continuing')
        _require_scope(GMAIL_COMPOSE_SCOPE)
        resource=_google_service('gmail','v1').users().drafts()
        _mail_panel_bound(home,binding,account,before)
        reply_meta=None
        if action=='reply':
            from api.pa_mail_reply import build
            import sys
            reply_message,reply_meta=build(sys.modules[__name__],payload['reply_context'],body_text,expected)
            _mail_panel_bound(home,binding,account,before)
        if action in ('send','discard'):
            review=_mail_panel_review(resource,draft_id)
            _mail_panel_bound(home,binding,account,before)
            if not review['supported'] or review['review_hash']!=payload['review_hash']:
                return {'schema':'biggy.mail.action.v1','state':'review_changed','effect_started':False,'operation_id':operation,'payload_hash':digest,**expected,'draft':review}
        if action in ('send','discard'):
            from api.pa_mail_owner import consume
            consume(_owner_review,action,payload)
        from api.pa_mail_operations import reserve
        reserve(home,operation,digest,action)
        _mail_panel_bound(home,binding,account,before)
        started=True
        if action in ('draft','reply'):
            result=resource.create(userId='me',body={'message':reply_message if action=='reply' else {'raw':raw}}).execute(num_retries=0)
            draft_id=_safe_id(result.get('id'),'draft_id')
            _mail_panel_bound(home,binding,account,before)
            review=_mail_panel_review(resource,draft_id)
            if action=='reply':
                from api.pa_mail_reply import verify_review
                verify_review(review,reply_meta)
        elif action=='send':result=resource.send(userId='me',body={'id':draft_id}).execute(num_retries=0)
        else:result=resource.delete(userId='me',id=draft_id).execute(num_retries=0)
        _mail_panel_bound(home,binding,account,before)
        if action=='send' and (not isinstance(result,dict) or not isinstance(result.get('id'),str) or not result['id']):raise RuntimeError('Mail result could not be verified')
        if action=='send':_safe_id(result['id'],'message id')
        _mail_panel_invalidate()
        after=_daily_fence()
        if after[1:]!=before[1:]:raise PermissionError('Mail authorization changed after the action')
        _mail_panel_bound(home,binding,account,after)
        receipt={'schema':'biggy.mail.action.v1','state':{'draft':'drafted','reply':'drafted','send':'sent','discard':'discarded'}[action],'operation_id':operation,'payload_hash':digest,
                 'binding_id':binding,'account_id':account,'generation':_daily_generation(home,account,after)}
        if action in ('draft','reply'):receipt['draft']=review
        if action=='send':receipt['message_id']=result['id']
        if action=='discard':receipt['draft_id']=draft_id
        return receipt
    except Exception as error:
        if isinstance(error,BlockingIOError):started=True
        # Provider errors/404s do not establish that a draft was sent/discarded.
        # A client must retain this operation and never automatically replay it.
        if digest is None:
            try:digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()
            except Exception:digest=''
        return {'schema':'biggy.mail.action.v1','state':'uncertain' if started else 'not_submitted','effect_started':started,
                'operation_id':operation,'payload_hash':digest,'binding_id':expected.get('binding_id') if isinstance(expected,dict) else None,
                'account_id':expected.get('account_id') if isinstance(expected,dict) else None,
                'error':'Mail outcome is unknown. Nothing will be resent.' if started else 'Nothing was submitted. Refresh this account and review the draft or correct its fields before confirming again.'}


def mail_reply_context(thread_id,message_id=None):
    from api.pa_mail_reply import context
    import sys
    return context(sys.modules[__name__],thread_id,message_id)


def create_mail_reply_draft(payload):
    if not isinstance(payload,dict):raise ValueError("Bound reply object required")
    return _mail_panel_action(payload,"reply")


def mail_draft_review(draft_id):
    """Reopen a saved draft from current account metadata; no send or deletion."""
    from api.profiles import get_active_hermes_home
    home=Path(get_active_hermes_home()).resolve();binding=_daily_profile(home);before=_daily_fence();account=_daily_account()
    if account!='google:'+hashlib.sha256(b'flabouy@gmail.com').hexdigest()[:24]:raise PermissionError('Existing FlaBouy Gmail account required')
    review=_mail_panel_review(_google_service('gmail','v1').users().drafts(),_safe_id(draft_id,'draft id'))
    _mail_panel_bound(home,binding,account,before)
    return {'schema':'biggy.mail.draft-review.v1','context':{'binding_id':binding,'account_id':account,'generation':_daily_generation(home,account,before)},'draft':review}
