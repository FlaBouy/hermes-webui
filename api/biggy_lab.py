"""Biggy TOOLS > LAB: status of lab equipment (2026-12-01).

GET /api/biggy/lab/status -> {"scope": {...}, "pi5": {...}, "printer": {...}}

Scope: the TOMLOV coin scope is wired to TD (ThunderDome) and run by SharpCap there. This module asks TD over
SSH (host alias "td" in ~/.ssh/config) whether the scope's USB device is present and SharpCap is running.
The answer is cached for 30 s so repeated clicks do not open repeated SSH sessions.

Pi 5: the robotics-lab Raspberry Pi 5 (hostname pi5, 192.168.0.126, 2026-12-02). Asked over SSH (flabouy, key
login) for OS release, uptime and load; cached 30 s.

Printer (VULCAN, 2026-12-14): VulcanPrint (OctoPrint) on the GMKtec K8 Plus, host k8-print, Wi-Fi 192.168.0.127:5000.
Asked over HTTP whether its server answers; cached 30 s. JETSON left the LAB menu (Rick 2026-12-14 10:06).

Read-only. Nothing here changes TD, the scope, SharpCap, the Pi 5 or the printer.
"""
import base64
import re
import subprocess
import threading
import time

TD_SSH_HOST = "td"
SCOPE_SSH_HOST = "porch critter@192.168.0.220"   # Rick 2026-12-16: the microscope moved to Tesla (back bench)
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
                 SCOPE_SSH_HOST, "powershell -NoProfile -NonInteractive -EncodedCommand " + enc],
                capture_output=True, text=True, timeout=25)
        m = re.search(r"SCOPE=(\d) SHARPCAP=(\d)", r.stdout or "")
    except Exception:
        m = None
    if not m:
        return {"state": "td_unreachable", "label": "TESLA ?", "detail": "Tesla did not answer"}
    scope, app = m.group(1) == "1", m.group(2) == "1"
    if scope and app:
        return {"state": "ready", "label": "READY", "detail": "Scope on Tesla, SharpCap running"}
    if scope:
        return {"state": "app_off", "label": "APP OFF", "detail": "Scope on Tesla, SharpCap not running"}
    return {"state": "not_seen", "label": "NOT SEEN", "detail": "No scope on Tesla's USB"}


def scope_status(now=None, probe=_probe_scope, fresh=False):
    now = time.time() if now is None else now
    with _lock:
        if not fresh and _cache["value"] is not None and now - _cache["at"] < CACHE_S:   # review 102: fresh skips the cache
            return dict(_cache["value"], checked_at=_cache["at"])
    value = probe()
    with _lock:
        _cache.update(at=now, value=value)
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


PRINTER_URL = "http://192.168.0.127:5000"
_prcache = {"at": 0.0, "value": None}


def _probe_printer(open_url=None):
    import urllib.request
    opener = open_url or urllib.request.build_opener(urllib.request.ProxyHandler({})).open
    try:
        with opener(PRINTER_URL + "/", timeout=3) as reply:
            ok = 200 <= getattr(reply, "status", 200) < 400
    except Exception:
        ok = False
    if not ok:
        return {"state": "offline", "label": "OFFLINE", "detail": "VulcanPrint on k8-print (192.168.0.127) did not answer"}
    return {"state": "online", "label": "ONLINE", "detail": "VulcanPrint on k8-print · 192.168.0.127 · Wi-Fi"}


def printer_status(now=None, probe=_probe_printer):
    now = time.time() if now is None else now
    with _lock:
        if _prcache["value"] is not None and now - _prcache["at"] < CACHE_S:
            return dict(_prcache["value"], checked_at=_prcache["at"])
    value = probe()
    with _lock:
        _prcache.update(at=now, value=value)
    return dict(value, checked_at=now)


# INSTRUMENTS lamps (Rick 2026-12-15 04:16: the buttons show each instrument's powered state).
_icache = {}


def _cached(key, probe, now=None):
    now = time.time() if now is None else now
    with _lock:
        c = _icache.get(key)
        if c and now - c[0] < CACHE_S:
            return dict(c[1], checked_at=c[0])
    value = probe()
    with _lock:
        _icache[key] = (now, value)
    return dict(value, checked_at=now)


