"""Gulf storm briefing (NHC authoritative) and NOAA nowCOAST viewer contract for ARGUS glass."""

from __future__ import annotations

import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

_GULF_SCOPE_LABEL = "Gulf of Mexico / Northern Gulf Coast"
_NWS_USER_AGENT = "Biggy-ARGUS/1.0 (gulf storm briefing)"
_NHC_CURRENT_STORMS_URL = "https://www.nhc.noaa.gov/CurrentStorms.json"
_NWS_ALERTS_ACTIVE_URL = "https://api.weather.gov/alerts/active?status=actual"
_GULF_STATES = frozenset({"FL", "AL", "MS", "LA", "TX"})
_NOWCOAST_GULF_PRESET = (
    "https://nowcoast.noaa.gov/?basemap=streets&mrms=on&tropical_cyclones=on%2Cly1%3Dtropical_cyclones%2Clp1%3D"
    "tropical_cyclone_observed_track%7Ctropical_cyclone_observed_locations%7Ctropical_cyclone_current_wind_extent%7C"
    "tropical_cyclone_cone_of_uncertainty_forecast%7Ctropical_cyclone_track_forecast%7Ctropical_cyclone_intensity_forecast%7C"
    "tropical_cyclone_watches_warnings%2Cly2%3Dtropical_ss%2Clp2%3Dinundation&wwa=on&satellite=on%2Cly1%3Dsatellite%2Cso1%3D"
    "goes_longwave_imagery&zone_forecasts=on%2Cly1%3Dcoastal_marine_zone_forecasts%2Cly2%3Doffshore_zone_forecasts&"
    "x=-9768417.593325749&y=3076843.668173871&z=5.67738&order=tropical_cyclones%2Cmrms%2Csatellite%2Czone_forecasts%2Cwwa%2Cs100%2Cnbs%2Cwater_levels"
)
_NOWCOAST_VIEWER_URL = _NOWCOAST_GULF_PRESET
_NOWCOAST_XFO_VERIFIED = "2026-10-08"
_NWS_RADAR_STANDARD = "https://radar.weather.gov/standard"
_FETCH_TIMEOUT = 10.0
_ANCILLARY_TIMEOUT_S = 3.0
_NHC_ADVISORY_MAX_AGE_S = 7 * 3600  # 6h advisory cadence + 1h margin


def _utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _http_json(url: str) -> dict[str, Any]:
    request = Request(url, headers={"User-Agent": _NWS_USER_AGENT, "Accept": "application/json"})
    with urlopen(request, timeout=_FETCH_TIMEOUT) as response:
        payload = json.loads(response.read().decode("utf-8"))
    return payload if isinstance(payload, dict) else {}


def _http_text(url: str) -> str:
    text_url = url if "?" in url else f"{url}?text"
    request = Request(text_url, headers={"User-Agent": _NWS_USER_AGENT, "Accept": "text/plain,text/html"})
    with urlopen(request, timeout=_FETCH_TIMEOUT) as response:
        return response.read().decode("utf-8", errors="replace")


def _parse_iso_utc(value: str) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _advisory_age_seconds(issuance: str) -> float | None:
    parsed = _parse_iso_utc(issuance)
    if not parsed:
        return None
    return (datetime.now(timezone.utc) - parsed).total_seconds()


def _freshness_label(issuance: str) -> str:
    age = _advisory_age_seconds(issuance)
    if age is None:
        return "unknown"
    if age > _NHC_ADVISORY_MAX_AGE_S:
        return "stale"
    return "fresh"


def _extract_pre_bulletin(html_or_text: str) -> str:
    raw = str(html_or_text or "")
    match = re.search(r"<pre[^>]*>(.*?)</pre>", raw, re.IGNORECASE | re.DOTALL)
    if match:
        text = match.group(1)
        text = re.sub(r"<[^>]+>", "", text)
        return re.sub(r"\r\n?", "\n", text).strip()
    if "<html" in raw.lower():
        return ""
    return raw.strip()


