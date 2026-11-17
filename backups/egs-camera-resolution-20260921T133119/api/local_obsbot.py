"""Smedley-local OBSBOT USB capture.

Health uses system_profiler only and does not open the camera.
Authorized snapshot requests start a bounded ffmpeg AVFoundation session
and release it after the last viewer lease goes idle.
ThunderDome / C920 is not a fallback.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

PREFERRED_LABELS = (
    "OBSBOT Meet Flip StreamCamera",
    "OBSBOT Meet Flip",
    "OBSBOT",
)
UNIQUE_ID_HINT = "0x1100003564ff06"
SOURCE_HOST = "smedley"
SOURCE_DEVICE = "OBSBOT Meet Flip StreamCamera"
ASSOCIATION_LABEL = (
    "Smedley · OBSBOT Meet Flip StreamCamera (local USB AVFoundation)"
)
PRIVACY_NOTE = (
    "Raw transport is Smedley-local USB only. "
    "Virtual background affects display/output only, not the camera device."
)
FFMPEG_START_TIMEOUT_SEC = 20.0
FFMPEG_GRAB_TIMEOUT_SEC = 8.0
FFMPEG_LIST_TIMEOUT_SEC = 5.0
PROFILER_TIMEOUT_SEC = 5.0
IDLE_RELEASE_SEC = 10.0
MAX_JPEG_BYTES = 1_200_000
TARGET_WIDTH = 1920
TARGET_HEIGHT = 1080

_FFMPEG_VIDEO = re.compile(r"\[(\d+)\]\s+(.+)$")

_lock = threading.RLock()
_probe_cache: dict[str, Any] | None = None
_probe_cache_at = 0.0
_capture_override: Callable[[], bytes] | None = None
_proc: subprocess.Popen[bytes] | None = None
_reader: threading.Thread | None = None
_latest_jpeg = b""
_latest_at = 0.0
_session_error = ""
_last_use_at = 0.0
_stop_reader = threading.Event()
_first_frame = threading.Event()


@dataclass(frozen=True)
class ObsbotDevice:
    present: bool
    name: str
    unique_id: str = ""
    ffmpeg_index: int | None = None
    notes: str = ""


def reset_for_tests() -> None:
    global _probe_cache, _probe_cache_at, _capture_override
    stop_capture(join=True)
    with _lock:
        _probe_cache = None
        _probe_cache_at = 0.0
        _capture_override = None


def configure_for_tests(*, capture: Callable[[], bytes] | None = None) -> None:
    global _capture_override
    _capture_override = capture


def camera_active() -> bool:
    with _lock:
        return _proc is not None and _proc.poll() is None


def parse_system_profiler_text(text: str) -> ObsbotDevice:
    name = ""
    unique_id = ""
    current = ""
    for raw in (text or "").splitlines():
        if raw.startswith("    ") and raw.endswith(":") and not raw.startswith("      "):
            current = raw.strip()[:-1]
            continue
        if "Unique ID:" in raw and current:
            uid = raw.split("Unique ID:", 1)[1].strip()
            if _name_matches(current):
                name = current
                unique_id = uid
                break
            if uid == UNIQUE_ID_HINT:
                name = current
                unique_id = uid
                break
    if not name:
        for label in PREFERRED_LABELS:
            if label.lower() in (text or "").lower():
                name = PREFERRED_LABELS[0]
                break
    return ObsbotDevice(present=bool(name), name=name, unique_id=unique_id)


def _name_matches(label: str) -> bool:
    low = (label or "").strip().lower()
    return any(pref.lower() in low for pref in PREFERRED_LABELS)


def _ffmpeg_bin() -> str:
    explicit = os.environ.get("HERMES_OBSBOT_FFMPEG", "").strip()
    if explicit:
        return explicit
    found = shutil.which("ffmpeg")
    return found or "/opt/homebrew/bin/ffmpeg"


def _run_profiler() -> str:
    try:
        out = subprocess.run(
            ["system_profiler", "SPCameraDataType"],
            capture_output=True,
            text=True,
            timeout=PROFILER_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"__probe_error__:{exc}"
    return out.stdout or ""


def _run_ffmpeg_list() -> str:
    ffmpeg = _ffmpeg_bin()
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-f", "avfoundation", "-list_devices", "true", "-i", ""],
            capture_output=True,
            text=True,
            timeout=FFMPEG_LIST_TIMEOUT_SEC,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return (out.stderr or "") + "\n" + (out.stdout or "")


def parse_ffmpeg_video_devices(text: str) -> list[tuple[int, str]]:
    devices: list[tuple[int, str]] = []
    in_video = False
    for raw in (text or "").splitlines():
        if "AVFoundation video devices" in raw:
            in_video = True
            continue
        if "AVFoundation audio devices" in raw:
            break
        if not in_video:
            continue
        match = _FFMPEG_VIDEO.search(raw)
        if not match:
            continue
        name = match.group(2).strip()
        if name.lower().startswith("capture screen"):
            continue
        devices.append((int(match.group(1)), name))
    return devices


def probe_device(*, cache_sec: float = 2.0, include_ffmpeg_index: bool = False) -> ObsbotDevice:
    global _probe_cache, _probe_cache_at
    now = time.monotonic()
    with _lock:
        if (
            _probe_cache is not None
            and now - _probe_cache_at < cache_sec
            and (not include_ffmpeg_index or _probe_cache.get("ffmpeg_index") is not None)
        ):
            return ObsbotDevice(**_probe_cache)
    raw = _run_profiler()
    if raw.startswith("__probe_error__:"):
        device = ObsbotDevice(present=False, name="", notes=raw.split(":", 1)[1])
    else:
        device = parse_system_profiler_text(raw)
    index = None
    if include_ffmpeg_index and device.present:
        listed = parse_ffmpeg_video_devices(_run_ffmpeg_list())
        for idx, name in listed:
            if _name_matches(name):
                index = idx
                if not device.name:
                    device = ObsbotDevice(
                        present=True,
                        name=name,
                        unique_id=device.unique_id,
                        ffmpeg_index=idx,
                    )
                break
        device = ObsbotDevice(
            present=device.present,
            name=device.name,
            unique_id=device.unique_id,
            ffmpeg_index=index,
            notes=device.notes,
        )
    payload = {
        "present": device.present,
        "name": device.name,
        "unique_id": device.unique_id,
        "ffmpeg_index": device.ffmpeg_index,
        "notes": device.notes,
    }
    with _lock:
        _probe_cache = payload
        _probe_cache_at = time.monotonic()
    return device


def health(*, cache_sec: float = 2.0) -> dict[str, Any]:
    device = probe_device(cache_sec=cache_sec, include_ffmpeg_index=False)
    return {
        "status": "ok" if device.present else "device_missing",
        "source": device.name or SOURCE_DEVICE,
        "camera_active": camera_active(),
        "tunnel_process_running": False,
        "host": SOURCE_HOST,
        "device": SOURCE_DEVICE,
        "association": ASSOCIATION_LABEL,
        "privacy_note": PRIVACY_NOTE,
        "unique_id": device.unique_id,
        "transport": "local_avfoundation",
        "native_idle_release_sec": IDLE_RELEASE_SEC,
        "present": device.present,
        "notes": device.notes,
    }


def _extract_jpeg(buf: bytes) -> tuple[bytes | None, bytes]:
    soi = buf.find(b"\xff\xd8")
    if soi < 0:
        return None, buf[-2:] if len(buf) > 2 else buf
    eoi = buf.find(b"\xff\xd9", soi + 2)
    if eoi < 0:
        return None, buf[soi:]
    return buf[soi : eoi + 2], buf[eoi + 2 :]


def _reader_loop(proc: subprocess.Popen[bytes]) -> None:
    global _latest_jpeg, _latest_at, _session_error
    leftover = b""
    try:
        assert proc.stdout is not None
        while not _stop_reader.is_set():
            chunk = proc.stdout.read(4096)
            if not chunk:
                break
            leftover += chunk
            while True:
                frame, leftover = _extract_jpeg(leftover)
                if not frame:
                    break
                if len(frame) > MAX_JPEG_BYTES:
                    continue
                with _lock:
                    _latest_jpeg = frame
                    _latest_at = time.monotonic()
                _first_frame.set()
            if len(leftover) > MAX_JPEG_BYTES * 2:
                leftover = leftover[-MAX_JPEG_BYTES:]
    except Exception as exc:  # noqa: BLE001
        with _lock:
            _session_error = str(exc)
    finally:
        code = proc.poll()
        if code not in (None, 0) and not _first_frame.is_set():
            err = b""
            if proc.stderr is not None:
                try:
                    err = proc.stderr.read() or b""
                except OSError:
                    err = b""
            with _lock:
                if not _session_error:
                    _session_error = (err.decode("utf-8", "replace") or f"ffmpeg_exit_{code}")[:240]


def _start_capture_unlocked(device: ObsbotDevice) -> None:
    global _proc, _reader, _latest_jpeg, _latest_at, _session_error
    stop_capture(join=True)
    _stop_reader.clear()
    _first_frame.clear()
    _latest_jpeg = b""
    _latest_at = 0.0
    _session_error = ""
    spec = f"{device.ffmpeg_index}:none" if device.ffmpeg_index is not None else f"{device.name}:none"
    cmd = [
        _ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "avfoundation",
        "-pixel_format",
        "uyvy422",
        "-framerate",
        "15",
        "-video_size",
        f"{TARGET_WIDTH}x{TARGET_HEIGHT}",
        "-i",
        spec,
        "-vf",
        f"scale={TARGET_WIDTH}:{TARGET_HEIGHT}",
        "-r",
        "5",
        "-f",
        "image2pipe",
        "-vcodec",
        "mjpeg",
        "-q:v",
        "5",
        "pipe:1",
    ]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        start_new_session=True,
    )
    thread = threading.Thread(target=_reader_loop, args=(proc,), name="obsbot-ffmpeg", daemon=True)
    _proc = proc
    _reader = thread
    thread.start()
    if not _first_frame.wait(FFMPEG_START_TIMEOUT_SEC):
        err = _session_error or "obsbot_open_timeout"
        stop_capture(join=True)
        raise RuntimeError(err)


def stop_capture(*, join: bool = False) -> None:
    global _proc, _reader, _latest_jpeg, _latest_at
    _stop_reader.set()
    proc = None
    thread = None
    with _lock:
        proc = _proc
        thread = _reader
        _proc = None
        _reader = None
        _latest_jpeg = b""
        _latest_at = 0.0
    if proc is not None:
        pid = proc.pid
        for stream in (proc.stdout, proc.stderr):
            try:
                if stream is not None:
                    stream.close()
            except OSError:
                pass
        try:
            os.killpg(os.getpgid(pid), 9)
        except OSError:
            try:
                os.kill(pid, 9)
            except OSError:
                pass
        try:
            proc.wait(timeout=3)
        except Exception:
            pass
    if join and thread is not None:
        thread.join(timeout=2)


def release_if_idle(*, idle_sec: float = IDLE_RELEASE_SEC) -> None:
    with _lock:
        if _proc is None:
            return
        if time.monotonic() - _last_use_at < idle_sec:
            return
    stop_capture(join=False)


def grab_jpeg() -> bytes:
    global _last_use_at
    if _capture_override is not None:
        data = _capture_override()
        if not data:
            raise RuntimeError("obsbot_capture_empty")
        return data
    device = probe_device(cache_sec=5.0, include_ffmpeg_index=True)
    if not device.present:
        raise RuntimeError("obsbot_missing")
    with _lock:
        running = _proc is not None and _proc.poll() is None
        fresh = bool(_latest_jpeg) and (time.monotonic() - _latest_at) < 1.0
        if running and fresh:
            _last_use_at = time.monotonic()
            return _latest_jpeg
    if not running:
        _start_capture_unlocked(device)
    deadline = time.monotonic() + FFMPEG_GRAB_TIMEOUT_SEC
    while time.monotonic() < deadline:
        with _lock:
            if _latest_jpeg:
                _last_use_at = time.monotonic()
                return _latest_jpeg
            err = _session_error
        if err:
            stop_capture(join=False)
            raise RuntimeError(err)
        time.sleep(0.05)
    stop_capture(join=False)
    raise RuntimeError("obsbot_frame_timeout")
