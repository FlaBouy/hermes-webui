"""Rick's own phone line, worked through the handset itself over the Planner phone link.

A call or text made here leaves from Rick's real number, because the phone places it. Twilio stays
Biggy's separate line. Nothing here falls back to another number: if the handset cannot do it, the
caller is told and decides. The phone is never unlocked by Biggy.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from datetime import datetime, timezone
from email.utils import format_datetime

_lock = threading.Lock()
_names: dict[str, tuple[float, str]] = {}
_JOURNAL = "biggy-phone-handset.jsonl"
_SEND = re.compile(r"^send(?:\s+(?:sms|mms|message|text|encrypted message|rcs message))?$", re.I)
_REFUSED = re.compile(r"SecurityException|Permission Denial|Error:|unable to resolve|No Activity found", re.I)


def enabled() -> bool:
    """Never touch a real phone from a test run."""
    return not os.environ.get("PYTEST_CURRENT_TEST") and os.environ.get("BIGGY_PHONE_HANDSET", "").lower() not in ("0", "off", "false")


def _agent():
    from api import pa_phone_agent
    return pa_phone_agent


def _run(args):
    from api import pa_phone_device
    return pa_phone_device.run(args)


def reachable() -> str:
    """Serial (or Wi-Fi address) of the linked phone, or '' when none is connected."""
    if not enabled():
        return ""
    try:
        return _agent()._device()
    except Exception:
        return ""


def device_name(device: str = "") -> str:
    """The phone's own name (Settings > About phone), so a new handset labels itself."""
    device = device or reachable()
    if not device:
        return ""
    with _lock:
        cached = _names.get(device)
        if cached and time.monotonic() - cached[0] < 600:
            return cached[1]
    try:
        name = _run(["-s", device, "shell", "settings", "get", "global", "device_name"]).strip()
        if not name or name == "null":
            name = _run(["-s", device, "shell", "getprop", "ro.product.model"]).strip()
    except Exception:
        name = ""
    name = re.sub(r"[^\w .'()+-]", "", name)[:60]
    with _lock:
        _names[device] = (time.monotonic(), name)
    return name


def status() -> dict:
    device = reachable()
    if not device:
        return {"ready": False, "detail": "Your phone is not linked (plug it in by USB, or keep it on the home Wi-Fi)."}
    name = device_name(device)
    return {"ready": True, "device_name": name, "detail": f"{name or 'Your phone'} is linked; calls and texts leave from your own number."}


def _journal(kind: str, to: str, state: str) -> None:
    """What was done and to whom. Never the message text."""
    try:
        from api.config import STATE_DIR
        row = {"at": datetime.now(timezone.utc).isoformat(timespec="seconds"), "kind": kind, "to": to, "status": state}
        with _lock, open(STATE_DIR / _JOURNAL, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row) + "\n")
        os.chmod(STATE_DIR / _JOURNAL, 0o600)
    except Exception:
        pass


def history(limit: int = 20) -> list[dict]:
    try:
        from api.config import STATE_DIR
        lines = (STATE_DIR / _JOURNAL).read_text(encoding="utf-8").splitlines()[-max(1, min(limit, 50)):]
    except Exception:
        return []
    items = []
    for line in lines:
        try:
            row = json.loads(line)
            when = datetime.fromisoformat(row["at"])
            items.append({"kind": row["kind"], "direction": "outbound-handset", "from": "Your number (this phone)", "to": str(row["to"]),
                          "status": str(row["status"]), "date": format_datetime(when)})
        except Exception:
            continue
    return items


def _need_device() -> str:
    device = reachable()
    if not device:
        raise RuntimeError("your phone is not linked")
    _agent()._ready(device)          # wakes it; raises PermissionError when it is locked
    return device


def call(number: str) -> dict:
    device = _need_device()
    out = _run(["-s", device, "shell", "am", "start", "-a", "android.intent.action.CALL", "-d", "tel:" + number])
    if _REFUSED.search(out or ""):
        _run(["-s", device, "shell", "am", "start", "-a", "android.intent.action.DIAL", "-d", "tel:" + number])
        _agent()._signal(device, want_open=True)
        _journal("call", number, "ready_to_dial")
        return {"ok": True, "line": "rick", "transport": "handset", "status": "ready_to_dial",
                "detail": f"{number} is on your phone's dialer. Press the call button on the phone."}
    _agent()._signal(device, want_open=True)
    _journal("call", number, "dialing")
    return {"ok": True, "line": "rick", "transport": "handset", "status": "dialing",
            "detail": f"Your phone is calling {number} from your own number."}


def text(number: str, body: str) -> dict:
    if not body or len(body) > 1600 or re.search(r"[\x00-\x08\x0b-\x1f\x7f]", body):
        raise ValueError("message body must be 1 to 1600 ordinary characters")
    device = _need_device()
    agent = _agent()
    quoted = "'" + body.replace("'", "'\\''") + "'"
    out = _run(["-s", device, "shell", "am", "start", "-a", "android.intent.action.SENDTO", "-d", "sms:" + number, "--es", "sms_body", quoted])
    if _REFUSED.search(out or ""):
        raise RuntimeError("the phone would not open its Messages app")
    probe = re.sub(r"\s+", " ", body).strip()[:24].casefold()
    send, drafted = None, False
    for _ in range(6):                      # the composer needs a moment to draw
        time.sleep(0.7)
        rows = agent._nodes(device)
        drafted = any(probe and probe in re.sub(r"\s+", " ", r["label"]).casefold() for r in rows)
        send = next((r for r in rows if r["clickable"] and _SEND.match(r["label"].strip())), None)
        if drafted and send:
            break
    if not (drafted and send):
        agent._signal(device, want_open=True)
        raise RuntimeError("the draft did not appear in Messages; nothing was sent. The Visual Phone shows where it stopped")
    # From the tap onward the text may already have left. A failure here is reported as uncertain,
    # never raised: raising would let the caller try a second route and send the text twice.
    try:
        _run(["-s", device, "shell", "input", "tap", str(send["x"]), str(send["y"])])
        time.sleep(1.2)
        still = any(r["editable"] and probe in re.sub(r"\s+", " ", r["label"]).casefold() for r in agent._nodes(device))
    except Exception:
        still = True
    try:
        agent._signal(device, want_open=True)
    except Exception:
        pass
    state = "uncertain" if still else "sent"
    _journal("sms", number, state)
    if still:
        return {"ok": False, "line": "rick", "transport": "handset", "status": "uncertain",
                "detail": "Send was pressed but the text is still in the box. Check the phone before trying again."}
    return {"ok": True, "line": "rick", "transport": "handset", "status": "sent",
            "detail": f"Text sent to {number} from your own number, through your phone."}