def _sentence_end_abbrev_aware(text: str, start: int, *, break_on_newline: bool = False) -> int:
    """Return index after sentence-ending period (does not break on U.S., St., etc.)."""
    i = max(0, start)
    length = len(text)
    while i < length:
        ch = text[i]
        if break_on_newline and ch == "\n" and i > start + 40:
            return i
        if ch == ".":
            window = text[max(0, i - 3): i + 1]
            if window.upper().endswith("U.S.") or window.endswith("St."):
                i += 1
                continue
            if i + 1 >= length or text[i + 1] in " \n\r":
                return i + 1
        i += 1
    return length


def _extract_landfall_timing(raw: str) -> str:
    """Full landfall sentence, preserving U.S. and timing clauses."""
    blob = str(raw or "")
    if not blob.strip():
        return ""
    lower = blob.lower()
    key = "landfall"
    pos = lower.find(key)
    if pos < 0:
        return ""
    line_start = blob.rfind("\n", 0, pos)
    dot_start = blob.rfind(". ", 0, pos)
    start = 0
    if dot_start >= 0:
        start = dot_start + 2
    elif line_start >= 0:
        start = line_start + 1
    end = _sentence_end_abbrev_aware(blob, pos, break_on_newline=False)
    sentence = re.sub(r"\s+", " ", blob[start:end]).strip()
    timing = re.search(
        r"\blate\s+\w+\s+or\s+early\s+\w+\.",
        sentence,
        re.IGNORECASE,
    )
    if timing:
        head = sentence[: timing.end()]
        if "landfall" in head.lower():
            sentence = head.strip()
    if sentence and not sentence.endswith("."):
        sentence += "."
    return sentence


def format_nhc_issuance_for_speech(iso_ts: str, tz_name: str = "America/Chicago") -> str:
    """Readable local advisory time for TTS; structured fields keep ISO."""
    from zoneinfo import ZoneInfo

    parsed = _parse_iso_utc(iso_ts)
    if not parsed:
        return str(iso_ts or "").strip()
    local = parsed.astimezone(ZoneInfo(tz_name))
    label = local.strftime("%A, %B %-d, %Y at %-I:%M %p").replace("  ", " ")
    if tz_name == "America/Chicago":
        label += " Central"
    else:
        label += f" {local.tzname()}"
    return label


def prioritize_gulf_storm_alerts(alerts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Prefer hurricane/surge warnings and northern-Gulf counties (e.g. Bay) for speech."""
    if not alerts:
        return []

    def _rank(row: dict[str, Any]) -> tuple[int, int, str]:
        event = str(row.get("event") or "").lower()
        headline = str(row.get("headline") or "").lower()
        area = str(row.get("area") or "").lower()
        blob = f"{event} {headline}"
        score = 80
        if "hurricane warning" in blob:
            score = 0
        elif "storm surge warning" in blob:
            score = 5
        elif "hurricane watch" in blob:
            score = 15
        elif "storm surge watch" in blob:
            score = 20
        elif "tropical storm warning" in blob:
            score = 30
        elif "tropical storm watch" in blob:
            score = 35
        elif "rip current" in blob:
            score = 200
        severity = str(row.get("severity") or "").lower()
        sev_rank = {"extreme": 0, "severe": 1, "moderate": 2, "minor": 3}.get(severity, 4)
        bay_boost = 0
        if "bay county" in area or "bay/gulf" in area or "gulf county" in area:
            bay_boost = -8
        elif "panhandle" in area or "florida" in area:
            bay_boost = -2
        return (score + bay_boost, sev_rank, headline)

    return sorted(alerts, key=_rank)


def _gulf_state_from_alert(props: dict[str, Any]) -> bool:
    geocode = props.get("geocode") if isinstance(props.get("geocode"), dict) else {}
    for ugc in geocode.get("UGC") or []:
        code = str(ugc or "").strip().upper()
        if len(code) >= 2 and code[:2] in _GULF_STATES:
            return True
    for same in geocode.get("SAME") or []:
        code = str(same or "").strip()
        if len(code) >= 2 and code[:2] in {"12", "01", "28", "22", "48"}:
            return True
    area = str(props.get("areaDesc") or "")
    if re.search(r"(?i)\b(?:florida|alabama|mississippi|louisiana|texas|gulf)\b", area):
        return True
    return False


def fetch_nhc_current_storms() -> tuple[list[dict[str, Any]], bool]:
    try:
        payload = _http_json(_NHC_CURRENT_STORMS_URL)
    except Exception:
        logger.debug("NHC CurrentStorms fetch failed", exc_info=True)
        return [], True
    storms = payload.get("activeStorms")
    if not isinstance(storms, list):
        return [], True
    return [row for row in storms if isinstance(row, dict)], False


def select_gulf_storm(storms: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the active NHC storm most relevant to the Gulf of Mexico."""
    candidates: list[tuple[float, dict[str, Any]]] = []
    for storm in storms:
        lat = storm.get("latitudeNumeric")
        lon = storm.get("longitudeNumeric")
        try:
            lat_f = float(lat)
            lon_f = float(lon)
        except (TypeError, ValueError):
            continue
        # Gulf / Caribbean approach box (authoritative position from NHC JSON).
        if not (18.0 <= lat_f <= 32.0 and -100.0 <= lon_f <= -78.0):
            continue
        # Prefer storms farther north / closer to U.S. Gulf coast.
        score = lat_f - abs(lon_f + 90.0) * 0.05
        candidates.append((score, storm))
    if not candidates:
        return None
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1]


