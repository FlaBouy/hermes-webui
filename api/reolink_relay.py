"""Reolink cameras through the local go2rtc relay (ai.biggy.reolink-relay, 127.0.0.1:1984).

Owner-approved 2026-11-23. The relay holds the hub login (from API Keys) in its private config; this module
only knows the relay's local API token. Nothing here returns or logs a credential.

GET /api/reolink/status            cameras, channels, relay up/down (no secrets)
GET /api/reolink/<cam>.mp4         live fragmented MP4 (sub stream); <cam>-hd.mp4 for the main stream
GET /api/reolink/<cam>.jpg         one still frame
<cam> is driveway or backyard. A camera wakes (battery) only while a stream or still is being pulled.
"""
import base64
import http.client
import json
import re
from pathlib import Path

RELAY = ("127.0.0.1", 1984)
PRIVATE = Path.home() / ".local/share/biggy-reolink/private"
CAMERAS = {
    "driveway": {"id": "camera-driveway", "label": "Driveway", "channel": 1, "coverage": "Front driveway"},
    "backyard": {"id": "camera-back-yard", "label": "Backyard", "channel": 2, "coverage": "Backyard pool area"},
}
HUB = {"id": "net-reolink-hub", "label": "Office Hub", "model": "Reolink Home Hub Pro", "address": "192.168.0.70",
       "login": "https://192.168.0.70/"}
_PATH = re.compile(r"^/api/reolink/(driveway|backyard)(-hd)?\.(mp4|jpg)$")


def _auth() -> str:
    tok = (PRIVATE / "api.txt").read_text().strip()
    return "Basic " + base64.b64encode(f"biggy:{tok}".encode()).decode()


def relay_up() -> bool:
    try:
        c = http.client.HTTPConnection(*RELAY, timeout=2)
        c.request("GET", "/api", headers={"Authorization": _auth()})
        r = c.getresponse(); r.read(); c.close()
        return r.status < 500
    except Exception:
        return False


def status() -> dict:
    return {"hub": HUB, "cameras": [{"key": k, **v} for k, v in CAMERAS.items()], "relay": "up" if relay_up() else "down",
            "note": "Battery cameras wake only while a view or still is open."}


def resolve(text: str) -> list[dict]:
    """Cameras matching free text (name, coverage, place words). Empty text -> all cameras."""
    t = (text or "").lower()
    words = set(re.findall(r"[a-z]+", t))
    out = []
    for key, cam in CAMERAS.items():
        names = {key, cam["label"].lower()} | set(cam["coverage"].lower().split())
        if key == "backyard":
            names |= {"back", "yard", "pool", "patio", "backyard"}
        if key == "driveway":
            names |= {"drive", "driveway", "front", "street", "trucks", "truck", "car", "cars"}
        if not words or words & names:
            out.append({"key": key, **cam})
    return out


def _send_json(handler, code, obj):
    data = json.dumps(obj).encode()
    handler.send_response(code)
    handler.send_header("Content-Type", "application/json")
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Length", str(len(data)))
    handler.end_headers()
    handler.wfile.write(data)
    return True


def handle(handler, parsed, method="GET") -> bool:
    if method != "GET":
        return False
    if parsed.path == "/api/reolink/status":
        return _send_json(handler, 200, status())
    m = _PATH.match(parsed.path)
    if not m:
        return False
    cam, hd, kind = m.group(1), m.group(2), m.group(3)
    src = cam + ("_hd" if hd else "")
    path = f"/api/stream.mp4?src={src}" if kind == "mp4" else f"/api/frame.jpeg?src={src}"
    try:
        c = http.client.HTTPConnection(*RELAY, timeout=40)
        c.request("GET", path, headers={"Authorization": _auth()})
        r = c.getresponse()
    except Exception:
        return _send_json(handler, 502, {"error": "Camera relay is not running on Smedley."})
    if r.status != 200:
        r.read(); c.close()
        return _send_json(handler, 502, {"error": f"Camera relay could not reach {CAMERAS[cam]['label']} (relay status {r.status})."})
    handler.send_response(200)
    handler.send_header("Content-Type", "video/mp4" if kind == "mp4" else "image/jpeg")
    handler.send_header("Cache-Control", "no-store")
    if kind == "jpg":
        data = r.read(); c.close()
        handler.send_header("Content-Length", str(len(data)))
        handler.end_headers(); handler.wfile.write(data)
        return True
    handler.send_header("Connection", "close")
    handler.end_headers()
    try:
        while True:
            chunk = r.read1(65536) if hasattr(r, "read1") else r.read(65536)
            if not chunk:
                break
            handler.wfile.write(chunk)
            handler.wfile.flush()
    except (BrokenPipeError, ConnectionResetError, OSError):
        pass                                  # viewer closed: stop pulling so the camera can sleep
    finally:
        c.close()
        try:
            handler.close_connection = True
        except Exception:
            pass
    return True
