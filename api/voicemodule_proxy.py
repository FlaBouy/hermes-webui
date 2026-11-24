"""Same-origin pass-through from the Biggy WebUI to the VoiceModule harness.

DRAFT, NOT INSTALLED. Lives in /Users/rick/Projects/voicemodule/cutover/ until Rick's cutover go.

Why: the harness listens on 127.0.0.1:8820 on Smedley. A GUI page on the tablet cannot reach that address, but it
can reach the WebUI it was loaded from. This file lets the signed-in page talk to the harness through the WebUI:

    /api/voicemodule/v1/<path>   ->   http://127.0.0.1:8820/v1/<path>

Rules:
- Only the GUI's own calls are passed (the lists below). The watch/phone form, the model-set control and the test
  page are NOT reachable this way.
- Who may call is decided by the WebUI itself: server.py runs check_auth() before handle_get()/handle_post() for
  every /api/ path, so an unsigned caller never gets here.
- Nothing from the browser except the body and its Content-Type goes on to the harness: no cookies, no
  Authorization, no forwarding headers. The harness therefore sees a caller on this machine, which is correct:
  the WebUI is vouching for its signed-in owner.
- A pane command on its way to the page gets the page executor's own action name and "detail" added here, using
  the WebUI's existing api.biggy_gui_control tables, so the page never has to guess them.

Registration (two places in api/routes.py; see cutover/README.md):
    if parsed.path.startswith("/api/voicemodule/"):
        from api.voicemodule_proxy import handle as _voicemodule
        return _voicemodule(handler, parsed, "GET")      # "POST" in handle_post
"""
from __future__ import annotations

import http.client
import json
import re
from urllib.parse import parse_qs, urlencode

HARNESS_HOST, HARNESS_PORT = "127.0.0.1", 8820
PREFIX = "/api/voicemodule"
MAX_BODY = 25 * 1024 * 1024
GET_PATHS = re.compile(r"^/v1/(?:health|status|turns|audio/[a-f0-9]{12})$")
POST_PATHS = re.compile(r"^/v1/(?:turn|stop|stop-work|wake|forget|workmode|gui/poll|gui/ack|gui/watch)$")
CLIENT_ID = re.compile(r"^[A-Za-z0-9_.:\-]{1,160}$")      # the page's own id: which screen a turn came from
GUI_SOURCES = ("typed", "ptt", "biggy_voice")       # the three inputs the GUI provides
TURN_OPTIONS = ("text_only", "memory_context", "exercise", "owner_procedure")
TURN_TIMEOUT_S, OTHER_TIMEOUT_S = 250, 10
# Harness module name -> the page executor's family name, where they differ.
MODULE_NAMES = {"planner": "daily_planner", "project_review": "planner_reviews"}
NO_DETAIL = re.compile(r"^(?:workspace|resources|sentinel|rag|paperclip)_(?:open|close)$")


def _send(handler, status, body, mime="application/json"):
    data = body if isinstance(body, (bytes, bytearray)) else json.dumps(body).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", mime)
    handler.send_header("Content-Length", str(len(data)))
    handler.send_header("Cache-Control", "no-store")
    handler.end_headers()
    handler.wfile.write(data)
    return True