def parse_nhc_public_advisory(text: str) -> dict[str, Any]:
    """Extract speakable fields from NHC public advisory plain text."""
    raw = _extract_pre_bulletin(str(text or "")) or str(text or "")
    fields: dict[str, Any] = {}
    wind = re.search(
        r"MAXIMUM\s+SUSTAINED\s+WINDS\.\.\.(\d+)\s+MPH",
        raw,
        re.IGNORECASE,
    )
    if wind:
        fields["max_wind_mph"] = int(wind.group(1))
    move = re.search(
        r"PRESENT\s+MOVEMENT\.\.\.([A-Z]+)\s+OR\s+\d+\s+DEGREES\s+AT\s+(\d+)\s+MPH",
        raw,
        re.IGNORECASE,
    )
    if move:
        fields["movement"] = f"{move.group(1).upper()} at {move.group(2)} mph"
    landfall_sentence = _extract_landfall_timing(raw)
    if landfall_sentence:
        fields["landfall_timing"] = landfall_sentence
    surge_bands: list[dict[str, str]] = []
    for line in raw.splitlines():
        band = re.search(r"^(.+?)\.\.\.(\d+)\s*-\s*(\d+)\s*ft", line.strip(), re.IGNORECASE)
        if band:
            surge_bands.append({
                "area": band.group(1).strip(),
                "feet": f"{band.group(2)}-{band.group(3)}",
            })
    if surge_bands:
        fields["storm_surge_bands"] = surge_bands[:6]
        primary = surge_bands[0]
        fields["storm_surge_ft"] = f"{primary['feet']} feet ({primary['area']})"
    warnings: list[str] = []
    lines = [ln.strip() for ln in raw.splitlines()]
    idx = 0
    while idx < len(lines):
        line = lines[idx]
        if re.search(r"(?i)(?:hurricane|storm surge|tropical storm) (?:warning|watch) is in effect for", line):
            block = [line]
            idx += 1
            while idx < len(lines):
                nxt = lines[idx]
                if not nxt:
                    break
                if re.search(
                    r"(?i)(?:hurricane|storm surge|tropical storm) (?:warning|watch) is in effect for",
                    nxt,
                ):
                    break
                if re.search(r"(?i)^summary of watches and warnings", nxt):
                    break
                block.append(nxt)
                idx += 1
            warnings.append(" ".join(block)[:320])
            continue
        idx += 1
    if warnings:
        fields["warnings"] = warnings[:4]
    if re.search(r"bay/gulf county", raw, re.IGNORECASE):
        fields["mentions_bay_county"] = True
    return fields


