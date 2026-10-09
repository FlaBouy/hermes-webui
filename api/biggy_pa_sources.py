"""Profile-scoped Google PA sources and guarded write actions for Biggy.

Credentials remain under ``HERMES_HOME`` and are never returned to the
browser.  Mail is draft-first: creating a draft is separate from the explicit,
confirmed send action.  Calendar writes are validated here and destructive
actions require an explicit confirmation flag.
"""

from __future__ import annotations

import base64
import copy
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
    }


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
    return {"ok": True, "connected": True, "profile": _hermes_home().name}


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

    point = _weather_json(f"https://api.weather.gov/points/{latitude:.4f},{longitude:.4f}")
    properties = point.get("properties") if isinstance(point.get("properties"), dict) else {}
    forecast_url = str(properties.get("forecast") or "")
    stations_url = str(properties.get("observationStations") or "")
    if not forecast_url:
        raise RuntimeError("National Weather Service forecast is unavailable for this ZIP")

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


def mail_snapshot() -> dict[str, Any]:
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

    return _cached("mail", load)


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


def _calendar_sources() -> tuple[list[dict[str, Any]], str]:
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
                              "primary": primary, "selected": bool(item.get("selected", True)),
                              "access_role": str(item.get("accessRole") or "reader"),
                              "background_color": str(item.get("backgroundColor") or "#334155"),
                              "foreground_color": str(item.get("foregroundColor") or "#f8fafc")})
            found.sort(key=lambda row: (not row["primary"], row["summary"].lower()))
            return {"sources": found or fallback, "error": page["error"]}
        except Exception as exc:
            return {"sources": fallback, "error": str(exc)}
    result = _cached("calendar:sources", load)
    return result["sources"], result["error"]


def _read_calendar_events(calendar_id: str, start: str, end: str) -> dict:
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
    return _cached("calendar:events:" + "|".join((calendar_id, start, end)), load)


def calendar_snapshot(start_value: str = "", end_value: str = "", calendar_ids: list[str] | None = None,
                      *, selected_only: bool = False) -> dict[str, Any]:
    start, end = _calendar_range(start_value, end_value)
    requested = list(dict.fromkeys(_calendar_id(value) for value in (calendar_ids or ["primary"])))
    cache_key = ("calendar:selected:" if selected_only else "calendar:") + "|".join((start.isoformat(), end.isoformat(), *requested))

    def load():
        connection = _connection_payload()
        selected, sources, rows = requested, [], []
        overlay_error, errors, loaded, truncated = "", {}, [], []
        if connection["connected"]:
            sources, overlay_error = _calendar_sources()
            if selected_only:
                selected = list(dict.fromkeys(["primary"] + [str(source["id"]) for source in sources
                    if source.get("selected", True) and source.get("id")]))
            omitted = selected[12:]
            selected = selected[:12]
            by_id = {source["id"]: source for source in sources}
            deadline = time.monotonic() + 30
            futures = {ident: _CALENDAR_POOL.submit(_read_calendar_events, ident, start.isoformat(), end.isoformat())
                       for ident in selected}
            for ident, future in futures.items():
                try:
                    result = future.result(timeout=max(0, deadline - time.monotonic()))
                    source = by_id.get(ident, {})
                    for item in result["events"]:
                        rows.append({**{key: str(item.get(key) or "") for key in
                            ("id", "summary", "start", "end", "location", "description", "status", "transparency")},
                            "calendar_id": ident, "calendar_summary": source.get("summary") or ident,
                            "calendar_color": source.get("background_color") or "#34d399",
                            "editable": ident == "primary", "url": str(item.get("htmlLink") or "")})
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
    return _cached(cache_key, load)


def create_mail_draft(payload: dict[str, Any]) -> dict[str, Any]:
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


def send_mail_draft(payload: dict[str, Any]) -> dict[str, Any]:
    _require_scope(GMAIL_COMPOSE_SCOPE)
    draft_id = _safe_id(payload.get("draft_id"), "draft_id")
    if payload.get("confirmed") is not True:
        raise ValueError("explicit send confirmation is required")
    result = _google_service("gmail", "v1").users().drafts().send(
        userId="me", body={"id": draft_id}
    ).execute()
    _invalidate("mail")
    return {
        "schema": "biggy.pa.mail_send.v1",
        "ok": True,
        "status": "sent",
        "message_id": str(result.get("id") or ""),
        "thread_id": str(result.get("threadId") or ""),
    }


def discard_mail_draft(payload: dict[str, Any]) -> dict[str, Any]:
    _require_scope(GMAIL_COMPOSE_SCOPE)
    draft_id = _safe_id(payload.get("draft_id"), "draft_id")
    if payload.get("confirmed") is not True:
        raise ValueError("explicit discard confirmation is required")
    _google_service("gmail", "v1").users().drafts().delete(
        userId="me", id=draft_id
    ).execute()
    _invalidate("mail")
    return {"schema": "biggy.pa.mail_draft.v1", "ok": True, "status": "discarded", "draft_id": draft_id}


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


def create_calendar_event(payload: dict[str, Any]) -> dict[str, Any]:
    _require_scope(CALENDAR_EVENTS_SCOPE)
    event = _calendar_event_body(payload)
    result = _google_service("calendar", "v3").events().insert(
        calendarId="primary", body=event, sendUpdates="none"
    ).execute()
    _invalidate_prefix("calendar:")
    return {
        "schema": "biggy.pa.calendar_event.v1",
        "ok": True,
        "status": "created",
        "event": {
            "id": str(result.get("id") or ""),
            "summary": str(result.get("summary") or event["summary"]),
            "url": str(result.get("htmlLink") or ""),
        },
    }


def update_calendar_event(payload: dict[str, Any]) -> dict[str, Any]:
    _require_scope(CALENDAR_EVENTS_SCOPE)
    event_id = _safe_id(payload.get("event_id"), "event_id")
    event = _calendar_event_body(payload, partial=True)
    result = _google_service("calendar", "v3").events().patch(
        calendarId="primary", eventId=event_id, body=event, sendUpdates="none"
    ).execute()
    _invalidate_prefix("calendar:")
    return {
        "schema": "biggy.pa.calendar_event.v1",
        "ok": True,
        "status": "updated",
        "event": {
            "id": str(result.get("id") or event_id),
            "summary": str(result.get("summary") or event.get("summary") or ""),
            "url": str(result.get("htmlLink") or ""),
        },
    }


def delete_calendar_event(payload: dict[str, Any]) -> dict[str, Any]:
    _require_scope(CALENDAR_EVENTS_SCOPE)
    event_id = _safe_id(payload.get("event_id"), "event_id")
    if payload.get("confirmed") is not True:
        raise ValueError("explicit delete confirmation is required")
    _google_service("calendar", "v3").events().delete(
        calendarId="primary", eventId=event_id, sendUpdates="none"
    ).execute()
    _invalidate_prefix("calendar:")
    return {
        "schema": "biggy.pa.calendar_event.v1",
        "ok": True,
        "status": "deleted",
        "event_id": event_id,
    }
