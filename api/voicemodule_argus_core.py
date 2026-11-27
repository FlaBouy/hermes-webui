"""VoiceModule's Core path for ARGUS's PA work (Rick 2026-11-27).

Rick's VoiceModule design (2026-11-14): the voice coordinator is the gate decider; real work goes to PA Core through
one clean entry. His trip/briefing routine (route, lodging, meals, entertainment, fuel, Google Maps links, calendar
check, ARGUS's spoken answer) is PA Core work. Since the Nov 15 cutover no voice turn reached it.

This entry runs the routine's own, unchanged call into PA Core (api.argus_route.try_argus_pa_core) for VoiceModule and
returns PA Core's result: ARGUS's spoken answer and the view models the GUI's existing travel display renders.
Loopback only, and only with the same Biggy token PA Core itself requires. It changes nothing in the routine.
"""
from __future__ import annotations

import hmac
import re

_KEEP = ("ok", "error", "correlation_id", "spoken_text", "reply", "citations", "map_view_model",
         "trip_plan_view_model", "recommendation_view_model", "lodging_view_model", "calendar_evidence",
         "weather_briefing", "radar_view_model", "route_contract", "receipt", "read_status")


def handle(handler, parsed, body, respond):
    if handler.client_address[0] != "127.0.0.1":
        return respond(handler, {"error": "not found"}, status=404)
    from api.argus_route import _pa_core_token, try_argus_pa_core
    token = _pa_core_token()
    given = str(handler.headers.get("Authorization") or "")
    if not token or not hmac.compare_digest(given.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
        return respond(handler, {"error": "unauthorized"}, status=401)
    if not isinstance(body, dict):
        return respond(handler, {"error": "bad request"}, status=400)
    objective = str((body or {}).get("objective") or "").strip()
    corr = str((body or {}).get("correlation_id") or "").strip()
    if not 1 <= len(objective) <= 2000:
        return respond(handler, {"error": "objective required"}, status=400)
    if corr and not re.fullmatch(r"[-A-Za-z0-9_]{1,128}", corr):
        return respond(handler, {"error": "bad correlation id"}, status=400)
    result = try_argus_pa_core(objective, correlation_id=corr or None)
    out = {k: result.get(k) for k in _KEEP if k in result}
    return respond(handler, out, status=200)