def fetch_nhc_public_advisory(storm: dict[str, Any]) -> tuple[dict[str, Any], str, bool]:
    advisory = storm.get("publicAdvisory") if isinstance(storm.get("publicAdvisory"), dict) else {}
    url = str(advisory.get("url") or "").strip()
    issuance = str(advisory.get("issuance") or storm.get("lastUpdate") or "").strip()
    if not url:
        return {}, issuance, True
    try:
        text = _http_text(url)
    except Exception:
        logger.debug("NHC public advisory fetch failed", exc_info=True)
        return {}, issuance, True
    parsed = parse_nhc_public_advisory(text)
    parsed["url"] = url
    parsed["issuance"] = issuance
    parsed["adv_num"] = str(advisory.get("advNum") or "").strip()
    return parsed, issuance, False


def _alerts_from_geojson(payload: dict[str, Any], *, source_url: str) -> list[dict[str, Any]]:
    features = payload.get("features") if isinstance(payload, dict) else []
    if not isinstance(features, list):
        return []
    alerts: list[dict[str, Any]] = []
    for feature in features:
        if not isinstance(feature, dict):
            continue
        props = feature.get("properties") if isinstance(feature.get("properties"), dict) else {}
        event = str(props.get("event") or "").strip()
        headline = str(props.get("headline") or "").strip()
        area = str(props.get("areaDesc") or "").strip()
        if not _is_storm_related_alert(event, headline, str(props.get("description") or "")):
            continue
        if not _gulf_state_from_alert(props):
            continue
        alerts.append({
            "event": event,
            "headline": headline,
            "severity": str(props.get("severity") or "").strip(),
            "expires": str(props.get("expires") or "").strip(),
            "sent": str(props.get("sent") or "").strip(),
            "area": area[:200],
            "source": source_url,
        })
    return alerts


def _fetch_nws_gulf_alerts_once() -> tuple[list[dict[str, Any]], bool]:
    """Storm-related Gulf alerts; distinguish empty success from transport failure."""
    merged: list[dict[str, Any]] = []
    any_ok = False
    urls = [_NWS_ALERTS_ACTIVE_URL] + [
        f"https://api.weather.gov/alerts/active?area={state}" for state in sorted(_GULF_STATES)
    ]
    with ThreadPoolExecutor(max_workers=min(6, len(urls))) as pool:
        futures = {pool.submit(_http_json, url): url for url in urls}
        try:
            completed = as_completed(futures, timeout=_ANCILLARY_TIMEOUT_S)
            for future in completed:
                url = futures[future]
                try:
                    payload = future.result()
                except Exception:
                    logger.debug("NWS alerts fetch failed for %s", url, exc_info=True)
                    continue
                any_ok = True
                merged.extend(_alerts_from_geojson(payload, source_url=url))
        except TimeoutError:
            logger.debug("NWS Gulf alerts batch timed out", exc_info=True)
    if not any_ok:
        return [], True
    deduped: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in merged:
        key = f"{row.get('event')}|{row.get('headline')}|{row.get('area')}"
        if key in seen:
            continue
        seen.add(key)
        deduped.append(row)
    return deduped[:12], False


def _optional_local_hazards_snapshot() -> dict[str, Any] | None:
    """Optional HAL local hazards — never relabeled as the Gulf storm report."""
    try:
        from api.biggy_pa_sources import weather_snapshot

        snap = weather_snapshot("32444")
    except Exception:
        return None
    if not snap.get("ok"):
        return None
    return {
        "schema": "biggy.pa.local_hazards.v1",
        "zip": "32444",
        "label": str(snap.get("location") or "32444"),
        "feed_updated": str(snap.get("feed_updated") or snap.get("updated") or ""),
        "tropical": snap.get("tropical") if isinstance(snap.get("tropical"), dict) else None,
        "storm_periods": [
            row for row in (snap.get("forecast") or [])
            if isinstance(row, dict)
            and _storm_signal(str(row.get("summary") or ""))
        ][:3],
        "note": "Local station outlook only; not the NHC Gulf storm advisory.",
    }


