"""Bounded native MyRadar.app launch for owner localhost GUI (macOS only)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

from api.local_trust import classify_local_trust, host_allowed_for_anonymous_local, split_host_port

MYRADAR_APP_PATH = Path("/Applications/MyRadar.app")
_OPEN_BIN = Path("/usr/bin/open")
_LAUNCH_TIMEOUT_S = 5.0
_LOOPBACK_PEERS = frozenset({"127.0.0.1", "::1"})


def myradar_native_launch_allowed(handler) -> bool:
    """True only for direct loopback browser → same-host WebUI (no remote fleet launch)."""
    if sys.platform != "darwin":
        return False
    decision = classify_local_trust(handler)
    if not decision.get("trusted") or decision.get("reason") != "loopback":
        return False
    peer = str(decision.get("peer") or "")
    if peer not in _LOOPBACK_PEERS:
        return False
    host = split_host_port(str(getattr(handler, "headers", {}).get("Host") or ""))
    if host not in {"localhost", "127.0.0.1", "::1"}:
        return False
    return host_allowed_for_anonymous_local(str(getattr(handler, "headers", {}).get("Host") or ""))


def launch_installed_myradar_gui() -> dict[str, Any]:
    """Request activation of the installed MyRadar app (not physically verified)."""
    if sys.platform != "darwin":
        return {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": False,
            "status": "unsupported_platform",
            "physical_verified": False,
        }
    if not MYRADAR_APP_PATH.is_dir():
        return {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": False,
            "status": "app_not_found",
            "app_path": str(MYRADAR_APP_PATH),
            "physical_verified": False,
        }
    if not _OPEN_BIN.is_file():
        return {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": False,
            "status": "open_unavailable",
            "physical_verified": False,
        }
    try:
        subprocess.run(
            [str(_OPEN_BIN), "-a", str(MYRADAR_APP_PATH)],
            check=False,
            timeout=_LAUNCH_TIMEOUT_S,
            shell=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": False,
            "status": "launch_timeout",
            "physical_verified": False,
        }
    except OSError:
        return {
            "schema": "biggy.myradar_native_launch.v1",
            "ok": False,
            "status": "launch_failed",
            "physical_verified": False,
        }
    return {
        "schema": "biggy.myradar_native_launch.v1",
        "ok": True,
        "status": "launch_requested",
        "app_path": str(MYRADAR_APP_PATH),
        "physical_verified": False,
        "note": "Opens or focuses MyRadar in its saved window; launch is not verified server-side.",
    }
