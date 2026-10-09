"""MyRadar embed map URL (Gulf preset) — never log or persist API keys."""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit, urlunsplit, parse_qsl
from urllib.request import Request, urlopen

_GULF_CENTER = "25.5,-89.0"
_GULF_ZOOM = "5"
_EMBED_HOST = "https://embed.myradar.com"
_EMBED_BASE = f"{_EMBED_HOST}/mapbuilder/map/"
_KEY_FILE_ENV = "BIGGY_MYRADAR_EMBED_API_KEY_FILE"
_KEY_ENV = "BIGGY_MYRADAR_EMBED_API_KEY"
_LAYER_ENV = "BIGGY_MYRADAR_EMBED_LAYER"
_NUM_IMAGES_ENV = "BIGGY_MYRADAR_EMBED_NUM_IMAGES"
_LAG_ENV = "BIGGY_MYRADAR_EMBED_PROCESSING_LAG_SECONDS"
_DEFAULT_NUM_IMAGES = 12
_DEFAULT_PROCESSING_LAG_SECONDS = 600
# Official MapBuilder precipitation products (see embed MapBuilder bundle).
_PRECIP_LAYER_CANDIDATES = (
    "2minMRMSPrecipRate",
    "15minMRMSPrecipRate",
)
_INVALID_KEY_MARKERS = (
    "invalid key",
    "invalid api key",
    "api key is invalid",
    "unauthorized",
    "access denied",
)
_LAYER_INFO_CACHE: dict[str, tuple[float, dict[str, Any] | None]] = {}


def _read_key_file(path: str) -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _embed_api_key() -> str:
    direct = str(os.environ.get(_KEY_ENV) or "").strip()
    if direct:
        return direct
    file_path = str(os.environ.get(_KEY_FILE_ENV) or "").strip()
    if file_path:
        return _read_key_file(file_path)
    return ""


def _num_images() -> int:
    raw = str(os.environ.get(_NUM_IMAGES_ENV) or "").strip()
    try:
        value = int(raw) if raw else _DEFAULT_NUM_IMAGES
    except ValueError:
        value = _DEFAULT_NUM_IMAGES
    return max(1, min(value, 24))


def _processing_lag_seconds() -> int:
    raw = str(os.environ.get(_LAG_ENV) or "").strip()
    try:
        value = int(raw) if raw else _DEFAULT_PROCESSING_LAG_SECONDS
    except ValueError:
        value = _DEFAULT_PROCESSING_LAG_SECONDS
    return max(0, value)


def format_valid_time_local(epoch_seconds: int) -> str:
    """MapBuilder iframe validTime: local wall-clock YYYYMMDD.HHMM (matches embed P())."""
    dt = datetime.fromtimestamp(int(epoch_seconds))
    return dt.strftime("%Y%m%d.%H%M")


def format_layer_frame_time_utc(epoch_seconds: int) -> str:
    """Layer /layers/layer/ path segment: UTC YYYYMMDD.HHMM (matches getImgUrls toISOString)."""
    dt = datetime.fromtimestamp(int(epoch_seconds), tz=timezone.utc)
    return dt.strftime("%Y%m%d.%H%M")


def compute_embed_time_window(
    time_step: int,
    *,
    num_images: int | None = None,
    processing_lag_seconds: int | None = None,
    now_epoch: int | None = None,
) -> dict[str, int]:
    """
    Animation window ending near real present: end = now - lag (aligned), start backs off
    (num_images - 1) * time_step so the last frame is the latest past epoch.
    """
    step = max(1, int(time_step))
    n = max(1, int(num_images or _num_images()))
    lag = _processing_lag_seconds() if processing_lag_seconds is None else max(0, int(processing_lag_seconds))
    now = int(now_epoch if now_epoch is not None else time.time())
    end = now - lag
    end -= end % step
    start = end - (n - 1) * step
    start -= start % step
    return {
        "start_epoch": start,
        "end_epoch": end,
        "time_step": step,
        "num_images": n,
        "processing_lag_seconds": lag,
    }


def _fetch_layer_info(layer: str, key: str) -> dict[str, Any] | None:
    cache_key = f"{layer}|{len(key)}"
    cached = _LAYER_INFO_CACHE.get(cache_key)
    if cached and (time.monotonic() - cached[0]) < 300:
        return cached[1]
    url = f"{_EMBED_HOST}/layers/layerinfo/{quote(layer, safe='')}?userKey={quote(key, safe='')}"
    try:
        req = Request(
            url,
            method="GET",
            headers={
                "User-Agent": "Hermes-WebUI-MyRadar-Probe/1.0",
                "Accept": "application/json",
                "Referer": f"{_EMBED_HOST}/mapbuilder/",
            },
        )
        with urlopen(req, timeout=12) as resp:
            payload = resp.read(65536)
        data = __import__("json").loads(payload.decode("utf-8", errors="ignore"))
    except Exception:
        _LAYER_INFO_CACHE[cache_key] = (time.monotonic(), None)
        return None
    if not isinstance(data, dict):
        info = None
    elif isinstance(data.get("time_step"), (int, float)) and float(data["time_step"]) > 0:
        info = data
    else:
        info = None
    _LAYER_INFO_CACHE[cache_key] = (time.monotonic(), info)
    return info


