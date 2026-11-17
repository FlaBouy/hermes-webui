#!/usr/bin/env python3
"""Read-only: prove get_session resolves routine SID under cron-like env (no collect)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env
from _prime_webui_path import prime as _prime_webui_path

DEFAULT_ROUTINE_SID = "c78982624e4d"


def main() -> int:
    webui = _prime_webui_path(__file__)
    os.chdir(webui)
    if str(webui) not in sys.path:
        sys.path.insert(0, str(webui))
    if not os.environ.get("HERMES_WEBUI_DEFAULT_WORKSPACE", "").strip():
        default_ws = webui / "workspace"
        if default_ws.is_dir():
            os.environ["HERMES_WEBUI_DEFAULT_WORKSPACE"] = str(default_ws.resolve())

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--hermes-home",
        default=os.environ.get("HERMES_HOME", ""),
        help="Profile home (default: HERMES_HOME)",
    )
    parser.add_argument(
        "--session-id",
        default=DEFAULT_ROUTINE_SID,
        help=f"Routine session id (default: {DEFAULT_ROUTINE_SID})",
    )
    args = parser.parse_args()
    if not args.hermes_home.strip():
        print("verify_daily_brief_session_lookup: --hermes-home required", file=sys.stderr)
        return 2

    os.environ["HERMES_HOME"] = str(Path(args.hermes_home).expanduser().resolve())
    home, state = apply_cron_subprocess_webui_env()
    sid = args.session_id.strip()
    sidecar = state / "sessions" / f"{sid}.json"

    from api.config import SESSION_DIR, STATE_DIR
    from api.models import get_session

    report = {
        "session_id": sid,
        "hermes_home": str(home),
        "hermes_webui_state_dir": str(state),
        "config_state_dir": str(STATE_DIR),
        "config_session_dir": str(SESSION_DIR),
        "sidecar_path": str(sidecar),
        "sidecar_exists": sidecar.is_file(),
        "resolved": False,
        "title": None,
        "profile": None,
    }
    try:
        session = get_session(sid, metadata_only=True)
        report["resolved"] = True
        report["title"] = getattr(session, "title", None)
        report["profile"] = getattr(session, "profile", None)
    except KeyError:
        report["resolved"] = False

    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0 if report["resolved"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
