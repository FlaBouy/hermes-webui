"""Signed-in GUI view of biggy-voice-gate (display + the owner's GUI/Phone speech choice). v0.6

Rule R4: the GUI only displays. The gate answers the watch whether or not this route or any page exists.
No audio passes through here: destination GUI means the gate hands the reply to Smedley's own speaker path
(Room/Headset/Mute), so there is one receiver however many screens are open.

GET  /api/biggy/voicegate/feed?after=N  read: the existing Watch<>Biggy presentation boundary (signed-in principal
                                        or exact loopback local-socket trust, Biggy profile, same-origin, CSRF).
POST /api/biggy/voicegate/destination   write: a real signed-in owner only (review v0.5 finding 5). Anonymous
                                        local trust is presentation-only, as gui_output.strong_gui documents.
Only this server process reads the gate's reader key (file 0600); browsers never see it.
"""
import json
import re
import urllib.error
import urllib.request
import uuid
from pathlib import Path

PREFIX = "/api/biggy/voicegate/"
GATE = "http://127.0.0.1:8810"
READER_FILE = Path.home() / ".biggy-voice-gate" / "reader.token"
NS = uuid.UUID("6f1c2b4e-0b1d-4c55-9a77-3c1e8f0d2a10")  # stable request_id mapping for the pane's UUID format
GATE_TIMEOUT_S = 2.5
MAX_BODY = 256_000
PANE_ACTIONS = frozenset(f"{p}_{v}" for p in ("sentinel", "rag", "workspace", "resources", "paperclip", "nats", "temporal")
                         for v in ("open", "close"))
FEED_QUERY = re.compile(r"^after=-?\d{1,9}$")
EPOCH_RE = re.compile(r"^[a-f0-9]{12}$")
ROUTES = ("smedley", "smedley_unconfirmed", "smedley_offline", "muted", "phone")


def _deny(handler, msg="Existing GUI access required", status=403):
    from api import helpers
    helpers.j(handler, {"error": msg}, status=status)
    return True


def _gate(path, *, data=None, method="GET"):
    """One bounded loopback call to the gate with the reader key. Returns (status, body)."""
    headers = {"X-Gate-Reader": READER_FILE.read_text().strip()}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(GATE + path, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=GATE_TIMEOUT_S) as r:
            body = r.read(MAX_BODY + 1)
            if len(body) > MAX_BODY:
                raise ValueError("gate response too large")
            return r.status, body
    except urllib.error.HTTPError as e:
        body = e.read(65536)
        e.close()
        return e.code, body


def _origin_csrf_profile(handler):
    from api import routes
    from api.profiles import get_active_profile_name
    return (get_active_profile_name() == "biggy"
            and routes._check_same_origin_browser_request(handler, require_provenance=True)
            and routes._check_csrf(handler))


def _reader(handler, parsed):
    """The existing Watch<>Biggy presentation READ boundary. True = denied (response already sent)."""
    from api.auth import check_auth, is_auth_enabled
    from api.fleet_nats.http import auth_context
    from api.local_trust import classify_local_trust
    if not is_auth_enabled():
        return _deny(handler)
    if not check_auth(handler, parsed):
        return True  # check_auth already answered 401/redirect
    principal, _, _ = auth_context(handler)
    local = classify_local_trust(handler)
    local_gui = (local.get("trusted") is True and local.get("actor") == "local-socket" and local.get("reason") == "loopback"
                 and all(getattr(handler, "_local_trust_" + k, None) == local.get(k) for k in ("actor", "peer", "reason")))
    if not principal and not local_gui:
        return _deny(handler)
    if not _origin_csrf_profile(handler):
        return _deny(handler)
    return False


def _writer(handler, parsed):
    """Owner WRITE boundary, the authentication principle of gui_output.strong_gui without the old watch lease:
    a real signed-in principal on the Biggy profile; when a session cookie is used it must verify and its own
    CSRF token must match; then same-origin + CSRF. Anonymous local trust never qualifies. True = denied."""
    from api.auth import check_auth, is_auth_enabled
    from api.fleet_nats.http import auth_context
    if not is_auth_enabled():
        return _deny(handler, "Signed-in owner required")
    if not check_auth(handler, parsed):
        return True
    principal, profile, cookie = auth_context(handler)
    if principal is None or profile != "biggy":
        return _deny(handler, "Signed-in owner required")
    if cookie:
        from api.auth import (get_session_info, trusted_session_allows_active_profile, verify_session,
                              verify_csrf_token, CSRF_HEADER_NAME)
        csrf = handler.headers.get(CSRF_HEADER_NAME) or handler.headers.get("X-CSRF-Token") or ""
        if not (verify_session(cookie) and verify_csrf_token(cookie, csrf)):
            return _deny(handler, "Signed-in owner required")
        info = get_session_info(cookie)
        if info is None or not trusted_session_allows_active_profile(info):
            return _deny(handler, "Signed-in owner required")
    if not _origin_csrf_profile(handler):
        return _deny(handler, "Signed-in owner required")
    return False


