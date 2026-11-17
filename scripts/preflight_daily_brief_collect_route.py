#!/usr/bin/env python3
"""Read-only collect-route preflight for Bishop (no reservation, no Core calls)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env
from _load_staged_api import ensure_staged_api
from _prime_webui_path import prime as _prime_webui_path

DEFAULT_SID = "c78982624e4d"


def main() -> int:
    webui = _prime_webui_path(__file__)
    staged = Path(__file__).resolve().parent.parent
    home_path, state = apply_cron_subprocess_webui_env()
    if not os.environ.get("HERMES_WEBUI_DEFAULT_WORKSPACE", "").strip():
        ws = webui / "workspace"
        if ws.is_dir():
            os.environ["HERMES_WEBUI_DEFAULT_WORKSPACE"] = str(ws.resolve())
    ensure_staged_api(staged, webui)

    parser = argparse.ArgumentParser()
    parser.add_argument("--hermes-home", default=os.environ.get("HERMES_HOME", ""))
    parser.add_argument("--session-id", default=DEFAULT_SID)
    args = parser.parse_args()
    if not args.hermes_home.strip():
        print("preflight_daily_brief_collect_route: --hermes-home required", file=sys.stderr)
        return 2

    from api.models import get_session
    from api.pa_brief_auto_prepare_preflight import (
        preflight_collect_route,
        validate_collect_route_env,
        validate_launchagent_plist,
    )
    from api.pa_brief_http import COMPLETED_ROUTINE, PreviewConfig
    from api.profiles import cron_profile_context_for_home

    report: dict = {
        "schema": "pa.brief.collect_route_preflight_cli.v1",
        "launchagent_plist": str(validate_launchagent_plist()),
    }
    validate_collect_route_env()
    report["collect_route_env"] = "ok"
    with cron_profile_context_for_home(str(home_path)):
        config = PreviewConfig(home_path, state, "biggy", COMPLETED_ROUTINE).validate()
        session = get_session(args.session_id.strip(), metadata_only=True)
        report["preflight"] = preflight_collect_route(config, session)
    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
