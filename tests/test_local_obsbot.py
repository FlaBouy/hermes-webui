"""Smedley OBSBOT local source — probe/health never open the camera."""

from __future__ import annotations

import io

from api import local_obsbot
from api import td_camera_relay as relay


def _tiny_jpeg(w: int = 64, h: int = 48) -> bytes:
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (w, h), (20, 40, 60)).save(buf, format="JPEG", quality=80)
    return buf.getvalue()


PROFILER = """
Camera:

    OBSBOT Meet Flip StreamCamera:

      Model ID: UVC Camera VendorID_13668 ProductID_65286
      Unique ID: 0x1100003564ff06
"""

FFMPEG_LIST = """
[AVFoundation indev @ 0x1] AVFoundation video devices:
[AVFoundation indev @ 0x1] [0] OBSBOT Meet Flip StreamCamera
[AVFoundation indev @ 0x1] [1] Capture screen 0
[AVFoundation indev @ 0x1] AVFoundation audio devices:
[AVFoundation indev @ 0x1] [0] OBSBOT Meet Flip Microphone
"""


def test_parse_profiler_prefers_obsbot_name_and_unique_id():
    device = local_obsbot.parse_system_profiler_text(PROFILER)
    assert device.present is True
    assert device.name == "OBSBOT Meet Flip StreamCamera"
    assert device.unique_id == "0x1100003564ff06"


def test_parse_ffmpeg_skips_screen_capture():
    listed = local_obsbot.parse_ffmpeg_video_devices(FFMPEG_LIST)
    assert listed == [(0, "OBSBOT Meet Flip StreamCamera")]


def test_health_does_not_start_capture(monkeypatch):
    local_obsbot.reset_for_tests()
    calls = {"profiler": 0, "ffmpeg": 0}

    def fake_profiler():
        calls["profiler"] += 1
        return PROFILER

    def boom(*_a, **_k):
        calls["ffmpeg"] += 1
        raise AssertionError("ffmpeg must not run during health")

    monkeypatch.setattr(local_obsbot, "_run_profiler", fake_profiler)
    monkeypatch.setattr(local_obsbot, "_run_ffmpeg_list", boom)
    monkeypatch.setattr(local_obsbot, "grab_jpeg", boom)
    out = local_obsbot.health(cache_sec=0)
    assert out["present"] is True
    assert out["camera_active"] is False
    assert out["source"] == "OBSBOT Meet Flip StreamCamera"
    assert out["host"] == "smedley"
    assert out["tunnel_process_running"] is False
    assert calls == {"profiler": 1, "ffmpeg": 0}


def test_relay_local_snapshot_uses_capture_override_not_c920():
    frame = _tiny_jpeg(160, 120)
    relay.reset_for_tests()
    relay.configure_for_tests(capture=lambda: frame)
    owner = relay.owner_key_from_session_cookie("obsbot-local")
    lease = relay.start_view(owner)
    data, headers = relay.fetch_snapshot_for_viewer(owner, lease["lease_id"])
    assert data.startswith(b"\xff\xd8")
    assert headers["X-TD-Camera-Device"] == "OBSBOT Meet Flip StreamCamera"
    assert headers["X-TD-Camera-Host"] == "smedley"
    assert headers["X-TD-Camera-Backend"] == "local_obsbot"
    health = relay.fetch_health(cache_sec=0)
    assert health["device"] == "OBSBOT Meet Flip StreamCamera"
    assert health["transport"] == "local_avfoundation"
    relay.reset_for_tests()


def test_missing_device_does_not_fall_back_to_c920(monkeypatch):
    relay.reset_for_tests()
    local_obsbot.reset_for_tests()
    monkeypatch.setattr(
        local_obsbot,
        "probe_device",
        lambda **_k: local_obsbot.ObsbotDevice(present=False, name=""),
    )
    owner = relay.owner_key_from_session_cookie("missing")
    lease = relay.start_view(owner)
    try:
        relay.fetch_snapshot_for_viewer(owner, lease["lease_id"])
        raise AssertionError("missing OBSBOT must not yield a frame")
    except relay.RelayError as exc:
        assert exc.code == "camera_unavailable"
        assert exc.status == 503
    relay.reset_for_tests()