def page_command(command, control=None):
    """Add what the page's executor needs to one harness pane command. Returns the command with either
    executor_action (+ detail when that action takes one) or refused (a short reason). Never raises."""
    out = dict(command)
    module, action = str(command.get("module") or ""), str(command.get("action") or "")
    if module=='reolink' and action=='private_camera':
        return out
    if action in ("route", "document", "camera"):   # a map route, a library document or an OLYMPUS camera: the page glue does these itself
                                           # with the map module and the document viewer the GUI already has
        return out
    if module == "cockpit" and action == "home" and not str(command.get("query") or "").strip():
        out["executor_action"] = "cockpit_home"
        return out
    if module=='synology':
        payload=command.get('payload')or{}
        if action!='open' or str(command.get('query')or'').strip() or set(payload) not in ({'schema','request_id','mode'},{'schema','request_id','mode','synology_request_id'}) or payload.get('schema')!='biggy.synology.request.v1' or payload.get('mode')not in ('find','login'):
            out['refused']='invalid fixed Synology view request';return out
        if payload.get('synology_request_id') and (not isinstance(payload['synology_request_id'],str) or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',payload['synology_request_id'])):
            out['refused']='invalid typed Synology binding';return out
        out.update(executor_action='synology_'+payload['mode'],detail={'target':'net-ds1618','mode':payload['mode'],'request_id':payload['request_id'],**({'typed_request_id':payload['synology_request_id']} if payload.get('synology_request_id') else {})})
        return out
    if action not in ("open", "close"):
        out["refused"] = "the page cannot do '%s' from the voice module yet" % action
        return out
    # OLYMPUS has its own existing native mount, not a pa_gui_control action.
    # Translate only these two pane intents into the private page executor.
    if module == "phone" and action == "open":
        after = (command.get("payload") or {}).get("phone_mirror_after",0)
        if type(after) not in (int,float) or not 0 <= after < 1e16:
            out["refused"]="invalid phone mirror boundary"
            return out
        out.update(executor_action="phone_open",detail={"phone":"open","after":after,"requested_at":(command.get("payload") or {}).get("phone_view_requested_at",0)})
        return out
    if module == "olympus":
        if str(command.get("query") or "").strip():
            out["refused"] = "OLYMPUS open/close does not navigate to a location"
        else:
            out["executor_action"] = "olympus_" + action
        return out
    name = "%s_%s" % (MODULE_NAMES.get(module, module), action)
    try:
        if control is None:
            from api import biggy_gui_control as control        # the WebUI's own tables
        # The page executor's full list is ACTIONS + SCREEN_ACTIONS (the WebUI's own tool schema uses that sum).
        # Checking ACTIONS alone refused the Planner, Daily Brief, Settings and every close (found 2026-11-15).
        if name not in tuple(control.ACTIONS) + tuple(getattr(control, "SCREEN_ACTIONS", ())):
            out["refused"] = "%s is not something the GUI can %s by command" % (module.replace("_", " "), action)
            return out
        out["executor_action"] = name
        if not NO_DETAIL.match(name):
            out["detail"] = control.screen_detail({"action": name, "query": str(command.get("query") or "")})
    except Exception as error:      # ScreenRefused and anything else: the page is told, nothing is guessed
        out.pop("executor_action", None)
        out["refused"] = "the GUI could not work out what to show (%s)" % (str(error) or type(error).__name__)[:120]
    return out


def _forward(method, path, query, body, content_type, connect=http.client.HTTPConnection):
    """One call to the harness. Returns (status, mime, bytes)."""
    timeout = TURN_TIMEOUT_S if path == "/v1/turn" else OTHER_TIMEOUT_S
    connection = connect(HARNESS_HOST, HARNESS_PORT, timeout=timeout)
    try:
        headers = {"Content-Type": content_type} if body is not None and content_type else {}
        connection.request(method, path + ("?" + query if query else ""), body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.getheader("Content-Type") or "application/json", response.read()
    finally:
        connection.close()


def handle(handler, parsed, method, connect=http.client.HTTPConnection, control=None):
    """Entry point for routes.py. Always answers the request and returns True."""
    path = parsed.path[len(PREFIX):] if parsed.path.startswith(PREFIX + "/") else ""
    allowed = GET_PATHS if method == "GET" else POST_PATHS if method == "POST" else None
    if not allowed or not allowed.match(path):
        return _send(handler, 404, {"error": "not found"})
    body, content_type, query = None, "", ""
    if method == "GET":
        if path == "/v1/turns":
            asked = parse_qs(parsed.query or "")
            limit = asked.get("limit", ["20"])[0]
            fields = {"limit": limit if limit.isdigit() else "20"}
            client = asked.get("client", [""])[0]
            if CLIENT_ID.match(client):          # a page reading back its OWN exercise turns (harness filters)
                fields["client"] = client
            query = urlencode(fields)
    else:
        try:
            length = int(handler.headers.get("Content-Length") or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            return _send(handler, 413, {"error": "body too large"})
        body = handler.rfile.read(length) if length else b""
        content_type = (handler.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        if path == "/v1/turn" and content_type.startswith("audio/"):
            asked = parse_qs(parsed.query or "")
            source, client = asked.get("source", ["ptt"])[0], asked.get("client", [""])[0]
            fields = {"source": source if source in ("ptt", "biggy_voice") else "ptt"}
            if CLIENT_ID.match(client):
                fields["client"] = client
            query = urlencode(fields)
        elif not body and path != "/v1/turn":
            content_type = ""                       # e.g. Stop: no body at all
        elif content_type != "application/json":
            return _send(handler, 415, {"error": "application/json or audio/wav expected"})
        elif path == "/v1/turn":
            try:                    # a page can only speak as one of the GUI's own inputs
                data = json.loads(body.decode("utf-8"))
                if not isinstance(data, dict) or not isinstance(data.get("text"), str):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                return _send(handler, 400, {"error": "text required"})
            client = data.get("client_id")
            asked = data
            data = {"source": data.get("source") if data.get("source") in GUI_SOURCES else "typed", "text": data["text"]}
            if isinstance(client, str) and CLIENT_ID.match(client):
                data["client_id"] = client
            # Per-turn options the harness understands, passed only when exactly true (2026-11-16, Cognitive Core
            # exercises): text_only (nothing synthesized), memory_context (advisory context), exercise (kept out of
            # the shared conversation and the default turn list).
            for option in TURN_OPTIONS:
                if asked.get(option) is True:
                    data[option] = True
            if 'synology_request_id' in asked:
                from api.olympus_control import _biggy_browser_allowed
                if not _biggy_browser_allowed(handler):return _send(handler,403,{'error':'authenticated Biggy browser required'})
                nonce=asked['synology_request_id']
                if data['source']!='typed' or not data.get('client_id') or not isinstance(nonce,str) or not re.fullmatch(r'[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}',nonce):
                    return _send(handler,400,{'error':'invalid typed Synology binding'})
                data['synology_request_id']=nonce
            body = json.dumps(data).encode("utf-8")
    if method == "POST" and path == "/v1/gui/poll":
        try:
            request_data = json.loads(body)
            visual = request_data.get("visual") or {}
            from api.brain_artifacts import principal
            identity = principal(handler)
            eligible = (visual.get("protocol") == 1 and visual.get("profile") == "biggy" and visual.get("cockpit") is True and visual.get("preview") is False)
            session_id = visual.get("session_id")
            if session_id:
                from api.models import get_session
                session = get_session(session_id)
                eligible = eligible and session.profile == "biggy" and not getattr(session,"read_only",False)
            request_data["visual"] = {"private_camera_protocol":1 if type(visual.get("private_camera_protocol")) is int and visual["private_camera_protocol"]==1 else 0, "eligible": bool(eligible), "account": identity["account"],
                "session_id": str(session_id or "")[:160], "focused": visual.get("focused") is True,
                "touched_age_s": visual.get("touched_age_s") if type(visual.get("touched_age_s")) in (int,float) else None}
            body = json.dumps(request_data).encode()
        except Exception:
            try:
                request_data = json.loads(body); request_data["visual"]={"eligible":False}; body=json.dumps(request_data).encode()
            except Exception: return _send(handler,400,{"error":"bad GUI poll"})
    try:
        status, mime, data = _forward(method, path, query, body, content_type, connect)
    except (OSError, http.client.HTTPException) as error:
        return _send(handler, 502, {"error": "the voice service is not reachable (%s)" % type(error).__name__})
    if path == "/v1/gui/poll" and status == 200:
        try:
            reply = json.loads(data.decode("utf-8"))
            if isinstance(reply, dict) and isinstance(reply.get("command"), dict):
                reply["command"] = page_command(reply["command"], control)
                data = json.dumps(reply).encode("utf-8")
        except (ValueError, UnicodeDecodeError):
            pass
    return _send(handler, status, data, mime)