def _is_storm_related_alert(event: str, headline: str, description: str) -> bool:
    blob = f"{event} {headline} {description}".lower()
    return any(
        token in blob
        for token in ("hurricane", "tropical", "storm", "surge", "gulf", "cyclone")
    )


def _storm_signal(summary: str) -> bool:
    return bool(
        re.search(
            r"(?i)\b(?:tropical|hurricane|storm\s+conditions|gale|surge|warning|watch)\b",
            summary,
        )
    )


def build_radar_view_model(
    *,
    auto_open_in_gui_dialog: bool = False,
    map_provider: str = "nowcoast",
) -> dict[str, Any]:
    """In-GUI Gulf map (Leaflet + NOAA WMS proxy); official site is optional link only."""
    return {
        "schema": "argus.nowcoast_view_model.v1",
        "map_provider": str(map_provider or "nowcoast").strip().lower() or "nowcoast",
        "available": True,
        "region": "gulf_of_mexico",
        "extent_label": _GULF_SCOPE_LABEL,
        "presentation": "native_in_gui_dialog_below_rail",
        "map_engine": "leaflet",
        "catalog_url": "/api/biggy/pa/nowcoast/catalog",
        "wms_proxy_url": "/api/biggy/pa/nowcoast/wms",
        "map_script_url": "/static/argus-nowcoast-map.js",
        "gulf_extent": {"south": 19.0, "west": -100.0, "north": 32.0, "east": -78.0},
        "viewer_url": _NOWCOAST_VIEWER_URL,
        "embed_in_dom_iframe": False,
        "embed_blocked": {
            "header": "X-Frame-Options: SAMEORIGIN",
            "verified_at": _NOWCOAST_XFO_VERIFIED,
            "verified_url": _NOWCOAST_VIEWER_URL,
            "policy_note": (
                "NOAA nowCOAST full app cannot be iframe-embedded (SAMEORIGIN). "
                "ARGUS renders NOAA WMS layers in a dialog below the top rail."
            ),
        },
        "auto_present_gui_modal": False,
        "auto_launch_controlled_window": False,
        "auto_open_in_gui_dialog": bool(auto_open_in_gui_dialog),
        "control_surface": [
            "map pan and zoom",
            "layer picker (radar, satellite)",
            "tropical cyclone tracks",
            "alerts",
            "legend",
            "timeline animation",
            "refresh",
        ],
        "official_links": [
            {"label": "NOAA nowCOAST (full viewer)", "url": _NOWCOAST_VIEWER_URL},
            {"label": "NWS standard radar (low bandwidth)", "url": _NWS_RADAR_STANDARD},
        ],
        "provenance": {
            "provider": "NOAA nowCOAST",
            "product": "interactive_map_viewer",
            "viewer_url": _NOWCOAST_VIEWER_URL,
        },
    }


def build_myradar_radar_view_model(*, auto_open_in_gui_dialog: bool = True) -> dict[str, Any]:
    """MyRadar MapBuilder embed below the top rail; NOAA NowCast remains the honest fallback."""
    vm = build_radar_view_model(
        auto_open_in_gui_dialog=bool(auto_open_in_gui_dialog),
        map_provider="myradar",
    )
    vm["schema"] = "argus.myradar_view_model.v1"
    vm["presentation"] = "myradar_in_gui_dialog_below_rail"
    vm["embed_status_url"] = "/api/biggy/pa/myradar-embed"
    vm["fallback_in_gui"] = "nowcoast"
    vm["provenance"] = {
        "provider": "MyRadar MapBuilder",
        "product": "MRMS precipitation (2min/15min)",
        "embed_docs_url": "https://embed-docs.myradar.dev/",
    }
    return vm


