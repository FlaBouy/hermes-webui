#!/usr/bin/env python3
"""Bishop activation helper: routine session + enrollment + owned cron job (dry-run default)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from _load_staged_api import ensure_staged_api
from _prime_webui_path import prime as _prime_webui_path


def main() -> int:
    webui = _prime_webui_path(__file__)
    staged = Path(__file__).resolve().parent.parent
    ensure_staged_api(staged, webui)
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Write session/enrollment/schedule and register owned cron job",
    )
    parser.add_argument(
        "--register-cron-only",
        action="store_true",
        help="Reuse existing enrollment session; register cron only (partial-activation repair)",
    )
    parser.add_argument("--hermes-home", default=os.environ.get("HERMES_HOME", ""))
    args = parser.parse_args()
    os.environ.setdefault("HERMES_WEBUI_ROOT", str(webui))
    if not args.hermes_home:
        print("HERMES_HOME or --hermes-home required", file=sys.stderr)
        return 2
    if args.register_cron_only and not args.apply:
        print("--register-cron-only requires --apply", file=sys.stderr)
        return 2
    home = Path(args.hermes_home).expanduser().resolve()
    state = Path(os.environ.get("HERMES_WEBUI_STATE_DIR", str(home / "webui-state"))).resolve()
    from api.pa_brief_http import COMPLETED_ROUTINE, PreviewConfig
    from api.pa_brief_auto_prepare import load_enrollment
    from api.pa_brief_auto_prepare_provision import (
        backup_owned_cron_job,
        plan_auto_prepare,
        provision_auto_prepare,
        ensure_routine_session,
    )
    from api.profiles import cron_profile_context_for_home

    config = PreviewConfig(home, state, "biggy", COMPLETED_ROUTINE).validate()
    plan = plan_auto_prepare(config, webui_root=webui)

    if not args.apply:
        payload = {
            "schema": "pa.brief.auto_prepare.provision_plan.v1",
            "dry_run": True,
            "plan": {
                "routine_session_id": plan.routine_session_id,
                "routine_session_action": plan.routine_session_action,
                "cron_job": plan.cron_job,
                "enrollment_path": plan.enrollment_path,
                "schedule_path": plan.schedule_path,
                "writes_on_apply": plan.writes_on_apply,
            },
            "note": "Dry-run makes no session, state, or cron writes.",
        }
        json.dump(payload, sys.stdout, indent=2, sort_keys=True)
        sys.stdout.write("\n")
        return 0

    cron_backup = backup_owned_cron_job(home)
    if args.register_cron_only:
        enrollment = load_enrollment(config)
        if enrollment is None or not enrollment.enabled:
            print("auto-prepare enrollment missing; cannot register cron only", file=sys.stderr)
            return 2
        sid = enrollment.routine_session_id
    else:
        with cron_profile_context_for_home(str(home)):
            from api.models import get_session, new_session

            def _save(session):
                session.save()

            sid = ensure_routine_session(
                profile_home=home,
                state_root=state,
                new_session=new_session,
                get_session=get_session,
                save_session=_save,
            )
    # provision_auto_prepare / register_owned_cron_job enter profile context themselves.
    result = provision_auto_prepare(
        config,
        webui_root=webui,
        routine_session_id=sid,
        dry_run=False,
        register_cron=True,
    )
    payload = {
        "schema": "pa.brief.auto_prepare.provision_result.v1",
        "dry_run": False,
        "register_cron_only": args.register_cron_only,
        "routine_session_id": result.routine_session_id,
        "cron_job_id": result.cron_job_id,
        "cron_registered": result.cron_registered,
        "cron_backup_present": cron_backup is not None,
        "enrollment_written": result.enrollment_written,
        "schedule_written": result.schedule_written,
        "invocation_path": "hermes_cron_no_agent_script:daily_brief_prepare_tick.py",
    }
    json.dump(payload, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
