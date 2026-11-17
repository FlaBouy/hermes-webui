#!/usr/bin/env python3
"""Hermes no_agent cron entry — one bounded Daily Brief auto-prepare tick."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env
from _load_staged_api import ensure_staged_api
from _prime_webui_path import prime as _prime_webui_path


def main() -> int:
    webui_root = _prime_webui_path(__file__)
    if not os.environ.get("HERMES_WEBUI_ROOT", "").strip():
        os.environ["HERMES_WEBUI_ROOT"] = str(webui_root.resolve())
    profile_root = Path(__file__).resolve().parent.parent
    home_path, state = apply_cron_subprocess_webui_env()
    if not os.environ.get("HERMES_WEBUI_DEFAULT_WORKSPACE", "").strip():
        default_ws = webui_root / "workspace"
        if default_ws.is_dir():
            os.environ["HERMES_WEBUI_DEFAULT_WORKSPACE"] = str(default_ws.resolve())
    ensure_staged_api(profile_root, webui_root)
    from api.pa_brief_auto_prepare import run_auto_prepare_tick, tick_stdout_suppressed
    from api.daily_goal_auto_prepare import run_goal_tick
    from api.pa_brief_http import COMPLETED_ROUTINE, PreviewConfig
    from api.profiles import cron_profile_context_for_home

    with cron_profile_context_for_home(str(home_path)):
        config = PreviewConfig(home_path, state, "biggy", COMPLETED_ROUTINE).validate()
        # Goal is independent of a potentially long native Brief turn, so save
        # it first and preserve its own functional outcome even when Brief fails.
        try:
            goal_outcome = run_goal_tick(home_path)
        except Exception as exc:
            goal_outcome = {"schema": "biggy.daily.goal.auto_tick.v1",
                            "action": "error", "reason": type(exc).__name__}
        outcome = run_auto_prepare_tick(config)
    outcome["goal"] = goal_outcome
    if goal_outcome.get("action") in {"contribute", "error"} or not tick_stdout_suppressed(outcome):
        json.dump(outcome, sys.stdout, sort_keys=True)
        sys.stdout.write("\n")
    if outcome.get("action") == "error" or goal_outcome.get("action") == "error":
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