def build_explicit_myradar_delivery(_objective: str) -> dict[str, Any]:
    """Deterministic MyRadar open — no NHC advisory fetch required."""
    return {
        "weather_briefing": None,
        "radar_view_model": build_myradar_radar_view_model(auto_open_in_gui_dialog=True),
        "spoken": "Opening MyRadar Gulf precipitation radar in ARGUS.",
        "ok": True,
    }


def build_gulf_storm_weather_briefing(
    *,
    storm: dict[str, Any] | None,
    advisory: dict[str, Any],
    advisory_issuance: str,
    nhc_failed: bool,
    advisory_failed: bool,
    nws_alerts: list[dict[str, Any]],
    alerts_failed: bool,
    local_hazards: dict[str, Any] | None,
) -> dict[str, Any]:
    issuance_ts = str(advisory.get("issuance") or advisory_issuance or "").strip()
    if nhc_failed:
        outcome = "unreachable"
    elif not storm:
        outcome = "no_active_storm"
    elif advisory_failed:
        outcome = "partial"
    elif _freshness_label(issuance_ts) == "stale":
        outcome = "stale"
    else:
        outcome = "ok"

    name = str((storm or {}).get("name") or "").strip()
    storm_id = str((storm or {}).get("id") or "").strip().upper()
    classification = str((storm or {}).get("classification") or "").strip()
    intensity = str((storm or {}).get("intensity") or "").strip()
    lat = str((storm or {}).get("latitude") or "").strip()
    lon = str((storm or {}).get("longitude") or "").strip()
    last_update = str((storm or {}).get("lastUpdate") or advisory_issuance or "").strip()

    nhc_block = {
        "storm_id": storm_id,
        "name": name,
        "classification": classification,
        "intensity_kt": intensity,
        "position": f"{lat}, {lon}" if lat and lon else "",
        "last_update": last_update,
        "public_advisory_url": str(advisory.get("url") or ""),
        "advisory_issuance": str(advisory.get("issuance") or advisory_issuance or ""),
        "advisory_number": str(advisory.get("adv_num") or ""),
        "max_wind_mph": advisory.get("max_wind_mph"),
        "movement": advisory.get("movement"),
        "landfall_timing": advisory.get("landfall_timing"),
        "storm_surge_ft": advisory.get("storm_surge_ft"),
        "warnings": advisory.get("warnings") if isinstance(advisory.get("warnings"), list) else [],
    }

    periods: list[dict[str, Any]] = []
    if advisory.get("landfall_timing"):
        periods.append({
            "day": "NHC advisory",
            "date": (advisory.get("issuance") or "")[:10],
            "summary": str(advisory.get("landfall_timing")),
        })
    if advisory.get("storm_surge_ft"):
        periods.append({
            "day": "Storm surge",
            "date": "",
            "summary": f"Peak surge {advisory.get('storm_surge_ft')} possible where warned.",
        })

    briefing = {
        "schema": "jarvis.weather_briefing.v1",
        "briefing_kind": "gulf_storm_report",
        "outcome": outcome,
        "side_effect": "none",
        "durable_memory_write": False,
        "location_echo": "gulf",
        "location_label": _GULF_SCOPE_LABEL if storm else "Gulf of Mexico",
        "scope": "gulf_of_mexico",
        "source": {
            "provider": "National Hurricane Center",
            "host": "nhc.noaa.gov",
            "products": ["CurrentStorms.json", "public_advisory"],
        },
        "currents": {
            "location": _GULF_SCOPE_LABEL,
            "summary": (
                f"{name} ({classification}) — {intensity} kt"
                if name and classification
                else "No active Gulf storm in NHC feed"
            ),
            "observed_at": last_update or None,
        },
        "forecast": {"periods": periods},
        "nhc": nhc_block,
        "tropical": {
            "status": "nhc_active",
            "areas": [{
                "loc": name or storm_id,
                "basin": "Gulf",
                "cat": classification,
                "kt": intensity,
                "move": advisory.get("movement") or "",
            }] if storm else [],
        },
        "alerts": nws_alerts if nws_alerts else ([] if not alerts_failed else None),
        "alerts_missing": alerts_failed and not nws_alerts,
        "local_hazards": local_hazards,
        "provenance": {
            "nhc_current_storms_url": _NHC_CURRENT_STORMS_URL,
            "nhc_last_update": last_update,
            "nhc_advisory_issuance": str(advisory.get("issuance") or ""),
            "nhc_public_advisory_url": str(advisory.get("url") or ""),
            "nhc_fetch_failed": nhc_failed,
            "advisory_freshness": _freshness_label(issuance_ts),
            "nhc_advisory_fetch_failed": advisory_failed,
            "nws_alerts_failed": alerts_failed,
            "advisory_timestamp_note": (
                "NHC advisory issuance is the official public advisory time; "
                "HAL local feed timestamps are not substituted here."
            ),
        },
    }
    from api.argus_route import build_weather_briefing_spoken

    briefing["spoken"] = build_weather_briefing_spoken(briefing)
    return briefing


