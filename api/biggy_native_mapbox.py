"""The authenticated native route API, preserving its data shape over Mapbox."""
from __future__ import annotations

import math
import re
import threading
from collections import deque
from time import monotonic
from urllib.parse import parse_qs

from api.argus_travel import MapboxUnavailable, _get_json

_PROFILES = {"car": "driving", "foot": "walking", "bike": "cycling"}
_COORDINATE = re.compile(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,3})?\Z")
_SOURCE = "Mapbox Directions v5"
_MAX_STEPS = 200
_MAX_POINTS = 100_000
_guard = threading.Lock()
_recent = deque()
_in_flight = 0


def _number(value, low, high):
    return type(value) in (int, float) and math.isfinite(value) and low <= value <= high


def _point(p):
    return isinstance(p, list) and len(p) == 2 and _number(p[0], -180, 180) and _number(p[1], -90, 90)


def _inputs(query):
    values = parse_qs(query, keep_blank_values=True, max_num_fields=3)
    if set(values) - {"profile", "coords", "steps"} or any(len(v) != 1 for v in values.values()):
        raise ValueError("invalid route parameters")
    profile = values.get("profile", ["foot"])[0]
    steps = values.get("steps", ["0"])[0]
    pairs = values.get("coords", [""])[0].split(";")
    if profile not in _PROFILES or steps not in {"0", "1"} or not 2 <= len(pairs) <= 12:
        raise ValueError("valid profile and 2–12 coordinates required")
    coords = []
    for pair in pairs:
        fields = pair.split(",")
        if len(fields) != 2 or not all(len(f) <= 24 and _COORDINATE.fullmatch(f) for f in fields):
            raise ValueError("invalid coordinate")
        point = [float(value) for value in fields]
        if not _point(point):
            raise ValueError("invalid coordinate")
        coords.append(f"{point[0]},{point[1]}")
    return profile, ";".join(coords), steps == "1"


def _project(payload, profile, steps):
    if not isinstance(payload, dict):
        return {"ok": False, "error": "Mapbox did not return a verified route", "source": _SOURCE}
    routes = payload.get("routes")
    route = routes[0] if isinstance(routes, list) and routes and isinstance(routes[0], dict) else {}
    geometry = route.get("geometry")
    points = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if (payload.get("code") != "Ok" or not isinstance(points, list) or geometry.get("type") != "LineString"
            or not 2 <= len(points) <= _MAX_POINTS or not all(_point(p) for p in points)
            or not any(p != points[0] for p in points[1:])
            or not all(_number(route.get(k), 0, 1e9) and route[k] > 0 for k in ("distance", "duration"))):
        return {"ok": False, "error": "Mapbox did not return a verified route", "source": _SOURCE}
    result = {"ok": True, "geometry": points, "profile": profile, "distanceM": route["distance"],
              "durationS": route["duration"], "source": _SOURCE}
    if steps:
        maneuvers, invalid = _steps(route)
        result.update(steps=maneuvers, stepsTruncated=invalid)
    return result


def _steps(route):
    legs = route.get("legs")
    maneuvers = []
    invalid = False
    for leg in legs if isinstance(legs, list) else []:
        items = leg.get("steps") if isinstance(leg, dict) else None
        if not isinstance(items, list):
            invalid = True
            continue
        for item in items:
            if len(maneuvers) >= _MAX_STEPS:
                return maneuvers, True
            turn = item.get("maneuver") if isinstance(item, dict) else None
            point = turn.get("location") if isinstance(turn, dict) else None
            label = turn.get("instruction") if isinstance(turn, dict) else None
            if (not _point(point) or not isinstance(label, str) or not 1 <= len(label) <= 400
                    or not all(_number(item.get(k), 0, 1e9) for k in ("distance", "duration"))):
                invalid = True
                continue
            maneuvers.append({"lat": point[1], "lon": point[0], "instruction": label,
                              "distanceM": item["distance"], "durationS": item["duration"]})
    return maneuvers, invalid


def route(query, *, request=_get_json):
    global _in_flight
    try:
        profile, coords, steps = _inputs(query)
    except ValueError:
        return 400, {"ok": False, "error": "Invalid Mapbox route request", "source": _SOURCE}
    with _guard:
        now = monotonic()
        while _recent and _recent[0] <= now - 60:
            _recent.popleft()
        if _in_flight >= 4 or len(_recent) >= 60 or _recent and _recent[-1] > now - 1:
            return 429, {"ok": False, "error": "Mapbox routing is rate limited", "source": _SOURCE}
        _recent.append(now)
        _in_flight += 1
    try:
        url = f"https://api.mapbox.com/directions/v5/mapbox/{_PROFILES[profile]}/{coords}"
        result = request(url, {"overview": "full", "geometries": "geojson",
                               "alternatives": "false", "steps": str(steps).lower()}, timeout=11)
        return 200, _project(result, profile, steps)
    except MapboxUnavailable:
        return 503, {"ok": False, "error": "Mapbox routing is unavailable", "source": _SOURCE}
    finally:
        with _guard:
            _in_flight -= 1


def handle(handler, parsed):
    if handler.command != "GET":
        return 405, {"ok": False, "error": "Mapbox routes require GET", "source": _SOURCE}
    return route(parsed.query)