def resolve_gulf_embed_layer(key: str) -> tuple[str | None, dict[str, Any] | None]:
    preferred = str(os.environ.get(_LAYER_ENV) or "").strip()
    allowed = frozenset(_PRECIP_LAYER_CANDIDATES)
    seen: set[str] = set()
    candidates: list[str] = []
    if preferred and preferred in allowed:
        candidates.append(preferred)
    candidates.extend(_PRECIP_LAYER_CANDIDATES)
    for layer in candidates:
        if not layer or layer in seen:
            continue
        seen.add(layer)
        info = _fetch_layer_info(layer, key)
        if info:
            return layer, info
    return None, None


def build_myradar_gulf_iframe_url(*, include_valid_time: bool = False, start_epoch: int | None = None) -> str | None:
    key = _embed_api_key()
    if not key:
        return None
    layer, layer_info = resolve_gulf_embed_layer(key)
    if not layer or not layer_info:
        return None
    time_step = int(layer_info.get("time_step") or 1)
    window = compute_embed_time_window(time_step)
    params: dict[str, str] = {
        "layer": layer,
        "layerAnimation": "image",
        "showTimebar": "true",
        "numImages": str(window["num_images"]),
        "initCenter": _GULF_CENTER,
        "initZoom": _GULF_ZOOM,
        "key": key,
    }
    if include_valid_time:
        epoch = int(start_epoch if start_epoch is not None else window["start_epoch"])
        params["validTime"] = format_valid_time_local(epoch)
    return f"{_EMBED_BASE}?{urlencode(params)}"


def embed_time_control(layer_info: dict[str, Any]) -> dict[str, int]:
    time_step = int(layer_info.get("time_step") or 1)
    return compute_embed_time_window(time_step)


def myradar_embed_status(handler=None, *, probe: bool = False) -> dict[str, Any]:
    """Whether an official MyRadar embed iframe can be configured (key in env/file only)."""
    key = _embed_api_key()
    layer, layer_info = resolve_gulf_embed_layer(key) if key else (None, None)
    native_launch_available = False
    if handler is not None:
        from api.biggy_myradar_native import myradar_native_launch_allowed

        native_launch_available = myradar_native_launch_allowed(handler)
    time_control = embed_time_control(layer_info) if layer_info else None
    payload: dict[str, Any] = {
        "schema": "biggy.myradar_embed.v1",
        "embed_key_configured": bool(key),
        "embed_available": bool(key and layer),
        "native_launch_available": native_launch_available,
        "provider": "myradar",
        "docs_url": "https://embed-docs.myradar.dev/",
        "embed_origin": _EMBED_HOST,
        "native_launch_path": "/api/biggy/pa/myradar-native-launch",
        "gulf_center": _GULF_CENTER,
        "gulf_zoom": _GULF_ZOOM,
        "layer": layer,
        "time_control": time_control,
        "valid_time_note": (
            "validTime must be browser-local YYYYMMDD.HHMM from time_control.start_epoch; "
            "the embed treats it as local wall clock, not UTC."
        ),
        "note": (
            "Gulf MyRadar uses official MRMS precipitation layers when the embed key allows them. "
            "If precipitation layers are unavailable, ARGUS falls back to NOAA NowCast in-GUI."
        ),
    }
    if probe and key and layer and layer_info:
        payload["provider_probe"] = probe_myradar_embed_endpoint(layer=layer, layer_info=layer_info)
    elif probe and key and not layer:
        payload["provider_probe"] = {"ok": False, "reason": "precip_layer_unavailable"}
    return payload


def _gulf_bounds() -> tuple[float, float, float, float]:
    # MapBuilder image URL order: NE.lat, SW.lng, SW.lat, NE.lng
    return 32.0, -100.0, 19.0, -78.0