def build_gulf_storm_delivery(
    objective: str | None = None,
    *,
    delivery_presentation: str | None = None,
) -> dict[str, Any]:
    """NHC-first Gulf storm package; nowCOAST is independent of weather API completion."""
    from api.biggy_voice_route import is_explicit_myradar_request

    obj = str(objective or "")
    if is_explicit_myradar_request(obj):
        return build_explicit_myradar_delivery(obj)

    storms, nhc_unreachable = fetch_nhc_current_storms()
    storm = select_gulf_storm(storms) if not nhc_unreachable else None

    advisory: dict[str, Any] = {}
    advisory_issuance = ""
    advisory_failed = not bool(storm)
    nws_alerts: list[dict[str, Any]] = []
    alerts_failed = not bool(storm)
    local_hazards: dict[str, Any] | None = None

    if storm:
        advisory, advisory_issuance, advisory_failed = fetch_nhc_public_advisory(storm)
        with ThreadPoolExecutor(max_workers=2) as pool:
            f_alerts = pool.submit(_fetch_nws_gulf_alerts_once)
            f_local = pool.submit(_optional_local_hazards_snapshot)
            try:
                nws_alerts, alerts_failed = f_alerts.result(timeout=_ANCILLARY_TIMEOUT_S)
                nws_alerts = prioritize_gulf_storm_alerts(nws_alerts)
            except Exception:
                logger.debug("NWS Gulf alerts ancillary fetch failed", exc_info=True)
                nws_alerts, alerts_failed = [], True
            try:
                local_hazards = f_local.result(timeout=_ANCILLARY_TIMEOUT_S)
            except Exception:
                local_hazards = None

    briefing = build_gulf_storm_weather_briefing(
        storm=storm,
        advisory=advisory,
        advisory_issuance=advisory_issuance,
        nhc_failed=nhc_unreachable,
        advisory_failed=advisory_failed,
        nws_alerts=nws_alerts,
        alerts_failed=alerts_failed,
        local_hazards=local_hazards,
    )
    from api.governed_presentation import storm_map_auto_open

    auto_open = storm_map_auto_open(delivery_presentation, obj)
    radar = build_radar_view_model(auto_open_in_gui_dialog=auto_open, map_provider="nowcoast")
    spoken = str(briefing.get("spoken") or "").strip()
    outcome = str(briefing.get("outcome") or "")
    if not spoken:
        if outcome == "no_active_storm":
            spoken = "NHC shows no active Gulf storm in the current feed."
        elif outcome == "unreachable":
            spoken = "I could not reach NHC to verify the Gulf storm advisory right now."
        else:
            spoken = "I could not verify an active Gulf storm advisory from NHC right now."
    delivery_ok = outcome in {"ok", "stale", "partial", "no_active_storm"} and outcome != "unreachable"
    advisory_ok = delivery_ok and (bool(storm) or outcome == "no_active_storm")
    map_layer_ok = bool(auto_open and radar.get("available", True))
    response_ok = advisory_ok or (map_layer_ok and outcome in {"unreachable", "partial"})
    return {
        "weather_briefing": briefing,
        "radar_view_model": radar,
        "spoken": spoken,
        "ok": response_ok,
        "advisory_verified": advisory_ok,
        "map_layer_ok": map_layer_ok,
    }


