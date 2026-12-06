"""Biggy TOOLS > LAB: status of lab equipment (2026-12-01).

GET /api/biggy/lab/status -> {"scope": {...}, "jetson": {...}, "pi5": {...}, "printer": {...}}

Scope: the TOMLOV coin scope is wired to TD (ThunderDome) and run by SharpCap there. This module asks TD over
SSH (host alias "td" in ~/.ssh/config) whether the scope's USB device is present and SharpCap is running.
The answer is cached for 30 s so repeated clicks do not open repeated SSH sessions.

Jetson: Orin Nano on Ethernet 192.168.0.39 (static) or Wi-Fi 192.168.0.90, via Smedley's ssh alias "jetson". Asked over SSH (flabouy,
key login) for L4T/CUDA, load and the address it was reached on; cached 30 s.

Pi 5: the robotics-lab Raspberry Pi 5 (hostname pi5, 192.168.0.126, 2026-12-02). Asked over SSH (flabouy, key
login) for OS release, uptime and load; cached 30 s.

Printer: the Ender's Pi 4 is not on the network yet; status says so until it is onboarded.

Read-only. Nothing here changes TD, the scope, SharpCap, the Jetson, the Pi 5 or the printer.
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


# 2026-12-05: "jetson" is Smedley's ~/.ssh/config alias; its ProxyCommand (~/bin/jetson-route) reaches the Jetson over
# Ethernet (192.168.0.39) or Wi-Fi, whichever answers. VIA reports the address the Jetson was reached on.
JETSON_SSH = "jetson"
_JETSON_CMD = ("printf 'L4T=%s CUDA=%s UP=%s LOAD=%s VIA=%s\\n' "
               "\"$(head -1 /etc/nv_tegra_release | sed -n 's/.*R\\([0-9]*\\).*REVISION: \\([0-9.]*\\).*/\\1.\\2/p')\" "
               "\"$(/usr/local/cuda/bin/nvcc --version 2>/dev/null | sed -n 's/.*release \\([0-9.]*\\).*/\\1/p')\" "
               "\"$(cut -d. -f1 /proc/uptime)\" \"$(cut -d' ' -f1 /proc/loadavg)\" "
               "\"$(echo $SSH_CONNECTION | cut -d' ' -f3)\"")
_jcache = {"at": 0.0, "value": None}


def _probe_jetson(run=subprocess.run):
    try:
        r = run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "LogLevel=ERROR",
                 JETSON_SSH, _JETSON_CMD], capture_output=True, text=True, timeout=15)
        m = re.search(r"L4T=(\S*) CUDA=(\S*) UP=(\d+) LOAD=(\S+)(?: VIA=(\S*))?", r.stdout or "")
    except Exception:
        m = None
    if not m:
        return {"state": "offline", "label": "OFFLINE", "detail": "Jetson did not answer on Ethernet or Wi-Fi"}
    l4t, cuda, up, load, via = m.groups()
    hours = int(up) // 3600
    return {"state": "online", "label": "ONLINE",
            "detail": "%s · L4T R%s · CUDA %s · up %dh · load %s" % (via or "jetson", l4t or "?", cuda or "?", hours, load)}


def jetson_status(now=None, probe=_probe_jetson):
    now = time.time() if now is None else now
    with _lock:
        if _jcache["value"] is not None and now - _jcache["at"] < CACHE_S:
            return dict(_jcache["value"], checked_at=_jcache["at"])
    value = probe()
    with _lock:
        _jcache.update(at=now, value=value)
    return dict(value, checked_at=now)



PI5_SSH = "flabouy@192.168.0.126"
_PI5_CMD = ("printf 'OS=%s UP=%s LOAD=%s\\n' "
            "\"$(. /etc/os-release; echo $VERSION_CODENAME)\" \"$(cut -d. -f1 /proc/uptime)\" \"$(cut -d' ' -f1 /proc/loadavg)\"")
_pcache = {"at": 0.0, "value": None}


def _probe_pi5(run=subprocess.run):
    try:
        r = run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=5", "-o", "LogLevel=ERROR",
                 PI5_SSH, _PI5_CMD], capture_output=True, text=True, timeout=15)
        m = re.search(r"OS=(\S*) UP=(\d+) LOAD=(\S+)", r.stdout or "")
    except Exception:
        m = None
    if not m:
        return {"state": "offline", "label": "OFFLINE", "detail": "Pi 5 192.168.0.126 did not answer"}
    release, up, load = m.groups()
    return {"state": "online", "label": "ONLINE",
            "detail": "pi5 192.168.0.126 · Raspberry Pi OS %s · up %dh · load %s" % (release or "?", int(up) // 3600, load)}


def pi5_status(now=None, probe=_probe_pi5):
    now = time.time() if now is None else now
    with _lock:
        if _pcache["value"] is not None and now - _pcache["at"] < CACHE_S:
            return dict(_pcache["value"], checked_at=_pcache["at"])
    value = probe()
    with _lock:
        _pcache.update(at=now, value=value)
    return dict(value, checked_at=now)


def printer_status():
    return {"state": "not_onboarded", "label": "NOT SET", "detail": "Ender Pi 4 not on the network yet"}


def handle(handler, parsed, respond):
    if parsed.path != "/api/biggy/lab/status":
        return False
    respond(handler, {"scope": scope_status(), "jetson": jetson_status(), "pi5": pi5_status(), "printer": printer_status()})
    return True
