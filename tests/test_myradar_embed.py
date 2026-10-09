"""MyRadar Gulf embed configuration (no secrets in tests)."""

from __future__ import annotations

import re
import os
import time as time_mod
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import unquote

import pytest

from api.biggy_myradar_embed import (
    build_myradar_gulf_iframe_url,
    compute_embed_time_window,
    embed_rejected_by_probe,
    format_layer_frame_time_utc,
    format_valid_time_local,
    myradar_embed_status,
    probe_myradar_embed_endpoint,
    probe_myradar_radar_frame,
    resolve_gulf_embed_layer,
)


def _mock_precip_layer(monkeypatch, layer: str = "2minMRMSPrecipRate", time_step: int = 120):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "test-key-not-real")
    monkeypatch.delenv("BIGGY_MYRADAR_EMBED_API_KEY_FILE", raising=False)
    monkeypatch.delenv("BIGGY_MYRADAR_EMBED_LAYER", raising=False)
    monkeypatch.setattr(
        "api.biggy_myradar_embed._fetch_layer_info",
        lambda name, key: {"time_step": time_step} if name == layer else None,
    )


def test_gulf_embed_url_omits_valid_time_by_default(monkeypatch):
    _mock_precip_layer(monkeypatch)
    url = build_myradar_gulf_iframe_url()
    assert url and url.startswith("https://embed.myradar.com/mapbuilder/map/?")
    assert "layer=2minMRMSPrecipRate" in url
    assert "validTime=" not in url
    assert "width=" not in url and "height=" not in url
    assert "initCenter=25.5%2C-89.0" in url or "initCenter=25.5,-89.0" in url
    assert "initZoom=5" in url
    assert "key=test-key-not-real" in url


def test_layer_frame_time_utc_matches_provider_getimgurls():
    epoch = int(datetime(2026, 10, 8, 19, 34, tzinfo=timezone.utc).timestamp())
    assert format_layer_frame_time_utc(epoch) == "20261008.1934"


def test_layer_frame_time_utc_independent_of_process_tz(monkeypatch):
    monkeypatch.setenv("TZ", "America/Chicago")
    if hasattr(time_mod, "tzset"):
        time_mod.tzset()
    epoch = int(datetime(2026, 10, 8, 19, 34, tzinfo=timezone.utc).timestamp())
    assert format_layer_frame_time_utc(epoch) == "20261008.1934"
    assert format_valid_time_local(epoch) != "20261008.1934"


def test_probe_frame_url_uses_utc_segment(monkeypatch):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "k")
    monkeypatch.setenv("TZ", "America/Chicago")
    if hasattr(time_mod, "tzset"):
        time_mod.tzset()
    epoch = int(datetime(2026, 10, 8, 19, 34, tzinfo=timezone.utc).timestamp())
    captured: dict[str, str] = {}

    class _Resp:
        status = 200

        def read(self, n):
            return b"\x89PNG\r\n\x1a\n" + (b"\x00" * 900)

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        @property
        def headers(self):
            return {"Content-Type": "image/png"}

    def _urlopen(req, timeout=0):
        captured["url"] = req.full_url
        return _Resp()

    monkeypatch.setattr("api.biggy_myradar_embed.urlopen", _urlopen)
    probe_myradar_radar_frame(
        "2minMRMSPrecipRate",
        "k",
        {"time_step": 120},
        frame_epoch=epoch,
    )
    assert "/20261008.1934/" in unquote(captured["url"])


def test_format_valid_time_local_uses_wall_clock(monkeypatch):
    class _FixedDatetime(datetime):
        @classmethod
        def fromtimestamp(cls, ts, tz=None):
            return cls(2026, 10, 8, 14, 36)

    monkeypatch.setattr("api.biggy_myradar_embed.datetime", _FixedDatetime)
    assert format_valid_time_local(1_700_000_000) == "20261008.1436"


def test_compute_embed_time_window_ends_in_past():
    window = compute_embed_time_window(
        120,
        num_images=12,
        processing_lag_seconds=600,
        now_epoch=1_000_000,
    )
    assert window["time_step"] == 120
    assert window["num_images"] == 12
    assert window["end_epoch"] < 1_000_000
    assert window["start_epoch"] == window["end_epoch"] - 11 * 120
    assert window["end_epoch"] % 120 == 0
    assert window["start_epoch"] % 120 == 0


def test_embed_key_loads_from_secret_file(monkeypatch, tmp_path):
    secret = tmp_path / "myradar.key"
    secret.write_text("file-sourced-key\n", encoding="utf-8")
    monkeypatch.delenv("BIGGY_MYRADAR_EMBED_API_KEY", raising=False)
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY_FILE", str(secret))
    monkeypatch.setattr(
        "api.biggy_myradar_embed._fetch_layer_info",
        lambda layer, key: {"time_step": 120} if layer == "2minMRMSPrecipRate" else None,
    )
    assert build_myradar_gulf_iframe_url().endswith("key=file-sourced-key")


def test_embed_status_without_key_is_honest():
    status = myradar_embed_status()
    assert status["embed_available"] is False
    assert status["embed_key_configured"] is False
    assert status["docs_url"] == "https://embed-docs.myradar.dev/"
    assert "time_control" in status