def _turn(ev, epoch):
    """Gate event -> the pane's own biggy.watch.turn.v1 shape (validated again by the pane)."""
    state = ev.get("state")
    reply = ev.get("reply") or {"no_speech": "Didn't catch that.", "no_answer": "No answer this time."}.get(state, "")
    route = ev.get("audio_route") if ev.get("audio_route") in ROUTES else None
    dest = ev.get("destination") if ev.get("destination") in ("phone", "gui") else None
    return {"schema": "biggy.watch.turn.v1", "profile": "biggy",
            # request identity = gate epoch + device + request ID (never the display sequence alone)
            "request_id": str(uuid.uuid5(NS, f"{epoch}:{ev.get('device')}:{ev.get('rid')}")),
            "session_id": "voicegate", "stage": "failed" if state == "no_answer" else "ready",
            "voice": "biggy_austin", "title": "Biggy Voice",
            "question": str(ev.get("transcript") or "")[:2000], "reply": str(reply)[:10000],
            "updated_at_ms": int(ev.get("at_ms") or 0), "source": "voicegate",
            "output": {"destination": dest},
            "gate": {"epoch": epoch, "seq": int(ev.get("seq") or 0), "audio_route": route,
                     "server_ms": ev.get("server_ms") if isinstance(ev.get("server_ms"), (int, float)) else None,
                     "lane": str(ev.get("lane") or "")[:16]}}


def _event(ev, epoch):
    out = {"seq": int(ev.get("seq") or 0), "at_ms": int(ev.get("at_ms") or 0), "turn": _turn(ev, epoch)}
    g = ev.get("gui")
    if isinstance(g, dict) and g.get("action") in PANE_ACTIONS and re.fullmatch(r"[a-f0-9]{32}", str(g.get("command_id") or "")):
        out["pane"] = {"action": g["action"], "command_id": g["command_id"],
                       "at_ms": int(ev.get("at_ms") or 0), "deadline_ms": int(g.get("deadline_ms") or 0)}
    return out


def handle_get(handler, parsed):
    """Returns True when handled (always, for paths under PREFIX)."""
    if parsed.path != PREFIX + "feed":
        return _deny(handler, "not found", 404)
    if _reader(handler, parsed):
        return True
    if not FEED_QUERY.match(parsed.query or ""):
        return _deny(handler, "after=<integer> required", 400)
    from api import helpers
    try:
        st, body = _gate(f"/v1/feed?after={int(parsed.query.split('=', 1)[1])}")
        if st != 200:
            return _deny(handler, "voice gate unavailable", 502)
        f = json.loads(body)
        epoch = str(f.get("epoch") or "")
        if not EPOCH_RE.match(epoch):
            return _deny(handler, "voice gate unavailable", 502)
        dest = f.get("destination") if isinstance(f.get("destination"), dict) else {}
        helpers.j(handler, {"epoch": epoch, "seq": int(f.get("seq") or 0), "now_ms": int(f.get("now_ms") or 0),
                            "destination": {"destination": dest.get("destination"), "revision": dest.get("revision")},
                            "events": [_event(e, epoch) for e in (f.get("events") or [])]})
        return True
    except (OSError, ValueError, TypeError):
        return _deny(handler, "voice gate unavailable", 502)


def handle_post(handler, parsed, body):
    """POST /api/biggy/voicegate/destination. body is the already-read JSON object."""
    if parsed.path != PREFIX + "destination":
        return _deny(handler, "not found", 404)
    if _writer(handler, parsed):
        return True
    if not isinstance(body, dict) or set(body) != {"destination", "expected_revision"} \
            or body.get("destination") not in ("phone", "gui") or type(body.get("expected_revision")) is not int:
        return _deny(handler, "destination phone|gui and expected_revision required", 400)
    from api import helpers
    try:
        st, out = _gate("/v1/destination", method="POST", data=json.dumps(body).encode())
        if st not in (200, 409):
            return _deny(handler, "voice gate unavailable", 502)
        d = json.loads(out)
        helpers.j(handler, {"destination": d.get("destination"), "revision": d.get("revision"), "changed": d.get("changed") is True},
                  status=st)
        return True
    except (OSError, ValueError, TypeError):
        return _deny(handler, "voice gate unavailable", 502)
