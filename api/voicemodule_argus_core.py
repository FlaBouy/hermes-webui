"""VoiceModule's Core path for ARGUS's PA work (Rick 2026-11-27).

Rick's VoiceModule design (2026-11-14): the voice coordinator is the gate decider; real work goes on the Core path.
His trip/briefing routine (Biggy's ack, the request and ARGUS's reply in the screen's session, the route with lodging,
meals, entertainment and fuel, Google Maps links, the calendar check, ARGUS's final in his own voice) is Core work.

This entry runs that routine WHOLE and unchanged (api.routes._handle_argus_sync_hard_bind, the pedal's own sequence)
against the session of the screen the voice turn belongs to. It adds nothing to the routine and takes nothing out.
Loopback only, and only with the same Biggy token PA Core itself requires.
"""
from __future__ import annotations

import hmac
import re


def handle(handler, parsed, body, respond):
    if handler.client_address[0] != "127.0.0.1":
        return respond(handler, {"error": "not found"}, status=404)
    from api.argus_route import _pa_core_token
    token = _pa_core_token()
    given = str(handler.headers.get("Authorization") or "")
    if not token or not hmac.compare_digest(given.encode("utf-8"), ("Bearer " + token).encode("utf-8")):
        return respond(handler, {"error": "unauthorized"}, status=401)
    if not isinstance(body, dict):
        return respond(handler, {"error": "bad request"}, status=400)
    objective = str(body.get("objective") or "").strip()
    session_id = str(body.get("session_id") or "").strip()
    if not 1 <= len(objective) <= 2000:
        return respond(handler, {"error": "objective required"}, status=400)
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}", session_id):
        return respond(handler, {"error": "session required"}, status=400)
    from api import routes
    try:
        session = routes.get_session(session_id)
    except Exception:
        session = None
    if session is None:
        return respond(handler, {"error": "session not found"}, status=404)
    out = routes._handle_argus_sync_hard_bind(handler, session, objective, owner_text=objective)
    _keep_out_of_lane(routes, session_id)
    return out


def _keep_out_of_lane(routes, session_id):
    """A voice turn is shown in the voice dialog. Mark this routine turn's request and reply with the GUI's own
    ``_hidden`` flag so the old conversation lane does not show them a second time and leave them on the screen after
    the dialog closes. The travel display still reads the reply from the session."""
    try:
        with routes.LOCK:
            session = routes.SESSIONS.get(session_id)
        session = session or routes.get_session(session_id)
        corr = ""
        for message in reversed(getattr(session, "messages", None) or []):
            if (isinstance(message, dict) and message.get("role") == "assistant"
                    and message.get("ask_argus_hard_bind") and not message.get("ask_argus_pending")):
                corr = str(message.get("_correlation_id") or "")
                break
        if not corr:
            return
        for message in session.messages:
            if isinstance(message, dict) and str(message.get("_correlation_id") or "") == corr:
                message["_hidden"] = True
        session.save()
    except Exception:
        import logging
        logging.getLogger(__name__).exception("voice routine turn could not be kept out of the conversation lane")
