"""Profile-local phone transports for Biggy's cockpit.

Two lines, never mixed silently:
- "rick": Rick's own number. The linked handset places the call or sends the text
  (api/pa_phone_handset.py). This is the line used when none is named.
- "biggy": Biggy's own Twilio number, for texts and the click-to-call voice bridge.
A request uses exactly one line. If that line cannot do it, nothing is sent or dialled and the
error says why; the other number is never used in its place. Every result says which number
it left from. The browser never receives Twilio's credentials.
(The Google Messages web bridge was retired on 2026-11-12.)
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import time
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


_PROFILE_CONFIG = Path.home() / ".hermes" / "profiles" / "biggy" / "biggy-phone.json"
_TWILIO_BASE = "https://api.twilio.com/2010-04-01"
_E164 = re.compile(r"^\+[1-9]\d{7,14}$")


def _config_path() -> Path:
    override = str(os.getenv("BIGGY_PHONE_CONFIG") or "").strip()
    return Path(override).expanduser() if override else _PROFILE_CONFIG


def _load_config() -> dict[str, Any]:
    path = _config_path()
    if not path.is_file():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return {"_config_error": "Phone profile config is not valid JSON."}
    return value if isinstance(value, dict) else {"_config_error": "Phone profile config must be an object."}


_CHECKS: dict[str, tuple[float, Any]] = {}


def _cached(key: str, loader, ttl: float = 30.0):
    """The status checks start helper programs; do not repeat them on every panel refresh."""
    hit = _CHECKS.get(key)
    if hit and time.monotonic() - hit[0] < ttl:
        return hit[1]
    value = loader()
    _CHECKS[key] = (time.monotonic(), value)
    return value


def _handset():
    try:
        from api import pa_phone_handset
        return pa_phone_handset if pa_phone_handset.enabled() else None
    except Exception:
        return None


def _line(body: dict[str, Any]) -> str:
    value = str(body.get("line") or "").strip().casefold()
    if value in ("rick", "mine", "my", "me"):
        return "rick"
    if value in ("biggy", "twilio"):
        return "biggy"
    if value:
        raise ValueError("line must be rick or biggy")
    return "rick"


def _safe_identity(cfg: dict[str, Any]) -> dict[str, str]:
    handset = _handset()
    linked = handset.device_name() if handset else ""
    return {
        "device_label": linked or str(cfg.get("device_label") or "Phone"),
        "carrier": str(cfg.get("carrier") or "Verizon"),
    }


def _work_contact(person: dict) -> bool:
    text = " ".join([str(person.get("org") or ""), *[str(l) for l in person.get("labels") or []]]).casefold()
    return bool(re.search(r"\begs\b|engineering group", text))


def _safe_contacts(cfg: dict[str, Any]) -> dict[str, list[dict[str, str]]]:
    """The panel's contact list, from Google Contacts (the Rolodex) and nowhere else.

    A person is EGS when their card carries an EGS label or names the company; everyone else is Personal.
    Each person is listed once, with the first dialable number on their card. The hand-kept list in the
    phone profile was retired on 2026-11-12. If Google Contacts cannot be read the list is empty, not stale.
    """
    result: dict[str, list[dict[str, str]]] = {"EGS": [], "Personal": []}
    if _handset() is None:              # same switch that keeps test runs off real services
        return result
    try:
        from api import pa_rolodex
        people = pa_rolodex.people_with_phones()
    except Exception:
        people = None
    for person in people or []:
        number = ""
        for phone in person["phones"]:
            try:
                number = _phone(phone.get("number"), "contact number")
                break
            except ValueError:
                continue
        if number:
            result["EGS" if _work_contact(person) else "Personal"].append({"name": person["name"], "number": number})
    for items in result.values():
        items.sort(key=lambda item: item["name"].casefold())
    return result


def _readiness(cfg: dict[str, Any]) -> tuple[bool, list[str]]:
    missing: list[str] = []
    sid = str(cfg.get("account_sid") or "").strip()
    token = str(cfg.get("auth_token") or "").strip()
    from_number = str(cfg.get("from_number") or "").strip()
    if not sid.startswith("AC"):
        missing.append("Twilio Account SID")
    if not token:
        missing.append("Twilio auth token")
    if not _E164.fullmatch(from_number):
        missing.append("Twilio E.164 phone number")
    return not missing, missing


def phone_status() -> dict[str, Any]:
    cfg = _load_config()
    twilio_ready, missing = _readiness(cfg)
    twilio_sms_ready = twilio_ready and cfg.get("twilio_sms_enabled") is True
    identity = _safe_identity(cfg)
    config_error = str(cfg.get("_config_error") or "")
    handset = _handset()
    own = handset.status() if handset else {"ready": False, "detail": "Handset link is off."}
    own_ready = bool(own.get("ready"))
    sms_ready = own_ready or twilio_sms_ready
    try:
        _phone(cfg.get("bridge_device_number"), "bridge device number")
        bridge_ready = True
    except ValueError:
        bridge_ready = False
    twilio_voice_ready = twilio_ready and bridge_ready
    voice_ready = twilio_voice_ready or own_ready
    state = "error" if config_error else ("ready" if (sms_ready or voice_ready) else "disconnected")
    lines = {
        "rick": {"label": "My number", "sms_ready": own_ready, "voice_ready": own_ready,
                 "via": "handset" if own_ready else None, "detail": str(own.get("detail") or "")},
        "biggy": {"label": "Biggy's number", "sms_ready": twilio_sms_ready, "voice_ready": twilio_voice_ready, "via": "twilio" if twilio_ready else None,
                  "detail": _biggy_line_detail(cfg, twilio_ready, twilio_sms_ready, twilio_voice_ready)},
    }
    return {
        "schema": "biggy.phone.status.v1",
        "state": state,
        "connected": sms_ready or voice_ready,
        **identity,
        "sms_ready": sms_ready,
        "voice_ready": voice_ready,
        "history_ready": twilio_ready or bool(handset and handset.history(1)),
        "conversation": _cached("conversation", lambda: conversation_review(cfg)),
        "lines": lines,
        "sms_transport": "handset" if own_ready else ("twilio" if twilio_sms_ready else "unavailable"),
        "twilio_configured": twilio_ready,
        "voice_transport": "handset" if own_ready else ("twilio_click_to_call" if twilio_voice_ready else "unavailable"),
        "contacts": _safe_contacts(cfg),
        "missing": missing,
        "error": config_error or None,
        "config_path_hint": "~/.hermes/profiles/biggy/biggy-phone.json",
    }


def _sms_block_reason(cfg: dict[str, Any]) -> str:
    return str(cfg.get("twilio_sms_block_reason") or "Twilio SMS is waiting for carrier registration.")


def _biggy_line_detail(cfg: dict[str, Any], configured: bool, sms: bool, voice: bool) -> str:
    if not configured:
        return "Biggy's line is not configured."
    notes = []
    if not sms:
        notes.append("Texts are blocked: " + _sms_block_reason(cfg))
    if not voice:
        notes.append("Calls need the bridge device number in the phone profile.")
    return " ".join(notes) or "ready"


def _plain(exc: Exception) -> str:
    text = str(exc).strip().rstrip(".")[:200] or "the phone did not respond"
    return text[:1].upper() + text[1:]


def _require_ready(cfg: dict[str, Any]) -> None:
    ready, missing = _readiness(cfg)
    if not ready:
        raise RuntimeError("Phone is not connected: " + ", ".join(missing))


def _phone(value: Any, field: str = "phone number") -> str:
    text = re.sub(r"[^\d+]", "", str(value or "").strip())
    digits = re.sub(r"\D", "", text)
    if not text.startswith("+"):
        if len(digits) == 10:
            text = "+1" + digits
        elif len(digits) == 11 and digits.startswith("1"):      # US number saved with its leading 1
            text = "+" + digits
    if not _E164.fullmatch(text):
        raise ValueError(f"{field} must be a valid E.164 number")
    return text


def _twilio_request(cfg: dict[str, Any], resource: str, *, method: str = "GET", data: dict[str, Any] | None = None) -> dict[str, Any]:
    _require_ready(cfg)
    sid = str(cfg["account_sid"]).strip()
    token = str(cfg["auth_token"]).strip()
    url = f"{_TWILIO_BASE}/Accounts/{sid}/{resource.lstrip('/')}"
    body = urlencode(data).encode("utf-8") if data is not None else None
    request = Request(url, data=body, method=method)
    request.add_header("Authorization", "Basic " + base64.b64encode(f"{sid}:{token}".encode()).decode())
    request.add_header("Accept", "application/json")
    if body is not None:
        request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urlopen(request, timeout=12) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message")
        except Exception:
            detail = None
        raise RuntimeError(str(detail or f"Twilio returned HTTP {exc.code}")) from exc
    except (URLError, TimeoutError) as exc:
        raise RuntimeError("Twilio is unreachable") from exc
    return payload if isinstance(payload, dict) else {}


def phone_history(limit: int = 20) -> dict[str, Any]:
    cfg = _load_config()
    page_size = max(1, min(int(limit or 20), 50))
    handset = _handset()
    items: list[dict[str, Any]] = list(handset.history(page_size)) if handset else []
    if not _readiness(cfg)[0]:
        if not items:
            _require_ready(cfg)
        messages, calls = [], []
    else:
        messages = _twilio_request(cfg, f"Messages.json?PageSize={page_size}").get("messages", [])
        calls = _twilio_request(cfg, f"Calls.json?PageSize={page_size}").get("calls", [])
    for message in messages if isinstance(messages, list) else []:
        if not isinstance(message, dict):
            continue
        items.append({
            "kind": "sms",
            "direction": str(message.get("direction") or ""),
            "from": str(message.get("from") or ""),
            "to": str(message.get("to") or ""),
            "body": str(message.get("body") or "")[:2000],
            "status": str(message.get("status") or ""),
            "date": str(message.get("date_sent") or message.get("date_created") or ""),
        })
    for call in calls if isinstance(calls, list) else []:
        if not isinstance(call, dict):
            continue
        items.append({
            "kind": "call",
            "direction": str(call.get("direction") or ""),
            "from": str(call.get("from") or ""),
            "to": str(call.get("to") or ""),
            "status": str(call.get("status") or ""),
            "duration": str(call.get("duration") or ""),
            "date": str(call.get("start_time") or call.get("date_created") or ""),
        })
    def _when(item):
        try:
            return parsedate_to_datetime(str(item.get("date") or "")).timestamp()
        except Exception:
            return 0.0
    items.sort(key=_when, reverse=True)      # by time, not by the text of the date
    return {"schema": "biggy.phone.history.v1", "items": items[:page_size]}


def send_sms(body: dict[str, Any]) -> dict[str, Any]:
    if body.get("confirmed") is not True:
        raise PermissionError("explicit confirmation is required before sending a text")
    cfg = _load_config()
    text = str(body.get("body") or "").strip()
    if not text:
        raise ValueError("message body is required")
    if len(text) > 1600:
        raise ValueError("message body is too long")
    recipient = _phone(body.get("to"), "recipient")
    if _line(body) == "rick":
        # Rick's own number: the handset sends it or nothing does. Never Biggy's number.
        handset = _handset()
        if handset is None:
            raise RuntimeError("Nothing was sent. Your phone is not linked. Biggy's number is a separate choice.")
        try:
            return {"schema": "biggy.phone.sms.v1", **handset.text(recipient, text)}
        except (PermissionError, RuntimeError) as exc:
            raise RuntimeError(f"Nothing was sent. {_plain(exc)}. Biggy's number is a separate choice.") from exc

    ready, _missing = _readiness(cfg)
    if not ready:
        raise RuntimeError("Nothing was sent. Biggy's number is not set up.")
    if cfg.get("twilio_sms_enabled") is not True:
        raise RuntimeError(f"Nothing was sent. Biggy's number cannot text yet: {_sms_block_reason(cfg)}")
    data = {
        "To": recipient,
        "From": _phone(cfg.get("from_number"), "Twilio number"),
        "Body": text,
    }
    messaging_service = str(cfg.get("messaging_service_sid") or "").strip()
    if messaging_service.startswith("MG"):
        data["MessagingServiceSid"] = messaging_service
    payload = _twilio_request(cfg, "Messages.json", method="POST", data=data)
    return {
        "schema": "biggy.phone.sms.v1",
        "ok": True,
        "transport": "twilio",
        "sid": str(payload.get("sid") or ""),
        "status": str(payload.get("status") or "queued"),
        "line": "biggy",
        "detail": f"Text {str(payload.get('status') or 'queued')} to {recipient} from Biggy's number, not yours.",
    }


def _conversation_admin(cfg, action, request_id=None):
    settings = cfg.get("conversation_service") or {}
    if not isinstance(settings, dict) or not settings.get("python"):
        raise RuntimeError("Biggy conversation service is not configured")
    allowed = {"review", "verify", "send", "call-owner"}
    if action not in allowed:
        raise ValueError("Unknown conversation action")
    argv = [settings["python"], settings["admin_script"], action]
    if action in {"verify", "send"}:
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,100}", str(request_id or "")):
            raise ValueError("A valid review item is required")
        argv += ["--id", request_id]
    if action != "review":
        argv.append("--approve")
    env = dict(os.environ, BIGGY_MESSAGING_STATE=settings["state_dir"],
               BIGGY_MESSAGING_ORIGIN=settings["origin"],
               BIGGY_TELEPHONY_CONFIG=settings["config_path"])
    try:
        result = subprocess.run(argv, env=env, capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("Action status is uncertain; check phone history before retrying") from exc
    if result.returncode:
        raise RuntimeError("Conversation action did not complete. Check consent and activation status before retrying.")
    return json.loads(result.stdout) if action == "review" else {"ok": True, "detail": result.stdout.strip()[:200]}


def conversation_review(cfg=None):
    cfg = cfg if cfg is not None else _load_config()
    if not cfg.get("conversation_service"):
        return {"configured": False}
    try:
        return {"configured": True, **_conversation_admin(cfg, "review")}
    except Exception:
        return {"configured": True, "error": "Conversation review is unavailable", "voice_enabled": False, "sms_enabled": False}


def review_conversation(body):
    if body.get("confirmed") is not True:
        raise PermissionError("explicit confirmation is required")
    action = body.get("action")
    if action not in {"verify", "send"}:
        raise ValueError("Unknown review action")
    return _conversation_admin(_load_config(), action, body.get("id"))


def start_call(body: dict[str, Any]) -> dict[str, Any]:
    if body.get("confirmed") is not True:
        raise PermissionError("explicit confirmation is required before starting a call")
    cfg = _load_config()
    if body.get("mode") == "biggy":
        result = _conversation_admin(cfg, "call-owner")
        return {"schema": "biggy.phone.call.v1", "transport": "biggy_conversation", **result}
    target = _phone(body.get("to"), "recipient")
    if _line(body) == "rick":
        handset = _handset()
        if handset is None:
            raise RuntimeError("Nothing was dialled. Your phone is not linked. Biggy's number is a separate choice.")
        try:
            return {"schema": "biggy.phone.call.v1", **handset.call(target)}
        except (PermissionError, RuntimeError) as exc:
            raise RuntimeError(f"Nothing was dialled. {_plain(exc)}. Biggy's number is a separate choice.") from exc
    bridge_device = _phone(cfg.get("bridge_device_number"), "bridge device number")
    from_number = _phone(cfg.get("voice_from_number") or cfg.get("from_number"), "Twilio number")
    # Click-to-call: Twilio rings Rick's Galaxy first. Once he answers, Twilio
    # dials the selected contact using the Biggy number as caller ID. Calling
    # the contact first and then running the old static forwarding TwiML would
    # reverse the bridge and could dial Rick's phone twice.
    twiml = (
        '<Response><Say>Connecting your call.</Say>'
        f'<Dial callerId="{from_number}"><Number>{target}</Number></Dial>'
        '</Response>'
    )
    payload = _twilio_request(cfg, "Calls.json", method="POST", data={
        "To": bridge_device,
        "From": from_number,
        "Twiml": twiml,
    })
    return {
        "schema": "biggy.phone.call.v1",
        "ok": True,
        "transport": "twilio_click_to_call",
        "sid": str(payload.get("sid") or ""),
        "status": str(payload.get("status") or "queued"),
        "line": "biggy",
        "detail": f"Biggy's number is ringing your phone first, then it will connect {target}. They will see Biggy's number.",
    }