def test_resolve_layer_prefers_mrms_precip_not_hail(monkeypatch):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "k")

    def _info(layer, key):
        if layer == "2minMRMSPrecipRate":
            return {"time_step": 120}
        if layer == "1hrHailSwath":
            return {"time_step": 600}
        return None

    monkeypatch.setattr("api.biggy_myradar_embed._fetch_layer_info", _info)
    layer, info = resolve_gulf_embed_layer("k")
    assert layer == "2minMRMSPrecipRate"
    assert info["time_step"] == 120


def test_resolve_layer_falls_back_to_15min_mrms(monkeypatch):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "k")

    def _info(layer, key):
        if layer == "2minMRMSPrecipRate":
            return None
        if layer == "15minMRMSPrecipRate":
            return {"time_step": 900}
        return None

    monkeypatch.setattr("api.biggy_myradar_embed._fetch_layer_info", _info)
    layer, info = resolve_gulf_embed_layer("k")
    assert layer == "15minMRMSPrecipRate"


def test_probe_reports_time_control_without_secrets(monkeypatch):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "unit-test-key")
    monkeypatch.setattr(
        "api.biggy_myradar_embed.resolve_gulf_embed_layer",
        lambda key: ("2minMRMSPrecipRate", {"time_step": 120}),
    )
    monkeypatch.setattr(
        "api.biggy_myradar_embed.build_myradar_gulf_iframe_url",
        lambda **k: "https://embed.myradar.com/mapbuilder/map/?layer=2minMRMSPrecipRate",
    )
    monkeypatch.setattr(
        "api.biggy_myradar_embed.probe_myradar_radar_frame",
        lambda *a, **k: {
            "ok": True,
            "http_status": 200,
            "body_bytes": 8192,
            "image_like": True,
            "has_radar_content": True,
        },
    )

    class _Resp:
        status = 200

        def read(self, n):
            return b"<html><body>mapbuilder</body></html>"

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    monkeypatch.setattr("api.biggy_myradar_embed.urlopen", lambda *a, **k: _Resp())
    out = probe_myradar_embed_endpoint(layer="2minMRMSPrecipRate", layer_info={"time_step": 120})
    assert out["ok"] is True
    assert out["layer"] == "2minMRMSPrecipRate"
    assert out["time_control"]["end_epoch"] <= out["time_control"]["start_epoch"] + 11 * 120
    assert "unit-test-key" not in str(out)


def test_frame_probe_fails_on_403(monkeypatch):
    monkeypatch.setenv("BIGGY_MYRADAR_EMBED_API_KEY", "k")

    def _raise(*a, **k):
        exc = OSError("forbidden")
        exc.code = 403  # type: ignore[attr-defined]
        raise exc

    monkeypatch.setattr("api.biggy_myradar_embed.urlopen", _raise)
    out = probe_myradar_radar_frame(
        "2minMRMSPrecipRate",
        "k",
        {"time_step": 120},
        frame_epoch=1_000_000,
    )
    assert out["ok"] is False
    assert out["http_status"] == 403


def test_embed_rejected_by_probe_detects_invalid_key_and_403():
    assert embed_rejected_by_probe({"invalid_key": True}) is True
    assert embed_rejected_by_probe({"reason": "precip_layer_unavailable"}) is True
    assert embed_rejected_by_probe({"frame": {"http_status": 403}}) is True
    assert embed_rejected_by_probe({
        "ok": True,
        "layer": "2minMRMSPrecipRate",
        "frame": {"ok": True, "http_status": 200},
        "shell": {"ok": True},
    }) is False


def test_myradar_dialog_applies_local_valid_time(monkeypatch):
    js = (Path(__file__).resolve().parents[1] / "static" / "argus-myradar-dialog.js").read_text(
        encoding="utf-8",
    )
    assert "formatValidTimeLocal" in js
    assert "iframeUrlWithLocalValidTime" in js
    assert "Loading MyRadar Gulf radar" in js
    assert "Probe HTTP" not in js
    assert "allow-popups" not in js
    assert "timestamps are shown on the map" in js
    assert "embed_key_configured" in js
    assert "layoutMyradarPanel" in js
    assert "buildMyradarIframeSrc" in js
    assert "searchParams.set('height'" in js
    assert "EMBED_TIMEBAR_CHROME_PX = 32" in js
    assert "biggyMyradarRefreshBtn" in js
    assert "AUTO_REFRESH_MS = 2 * 60 * 1000" in js
    assert "invalidateDialogSession" in js
    assert "timelinessStatusText" in js
    assert "refreshInFlight" in js
    assert "console.log" not in js


@pytest.mark.integration
def test_live_myradar_probe_from_configured_secret():
    """Runs only when BIGGY_MYRADAR_EMBED_API_KEY_FILE points at a real secret on Smedley."""
    import os

    file_path = os.environ.get("BIGGY_MYRADAR_EMBED_API_KEY_FILE", "").strip()
    if not file_path or not Path(file_path).is_file():
        pytest.skip("no MyRadar secret file configured")
    probe = probe_myradar_embed_endpoint()
    assert probe.get("layer") in {"2minMRMSPrecipRate", "15minMRMSPrecipRate", None}
    tc = probe.get("time_control") or {}
    if tc:
        assert tc["end_epoch"] >= tc["start_epoch"]