def build_gulf_storm_pa_response(
    objective: str,
    *,
    correlation_id: str,
    session_id: str | None = None,
    request_started: float | None = None,
    delivery_presentation: str | None = None,
    owner_request_verbatim: str = "",
    native_plan_provenance: Any = None,
) -> dict[str, Any]:
    """Deterministic Gulf storm / nowCOAST path — no PA token or n8n."""
    import time

    from api.argus_route import terminal_event

    delivery = build_gulf_storm_delivery(
        objective,
        delivery_presentation=delivery_presentation,
    )
    briefing = delivery["weather_briefing"]
    spoken = str(delivery["spoken"] or "").strip()
    ok = bool(delivery.get("ok"))
    corr = str(correlation_id or "").strip()
    reply = f"**A.R.G.U.S.:** {spoken}" if spoken else "**A.R.G.U.S.:** Gulf storm briefing unavailable."
    terminal_event(
        corr,
        component="biggy",
        ok=ok,
        duration_ms=int(((time.monotonic() - request_started) * 1000) if request_started else 0),
        transport="gulf_storm_direct_nhc",
    )
    from api.argus_route import argus_voice_id

    return {
        "handled": True,
        "ok": ok,
        "reply": reply,
        "spoken_text": spoken,
        "spoken_reply": spoken,
        "weather_briefing": briefing,
        "radar_view_model": delivery["radar_view_model"],
        "citations": [],
        "correlation_id": corr,
        "transport": "gulf_storm_direct_nhc",
        "session_id": session_id,
        "objective": str(objective or "").strip(),
        "delivery_presentation": str(delivery_presentation or "").strip() or None,
        "owner_request_verbatim": str(owner_request_verbatim or "").strip()[:4000] or None,
        "native_plan_provenance": native_plan_provenance,
        "voice_personality": "argus",
        "dialog_speaker": "argus",
        "response_actor": "argus",
        "assistant_identity": "argus",
        "argus_response": True,
        "jarvis_response": True,
        "tts_engine": "elevenlabs",
        "tts_voice_id": argus_voice_id(),
        "tts_voice_profile": "argus_alistar",
    }


def apply_gulf_storm_to_pa_response(
    *,
    objective: str,
    spoken: str,
    weather_briefing: dict[str, Any] | None,
) -> tuple[str, dict[str, Any] | None, dict[str, Any] | None]:
    from api.biggy_voice_route import is_governed_weather_or_storm_request

    if not is_governed_weather_or_storm_request(objective):
        return spoken, weather_briefing, None
    delivery = build_gulf_storm_delivery(objective)
    briefing = delivery["weather_briefing"]
    radar = delivery["radar_view_model"]
    new_spoken = delivery["spoken"]
    if new_spoken:
        spoken = new_spoken
    return spoken, briefing, radar


# Legacy WMS proxy kept for optional diagnostics; not used as nowCOAST substitute.
def fetch_gulf_radar_png() -> tuple[bytes, str, dict[str, Any]]:
    from urllib.parse import urlencode

    params = {
        "service": "WMS",
        "version": "1.3.0",
        "request": "GetMap",
        "layers": "conus_base_reflectivity",
        "format": "image/png",
        "width": "900",
        "height": "700",
        "crs": "EPSG:4326",
        "bbox": "24,-100,35,-80",
    }
    url = f"https://opengeo.ncep.noaa.gov/geoserver/conus/ows?{urlencode(params)}"
    request = Request(url, headers={"User-Agent": _NWS_USER_AGENT, "Accept": "image/png,*/*"})
    with urlopen(request, timeout=12) as response:
        data = response.read()
        content_type = str(response.headers.get("Content-Type") or "image/png")
    return data, content_type.split(";")[0].strip() or "image/png", {
        "fetched_at": _utc_now(),
        "source_url": url,
    }
