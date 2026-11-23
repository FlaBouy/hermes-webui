"""Bounded Biggy-to-OLYMPUS control over the active browser's native mount.

The browser may receive and acknowledge server-admitted commands. It cannot
enqueue them. Queue entries are ephemeral, single-consumer and never hydrated
from chat history. Shared actions separately retain their existing Core journal.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
import re
import secrets
from threading import Condition
from time import monotonic

ROUTE_SOURCE = "Mapbox Geocoding v6, Directions v5, Search Box"
MAX_POINTS = 100_000
LEASE_SECONDS = 5.0
COMMAND_SECONDS = 22.0
KEY = re.compile(r"[A-Za-z0-9_-]{1,160}\Z")
GENERATION = re.compile(r"[a-f0-9-]{36}\Z")
COMMAND = re.compile(r"[a-f0-9]{32}\Z")
NATIVE_CHAT_HEADER = "X-Biggy-Olympus-Context"
NATIVE_CHAT_INSTRUCTION = (
    "The current owner message was explicitly submitted from the mounted OLYMPUS Chat. "
    "Use OLYMPUS as the display for map requests unless the owner asks for the regular travel pane "
    "or excludes OLYMPUS. A new road route uses maps_read; a native map command uses the existing OLYMPUS action. "
    "Keep the owner message verbatim and apply these instructions only to this turn."
)

_NO_ARGS = ("open", "close", "home", "get_view", "stop_tracking", "clear_route", "fit_route", "stop_fly")
_ACTION_ARGS = {
    "location": {"query": {"type": "string", "minLength": 1, "maxLength": 200}},
    "layer": {"layerId": {"type": "string", "pattern": "^[a-z][a-z0-9_-]{0,63}$"}, "enabled": {"type": "boolean"}},
    "track": {"query": {"type": "string", "minLength": 1, "maxLength": 128},
              "layerId": {"enum": ["flights", "military", "satellites", "ships"]}},
    # Rick 2026-11-23: open one public/traffic camera by the owner's own words; OLYMPUS matches it.
    "camera": {"query": {"type": "string", "minLength": 1, "maxLength": 200}},
    "fly_route": {"speed": {"enum": ["slow", "normal", "fast"]}},
}


def action_schema(*, operation_id=True):
    variants = []
    for action in (*_NO_ARGS, *_ACTION_ARGS):
        fields = _ACTION_ARGS.get(action, {})
        properties = {"action": {"const": action}, **fields}
        if operation_id:
            properties["operation_id"] = {"type": "string", "format": "uuid"}
        variants.append({"type": "object", "additionalProperties": False,
                         "properties": properties, "required": list(properties)})
    return {"description": (
        "Control only the active OLYMPUS display. Use for a current explicit OLYMPUS command. "
        "For a new road route, use maps_read with the actual endpoints instead. "
        "To show a specific traffic or public camera, use action camera with the owner's words for it "
        "(for example 'US 61 at Florida Blvd'); OLYMPUS turns cameras on and picks the closest name match. "
        "The browser and native map must acknowledge before reporting success."
    ), "oneOf": variants}


_SCOPE_WORD = re.compile(r"\bolympus\b", re.I)
_DIRECT_SCOPE = re.compile(
    r"^\s*(?:(?:hey\s+)?bigg(?:y|ie)[,!:]?\s+)?(?:hey\s+)?olympus(?:\s*[,!:]|\s+(?=(?:open|close|map|route|show|go|fly|track|clear|fit|display|where|what|layer|stop)\b))|"
    r"\b(?:on|in|inside|with|using|to|into|via)\s+(?:the\s+)?olympus(?:\s+(?:panel|map|display|globe))?\b|"
    r"\b(?:ask|tell|have|open|close|launch|show|dismiss|use)\s+(?:the\s+)?olympus\b",
    re.I,
)
_NEGATED = re.compile(r"\b(?:do not|don't|never|instead of|not)\s+(?:\w+\s+){0,4}olympus\b|"
                      r"\bolympus[,!:]?\s+(?:do not|don't|never)\b", re.I)
_ROUTINE_DISPLAY = re.compile(r"\b(?:travel pane|regular map|usual map|routine map)\b", re.I)
_FOLLOWUP = re.compile(
    r"^\s*(?:(?:actually|instead|no|now|okay|ok)[, ]+)?"
    r"(?:change|correct|replace|reroute|try|use|make|avoid|what about)\b", re.I
)


def _unquoted(text):
    return re.sub(r'''"[^"]*"|“[^”]*”|‘[^’]*’|(?<!\w)'[^']*'|\x60[^\x60]*\x60''', " ", str(text or ""))


def explicitly_scoped(text):
    plain = _unquoted(text)
    return bool(_DIRECT_SCOPE.search(plain) and not _NEGATED.search(plain)
                and not re.search(r"\bolympus\s+mons\b", plain, re.I)
                and not _ROUTINE_DISPLAY.search(plain))


_ACTION_VERBS = {
    "open": r"open|launch|start|show|bring up",
    "close": r"close|dismiss|hide|exit",
    "home": r"home|reset",
    "get_view": r"where|what.*view|current view|camera position|coordinates",
    "location": r"go|fly|move|zoom|show|center|focus",
    "layer": r"layer|show|hide|enable|disable|turn (?:on|off)",
    "track": r"track|follow",
    "camera": r"camera|cam|cctv|feed",
    "stop_tracking": r"stop|end|cancel|untrack",
    "clear_route": r"clear|remove|delete",
    "fit_route": r"fit|frame|zoom|show",
    "fly_route": r"fly|flythrough|animate",
    "stop_fly": r"stop|end|cancel",
}


def validate_action_for_owner(command, objective, *, operation_id=False, receiver=None):
    from api.shared_backend_contract import validate_schema

    validate_schema(command, action_schema(operation_id=operation_id))
    # Structure only: the model's structured choice is the intent. The owner's
    # wording (scope words, verb lists) is no longer re-checked here.
    return deepcopy(command)


def route_scope(text, *, previous_route=None, receiver=None):
    """A live OLYMPUS window alone conveys no route intent."""
    plain = _unquoted(text)
    if _ROUTINE_DISPLAY.search(plain) or _NEGATED.search(plain):
        return "travel"
    if getattr(receiver, "native_chat", False) or explicitly_scoped(text):
        return "olympus"
    if previous_route == "olympus" and not _SCOPE_WORD.search(plain) and _FOLLOWUP.search(plain):
        return "olympus"
    return "travel"


def last_route_scope(session, objective, receiver):
    """Only a directly preceding, successfully displayed OLYMPUS route is inheritable."""
    if not receiver:
        return None
    rows = [r for r in getattr(session, "messages", []) if isinstance(r, dict)]
    if rows and rows[-1].get("role") == "user" and rows[-1].get("content") == objective:
        rows.pop()
    if not rows or rows[-1].get("role") != "assistant":
        return None
    tail = rows[-1]
    receipt = tail.get("olympus_receipt") or {}
    if (tail.get("route_display") == "olympus" and receipt.get("state") == "committed"
            and receipt.get("native_chat") is not True
            and receipt.get("generation") == receiver.fingerprint):
        return "olympus"
    return None


def route_command(result, *, correlation_id):
    """Qualify exact returned route evidence and project without resampling it."""
    model = result.get("map_view_model")
    contract = result.get("route_contract")
    if (result.get("ok") is not True or result.get("response_status") != "COMPLETED"
            or not isinstance(correlation_id, str) or not KEY.fullmatch(correlation_id)
            or result.get("core_return_correlation") != correlation_id
            or not isinstance(model, dict) or model.get("available") is not True
            or model.get("schema") not in {"argus.map_view_model.v1", "jarvis.map_view_model.v1"}
            or model.get("emitted_by") not in {"A.R.G.U.S. PA Tool", "Jarvis II PA Tool"}
            or model.get("source") != ROUTE_SOURCE
            or not isinstance(contract, dict) or contract.get("status") != "VERIFIED"
            or contract.get("authority") != "n8n_pa_core"
            or any(not isinstance(contract.get(k), str) or not contract[k].strip()
                   for k in ("origin_query", "destination_query"))):
        raise ValueError("olympus_mapbox_evidence_unverified")
    route = model.get("route")
    if not isinstance(route, dict) or route.get("mode") != "driving":
        raise ValueError("olympus_mapbox_route_unavailable")
    geometry = route.get("geometry")
    coords = geometry.get("coordinates") if isinstance(geometry, dict) else None
    if (not isinstance(coords, list) or geometry.get("type") != "LineString"
            or not 2 <= len(coords) <= MAX_POINTS
            or any(not isinstance(p, list) or len(p) != 2
                   or not all(type(v) in (int, float) and math.isfinite(v) for v in p)
                   or not (-180 <= p[0] <= 180 and -90 <= p[1] <= 90) for p in coords)
            or not any(p != coords[0] for p in coords[1:])):
        raise ValueError("olympus_mapbox_geometry_unverified")
    metrics = {k: route.get(k) for k in ("distance_m", "duration_min")}
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in metrics.values()):
        raise ValueError("olympus_mapbox_metrics_unverified")
    labels = {}
    for endpoint in ("origin", "destination"):
        item = model.get(endpoint)
        label = item.get("label") if isinstance(item, dict) else None
        if (not isinstance(label, str) or not 1 <= len(label) <= 500
                or any(ord(c) < 32 for c in label)):
            raise ValueError("olympus_mapbox_endpoint_unverified")
        labels[endpoint] = label
    if contract.get("resolved_destination") != labels["destination"]:
        raise ValueError("olympus_mapbox_destination_changed")
    evidence = {"geometry": deepcopy(geometry), **metrics, **labels, "source": ROUTE_SOURCE,
                "mode": "driving", "correlation_id": correlation_id}
    digest = hashlib.sha256(json.dumps(evidence, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    return {"action": "display_route", "evidence": evidence, "evidence_sha256": digest}


@dataclass(frozen=True)
class Receiver:
    sid: str
    generation: str
    client_id: str = ""
    native_chat: bool = field(default=False, compare=False)

    @property
    def fingerprint(self):
        return hashlib.sha256(self.generation.encode()).hexdigest()


class BrowserCommands:
    def __init__(self, clock=monotonic):
        self._clock = clock
        self._condition = Condition()
        self._receivers = {}
        self._pending = {}

    def ticket(self, sid, *, generation=None, client_id=None):
        with self._condition:
            self._prune()
            matches = [r for r in self._receivers if r.sid == sid
                       and (generation is None or generation == r.generation)
                       and (client_id is None or client_id == r.client_id)]
            return matches[0] if len(matches) == 1 else None

    def _prune(self):
        now = self._clock()
        for receiver, expiry in list(self._receivers.items()):
            if expiry <= now:
                self._drop(receiver)
        for receiver, row in list(self._pending.items()):
            if row["deadline"] <= now:
                self._pending.pop(receiver, None)
                self._condition.notify_all()

    def _drop(self, receiver):
        self._receivers.pop(receiver, None)
        self._pending.pop(receiver, None)
        self._condition.notify_all()

    def poll(self, receiver):
        with self._condition:
            self._prune()
            if receiver not in self._receivers and len(self._receivers) >= 128:
                return {"active": False}
            self._receivers[receiver] = self._clock() + LEASE_SECONDS
            row = self._pending.get(receiver)
            if not row or row["claimed"]:
                return {"active": True, "pending_id": row["id"] if row else None}
            row["claimed"] = True
            ttl_ms = int(max(0, row["deadline"] - self._clock()) * 1000)
            return {"active": True, "pending_id": row["id"], "command_id": row["id"],
                    "command": deepcopy(row["command"]), "ttl_ms": ttl_ms}

    def revoke(self, receiver):
        with self._condition:
            self._drop(receiver)

    def confirm(self, receiver, command_id):
        with self._condition:
            self._prune()
            row = self._pending.get(receiver)
            if not row or not row["claimed"] or row["id"] != command_id or row["started"]:
                return {"ok": False}
            row["started"] = True
            return {"ok": True, "ttl_ms": int(max(0, row["deadline"] - self._clock()) * 1000)}

    def ack(self, receiver, command_id, ok, view=None):
        with self._condition:
            self._prune()
            row = self._pending.get(receiver)
            if not row or not row["started"] or row["id"] != command_id or row["reply"] is not None:
                return False
            if view is not None and (not ok or row["command"]["action"] != "get_view" or not valid_view(view)):
                return False
            if ok and row["command"]["action"] == "get_view" and view is None:
                return False
            row["reply"] = ok
            row["view"] = deepcopy(view)
            self._condition.notify_all()
            return True

    def execute(self, receiver, request_id, command, *, cancelled=None, deadline=None):
        if not isinstance(receiver, Receiver) or not isinstance(request_id, str) or not KEY.fullmatch(request_id):
            return {"state": "rejected", "reason": "olympus_display_unavailable"}
        stop_at = self._clock() + COMMAND_SECONDS
        if deadline is not None:
            stop_at = min(deadline, stop_at)
        def is_cancelled():
            return cancelled is not None and cancelled()

        if is_cancelled():
            return {"state": "rejected", "reason": "olympus_display_unavailable"}
        with self._condition:
            self._prune()
            if (receiver not in self._receivers or receiver in self._pending
                    or stop_at <= self._clock()):
                return {"state": "rejected", "reason": "olympus_display_unavailable"}
            row = {"id": secrets.token_hex(16), "command": deepcopy(command),
                   "deadline": stop_at, "claimed": False, "started": False, "reply": None}
            self._pending[receiver] = row
        state = "outcome_unknown"
        try:
            while not is_cancelled():
                with self._condition:
                    self._prune()
                    if self._pending.get(receiver) is not row:
                        break
                    if row["reply"] is not None:
                        state = "committed" if row["reply"] is True else "failed"
                        break
                    self._condition.wait(timeout=min(.15, max(0, stop_at - self._clock())))
            if is_cancelled():
                state = "outcome_unknown"
            return {"state": state, "command_id": row["id"], "request_id": request_id,
                    "action": command["action"], "generation": receiver.fingerprint,
                    **({"view": row["view"]} if state == "committed" and row.get("view") else {}),
                    **({"evidence_sha256": command["evidence_sha256"]} if "evidence_sha256" in command else {})}
        finally:
            with self._condition:
                if self._pending.get(receiver) is row:
                    self._pending.pop(receiver)


BROWSER_COMMANDS = BrowserCommands()
_REQUEST_GENERATION = ContextVar("olympus_request_generation", default="")
_NATIVE_CHAT = ContextVar("olympus_native_chat", default=False)
_NATIVE_CHAT_RECEIVER = ContextVar("olympus_native_chat_receiver", default=None)


def _biggy_browser_allowed(handler):
    from api.auth import is_auth_enabled, parse_cookie, verify_csrf_token, CSRF_HEADER_NAME
    from api.local_trust import anonymous_local_browser_allowed
    from api.profiles import get_active_profile_name
    from api.routes import _check_same_origin_browser_request, _check_csrf

    if (not is_auth_enabled() or get_active_profile_name() != "biggy"
            or not _check_same_origin_browser_request(handler, require_provenance=True)
            or not _check_csrf(handler)):
        return False
    if verify_csrf_token(parse_cookie(handler) or "", handler.headers.get(CSRF_HEADER_NAME) or ""):
        return True
    # Reuse the WebUI's existing cookie-free browser admission only with
    # Origin or Referer. Fetch-site metadata alone cannot grant this path.
    return bool((handler.headers.get("Origin") or handler.headers.get("Referer"))
                and anonymous_local_browser_allowed(handler))


def browser_native_chat_allowed(handler, path):
    """An exact mounted-browser marker is eligible only on the two typed ingresses."""
    return bool(handler.command == "POST" and path in {"/api/chat/start", "/api/biggy/realtime/coordinator-start"}
                and handler.headers.get(NATIVE_CHAT_HEADER) == "native-chat"
                and GENERATION.fullmatch(handler.headers.get("X-Biggy-Olympus-Generation", ""))
                and _biggy_browser_allowed(handler))


def native_chat_request():
    return _NATIVE_CHAT.get()


@contextmanager
def request_browser_scope(headers, *, native_chat=False):
    generation = headers.get("X-Biggy-Olympus-Generation", "")
    token = _REQUEST_GENERATION.set(generation if GENERATION.fullmatch(generation) else "")
    scope = _NATIVE_CHAT.set(native_chat is True)
    pinned = _NATIVE_CHAT_RECEIVER.set(None)
    try:
        yield
    finally:
        _NATIVE_CHAT_RECEIVER.reset(pinned)
        _NATIVE_CHAT.reset(scope)
        _REQUEST_GENERATION.reset(token)


@contextmanager
def voice_receiver_scope(receiver):
    """Bind the receiver already admitted on a Voice job to this worker thread."""
    generation = getattr(receiver, "generation", "") or ""
    token = _REQUEST_GENERATION.set(generation if isinstance(generation, str) and GENERATION.fullmatch(generation) else "")
    try:
        yield
    finally:
        _REQUEST_GENERATION.reset(token)


def request_ticket(session_id):
    generation = _REQUEST_GENERATION.get()
    if native_chat_request():
        pinned = _NATIVE_CHAT_RECEIVER.get()
        if pinned:
            return pinned if pinned.sid == session_id else None
    receiver = BROWSER_COMMANDS.ticket(session_id, generation=generation) if generation else None
    if receiver and native_chat_request():
        # Keep the admitted display intent if the frame revokes while source
        # work runs. The receiver still needs a live lease to execute.
        receiver = replace(receiver, native_chat=True)
        _NATIVE_CHAT_RECEIVER.set(receiver)
    return receiver


def selected_physical_ticket(session_id, selection_epoch):
    if not selection_epoch:
        return None
    from api.voice_selection import store, CONTROLLERS
    try:
        selection = store().require(session_id, selection_epoch)
        live = CONTROLLERS.snapshot(selection)
    except (OSError, ValueError, PermissionError):
        return None
    if not live.get("controller_connected"):
        return None
    return BROWSER_COMMANDS.ticket(session_id, client_id=selection["client_id"])


def browser_http(handler, body, *, respond):
    from api.models import get_session
    if not _biggy_browser_allowed(handler):
        return respond(handler, {"error": "Authenticated Biggy display required"}, status=403)
    sid, generation, verb, client_id = (body.get(k) for k in ("session_id", "generation", "verb", "client_id"))
    required = {"session_id", "generation", "verb", "client_id"}
    if verb == "confirm":
        required.add("command_id")
    if verb == "ack":
        required |= {"command_id", "ok"}
        if "view" in body:
            required.add("view")
    if (set(body) != required or not isinstance(sid, str) or not KEY.fullmatch(sid)
            or not isinstance(generation, str) or not GENERATION.fullmatch(generation)
            or not isinstance(client_id, str) or client_id and not KEY.fullmatch(client_id)
            or verb not in ("poll", "revoke", "confirm", "ack")):
        return respond(handler, {"error": "Invalid OLYMPUS browser receipt"}, status=400)
    receiver = Receiver(sid, generation, client_id)
    if verb == "revoke":
        BROWSER_COMMANDS.revoke(receiver)
        return respond(handler, {"ok": True})
    try:
        session = get_session(sid)
    except KeyError:
        return respond(handler, {"error": "Biggy session unavailable"}, status=404)
    if session.profile != "biggy" or getattr(session, "read_only", False):
        return respond(handler, {"error": "Biggy session required"}, status=403)
    if verb == "poll":
        return respond(handler, BROWSER_COMMANDS.poll(receiver))
    if (not isinstance(body["command_id"], str) or not COMMAND.fullmatch(body["command_id"])
            or verb == "ack" and type(body["ok"]) is not bool):
        return respond(handler, {"error": "Invalid OLYMPUS browser receipt"}, status=400)
    if verb == "confirm":
        result = BROWSER_COMMANDS.confirm(receiver, body["command_id"])
        return respond(handler, result, status=200 if result["ok"] else 409)
    ok = BROWSER_COMMANDS.ack(receiver, body["command_id"], body["ok"], body.get("view"))
    return respond(handler, {"ok": ok}, status=200 if ok else 409)


_ACTION_CONFIRMATION = {
    "open": "OLYMPUS is open.",
    "close": "OLYMPUS is closed.",
    "home": "OLYMPUS is at Home.",
    "get_view": "OLYMPUS reported its current view.",
    "location": "OLYMPUS applied the location view.",
    "layer": "OLYMPUS applied the layer setting.",
    "track": "OLYMPUS started tracking the requested target.",
    "camera": "OLYMPUS opened the best-matching camera; its name is on the camera card.",
    "stop_tracking": "OLYMPUS tracking stopped.",
    "clear_route": "OLYMPUS cleared the route.",
    "fit_route": "OLYMPUS fitted the route.",
    "fly_route": "The OLYMPUS route fly-through started.",
    "stop_fly": "The OLYMPUS route fly-through stopped.",
}


def valid_view(view):
    bounds = {"latitude": (-90, 90), "longitude": (-180, 180), "height_m": (-10000, 1e9)}
    return (isinstance(view, dict) and set(view) == set(bounds)
            and all(type(view[k]) in (int, float) and math.isfinite(view[k])
                    and lower <= view[k] <= upper for k, (lower, upper) in bounds.items()))


def action_reply(action, receipt):
    view = receipt.get("view") if isinstance(receipt, dict) else None
    if action == "get_view":
        if isinstance(view, dict) and set(view) == {"latitude", "longitude", "height_m"}:
            try:
                view = {key:float(value) for key,value in view.items()
                        if type(value) in (int,float,str) and len(str(value))<=20}
            except ValueError:
                view = None
        if not valid_view(view):
            return "OLYMPUS could not confirm its current view."
        return (f"OLYMPUS camera is at latitude {view['latitude']:.4f}, longitude "
                f"{view['longitude']:.4f}, and {view['height_m']:.0f} metres above the reference ellipsoid.")
    return _ACTION_CONFIRMATION.get(action, "OLYMPUS confirmed the command.")


def apply_route_delivery(result, session, objective, plan, receiver, *, request_id, correlation_id,
                         cancelled=None, deadline=None, scope=None):
    """Deliver one verified live result. The original provider models stay intact."""
    if not isinstance(plan, dict) or "maps_read" not in (plan.get("allowed_read_tools") or ()):
        return result
    scope = scope or route_scope(objective, previous_route=last_route_scope(session, objective, receiver), receiver=receiver)
    if scope != "olympus":
        return result
    out = dict(result, route_display="olympus")
    try:
        command = route_command(result, correlation_id=correlation_id)
        params = plan.get("route_parameters") or {}
        contract = result["route_contract"]
        normalize = lambda text: " ".join(str(text or "").split()).casefold()
        if any(normalize(contract.get(key + "_query")) != normalize(params.get(key))
               for key in ("origin", "destination")):
            raise ValueError("olympus_mapbox_endpoints_changed")
    except ValueError as exc:
        out["olympus_receipt"] = {"state": "rejected", "reason": str(exc)}
        reply = "I could not verify the requested Mapbox route for OLYMPUS."
    else:
        receipt = BROWSER_COMMANDS.execute(receiver, request_id, command, cancelled=cancelled, deadline=deadline)
        out["olympus_receipt"] = {**receipt, "native_chat": True} if getattr(receiver, "native_chat", False) else receipt
        if receipt["state"] == "committed":
            reply = "The verified Mapbox route is displayed in OLYMPUS."
        elif receipt["state"] == "outcome_unknown":
            reply = "The Mapbox route is verified. Its OLYMPUS display outcome is unconfirmed."
        else:
            reply = "The Mapbox route is verified. OLYMPUS could not display it on the active screen."
    for field in ("reply", "spoken_text", "spoken_reply"):
        value = out.get(field)
        if not isinstance(value, str):
            continue
        # Core knows the route evidence. Only a native receipt establishes its
        # display. Keep the actual source answer, including calendar clauses.
        value = re.sub(r'\bThe route is on the screen\.\s*', '', value)
        value = re.sub(r'\bI put public [^.!?]* options on the screen\.\s*', '', value)
        out[field] = " ".join((value.strip(), reply)).strip()
    return out