def _probe_oscilloscope():
    """The SDS814X HD answers SCPI on the bench LAN while it is powered (asleep included)."""
    from api import bench_scope
    st = bench_scope.status()
    if st.get("online"):
        return {"state": "online", "label": "ON", "detail": "SDS814X HD · %s · %s" % (st.get("host") or "?", st.get("idn") or "")}
    return {"state": "offline", "label": "OFF", "detail": "SDS814X HD did not answer at SDS814XHD.local (powered off or off the network)"}


SIGGEN_USB_ID = "VID_6656&PID_0834"   # UNI-T UTG900E as Windows sees it on TD's USB hub
_SIGGEN_PS = (
    "$d=@(Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -like '*%s*' });"
    "'SIG=' + [int]($d.Count -gt 0) + ' OK=' + [int](@($d | Where-Object { $_.Status -eq 'OK' }).Count -gt 0)" % SIGGEN_USB_ID)


def _probe_siggen(run=subprocess.run):
    enc = base64.b64encode(_SIGGEN_PS.encode("utf-16-le")).decode()
    try:
        r = run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR",
                 TD_SSH_HOST, "powershell -NoProfile -NonInteractive -EncodedCommand " + enc],
                capture_output=True, text=True, timeout=25)
        m = re.search(r"SIG=(\d) OK=(\d)", r.stdout or "")
    except Exception:
        m = None
    if not m:
        return {"state": "td_unreachable", "label": "TD ?", "detail": "TD did not answer"}
    if m.group(1) != "1":
        return {"state": "offline", "label": "OFF", "detail": "UTG962E not seen on TD's USB (powered off or unplugged)"}
    if m.group(2) != "1":
        return {"state": "app_off", "label": "NO DRIVER", "detail": "UTG962E powered on TD's USB; its USB driver is not installed yet"}
    return {"state": "online", "label": "ON", "detail": "UTG962E powered on TD's USB"}


def _probe_power_supply():
    return {"state": "not_seen", "label": "NOT LINKED", "detail": "No link to the bench power supply yet"}


def instrument_status():
    return {"oscilloscope": _cached("oscilloscope", _probe_oscilloscope),
            "signal_generator": _cached("signal_generator", _probe_siggen),
            "power_supply": _cached("power_supply", _probe_power_supply)}


BEELINK_IP = "192.168.0.220"   # Rick 2026-12-16: back-bench Beelink SER (Windows, headless; microscope and bench devices)


def _probe_beelink():
    """Up when its Remote Desktop port answers (Windows drops ping); SSH noted when it is turned on."""
    import socket

    def port(p):
        try:
            with socket.create_connection((BEELINK_IP, p), timeout=2):
                return True
        except OSError:
            return False
    if not port(3389):
        return {"state": "offline", "label": "OFFLINE", "detail": "Tesla %s did not answer" % BEELINK_IP}
    return {"state": "online", "label": "ONLINE",
            "detail": "Tesla %s · Windows · Remote Desktop%s" % (BEELINK_IP, " + SSH" if port(22) else "")}


def open_microscope(run=subprocess.run):
    """INSTRUMENTS > MICROSCOPE (Rick 2026-12-16): start SharpCap on Tesla's signed-in Porch Critter desktop.
    Runs Tesla's BiggySharpCap task (interactive, no stored password; it starts SharpCap only if it is not running)."""
    try:
        r = run(["/usr/bin/ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=6", "-o", "LogLevel=ERROR",
                 SCOPE_SSH_HOST, "schtasks /run /tn BiggySharpCap"], capture_output=True, text=True, timeout=20)
        ok = r.returncode == 0 and "SUCCESS" in (r.stdout or "")
    except Exception:
        ok = False
    with _lock:
        _cache.update(at=0.0, value=None)   # next status read asks Tesla again
    if ok:
        return {"ok": True, "detail": "SharpCap starting on Tesla"}
    return {"ok": False, "detail": "Tesla did not start SharpCap"}


def handle_post(handler, parsed, respond):
    if parsed.path != "/api/biggy/lab/microscope/open":
        return False
    respond(handler, open_microscope())
    return True


def handle(handler, parsed, respond):
    if parsed.path != "/api/biggy/lab/status":
        return False
    fresh = "fresh=1" in (getattr(parsed, "query", "") or "")   # review 102: the qualification runner asks for a new reading
    respond(handler, {"scope": scope_status(fresh=fresh), "pi5": pi5_status(), "printer": printer_status(),
                      "tesla": _cached("tesla", _probe_beelink), **instrument_status()})
    return True