def _png_has_radar_content(body: bytes) -> bool:
    if len(body) < 800 or body[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    sample = body[64:min(len(body), 12000)]
    if len(sample) < 400:
        return False
    return len(set(sample)) > 24


def probe_myradar_radar_frame(
    layer: str,
    key: str,
    layer_info: dict[str, Any],
    *,
    frame_epoch: int | None = None,
) -> dict[str, Any]:
    """Try one official layer image at the latest past frame epoch."""
    time_step = int(layer_info.get("time_step") or 0)
    if time_step <= 0:
        return {"ok": False, "reason": "missing_time_step"}
    window = compute_embed_time_window(time_step)
    epoch = int(frame_epoch if frame_epoch is not None else window["end_epoch"])
    frame_time = format_layer_frame_time_utc(epoch)
    north, west, south, east = _gulf_bounds()
    img_url = (
        f"{_EMBED_HOST}/layers/layer/{quote(layer, safe='')}/{frame_time}/"
        f"{north}/{west}/{south}/{east}/960/640?apply_color=1&userKey={quote(key, safe='')}"
    )
    try:
        req = Request(
            img_url,
            method="GET",
            headers={
                "User-Agent": "Hermes-WebUI-MyRadar-Probe/1.0",
                "Accept": "image/*,*/*",
                "Referer": f"{_EMBED_HOST}/mapbuilder/",
            },
        )
        with urlopen(req, timeout=15) as resp:
            status = int(getattr(resp, "status", 0) or 0)
            body = resp.read(262144)
            content_type = str(resp.headers.get("Content-Type") or "")
    except Exception as exc:
        code = int(getattr(exc, "code", 0) or 0)
        return {
            "ok": False,
            "reason": "frame_fetch_failed",
            "error_type": type(exc).__name__,
            "http_status": code,
        }
    image_like = "image" in content_type.lower() or body[:4] in (b"\x89PNG", b"GIF8", b"\xff\xd8\xff")
    has_content = _png_has_radar_content(body) if image_like else False
    return {
        "ok": status == 200 and has_content,
        "http_status": status,
        "body_bytes": len(body),
        "content_type": content_type.split(";")[0] if content_type else "",
        "image_like": image_like,
        "has_radar_content": has_content,
        "frame_epoch": epoch,
        "frame_time_utc": frame_time,
    }


def probe_myradar_embed_endpoint(
    timeout: float = 10.0,
    *,
    layer: str | None = None,
    layer_info: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Bounded checks against official MyRadar endpoints only; never returns key or iframe URL."""
    key = _embed_api_key()
    if not key:
        return {"ok": False, "reason": "no_key"}
    if not layer or not layer_info:
        layer, layer_info = resolve_gulf_embed_layer(key)
    if not layer or not layer_info:
        return {"ok": False, "reason": "precip_layer_unavailable"}
    window = compute_embed_time_window(int(layer_info.get("time_step") or 1))
    shell: dict[str, Any] = {"ok": False}
    url = build_myradar_gulf_iframe_url(include_valid_time=True, start_epoch=window["start_epoch"])
    if url:
        try:
            req = Request(
                url,
                method="GET",
                headers={
                    "User-Agent": "Hermes-WebUI-MyRadar-Probe/1.0",
                    "Accept": "text/html,*/*",
                    "Referer": f"{_EMBED_HOST}/mapbuilder/",
                },
            )
            with urlopen(req, timeout=timeout) as resp:
                status = int(getattr(resp, "status", 0) or 0)
                body = resp.read(131072)
            text = body.decode("utf-8", errors="ignore")
            lowered = text.lower()
            invalid_key = any(marker in lowered for marker in _INVALID_KEY_MARKERS)
            shell = {
                "ok": status == 200 and not invalid_key,
                "http_status": status,
                "invalid_key": invalid_key,
            }
        except Exception as exc:
            shell = {
                "ok": False,
                "reason": "shell_fetch_failed",
                "error_type": type(exc).__name__,
                "http_status": int(getattr(exc, "code", 0) or 0),
            }
    frame = probe_myradar_radar_frame(layer, key, layer_info, frame_epoch=window["end_epoch"])
    ok = bool(shell.get("ok")) and bool(frame.get("ok"))
    return {
        "ok": ok,
        "layer": layer,
        "time_step": int(layer_info.get("time_step") or 0),
        "time_control": window,
        "shell": shell,
        "frame": frame,
        "invalid_key": bool(shell.get("invalid_key")),
    }


def embed_rejected_by_probe(probe: dict[str, Any] | None) -> bool:
    if not probe or not isinstance(probe, dict):
        return False
    if probe.get("invalid_key"):
        return True
    reason = str(probe.get("reason") or "")
    if reason in {"precip_layer_unavailable", "no_key"}:
        return True
    if probe.get("ok") is True:
        return False
    frame = probe.get("frame") if isinstance(probe.get("frame"), dict) else {}
    if int(frame.get("http_status") or 0) in (401, 403):
        return True
    shell = probe.get("shell") if isinstance(probe.get("shell"), dict) else {}
    if shell.get("invalid_key"):
        return True
    if int(shell.get("http_status") or 0) in (401, 403):
        return True
    return reason in {"precip_layer_unavailable", "frame_fetch_failed", "missing_time_step"}


def strip_valid_time_from_iframe_url(url: str) -> str:
    """Remove validTime so the browser can apply local wall-clock formatting."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "validTime"]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))
