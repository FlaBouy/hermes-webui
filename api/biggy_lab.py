"""Biggy TOOLS > LAB: status of lab equipment (2026-12-01).

GET /api/biggy/lab/status -> {"scope": {...}, "printer": {...}}

Scope: the TOMLOV coin scope is wired to TD (ThunderDome) and run by SharpCap there. This module asks TD over
SSH (host alias "td" in ~/.ssh/config) whether the scope's USB device is present and SharpCap is running.
The answer is cached for 30 s so repeated clicks do not open repeated SSH sessions.

Printer: the Ender's Pi 4 is not on the network yet; status says so until it is onboarded.

Read-only. Nothing here changes TD, the scope, SharpCap or the printer.
"""
import base64
import re
import subprocess
import threading
import time

TD_SSH_HOST = "td"
SCOPE_USB_ID = "VID_0603&PID_8612"   # TOMLOV scope as Windows sees it ("USB Camera")
CACHE_S = 30

_SCOPE_PS = (
    "$d=@(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like '*%s*' -and $_.Status -eq 'OK' });"
    "$s=@(Get-Process SharpCap -ErrorAction SilentlyContinue);"
    "'SCOPE=' + [int]($d.Count -gt 0) + ' SHARPCAP=' + [int]($s.Count -gt 0)" % SCOPE_USB_ID)

_lock = threading.Lock()
_cache = {"at": 0.0, "value": None}


def _probe_scope(run=subprocess.run):
    enc = base64.b64encode(_SCOPE_PS.encode("utf-16-le")).decode()
    try:
        r = run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR",
                 TD_SSH_HOST, "powershell -NoProfile -NonInteractive -EncodedCommand " + enc],
                capture_output=True, text=True, timeout=25)
        m = re.search(r"SCOPE=(\d) SHARPCAP=(\d)", r.stdout or "")
    except Exception:
        m = None
    if not m:
        return {"state": "td_unreachable", "label": "TD ?", "detail": "TD did not answer"}
    scope, app = m.group(1) == "1", m.group(2) == "1"
    if scope and app:
        return {"state": "ready", "label": "READY", "detail": "Scope on TD, SharpCap running"}
    if scope:
        return {"state": "app_off", "label": "APP OFF", "detail": "Scope on TD, SharpCap not running"}
    return {"state": "not_seen", "label": "NOT SEEN", "detail": "No scope on TD's USB"}


def scope_status(now=None, probe=_probe_scope):
    now = time.time() if now is None else now
    with _lock:
        if _cache["value"] is not None and now - _cache["at"] < CACHE_S:
            return dict(_cache["value"], checked_at=_cache["at"])
    value = probe()
    with _lock:
        _cache.update(at=now, value=value)
    return dict(value, checked_at=now)


def printer_status():
    return {"state": "not_onboarded", "label": "NOT SET", "detail": "Ender Pi 4 not on the network yet"}


def handle(handler, parsed, respond):
    if parsed.path != "/api/biggy/lab/status":
        return False
    respond(handler, {"scope": scope_status(), "printer": printer_status()})
    return True
