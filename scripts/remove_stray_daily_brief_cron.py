#!/usr/bin/env python3
"""Remove verified stray Daily Brief auto-prepare cron job (read-only verify, then remove)."""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from _bootstrap_cron_webui_env import apply_cron_subprocess_webui_env, ensure_hermes_agent_import_path
from _load_staged_api import bootstrap_provision_import, ensure_staged_api
from _prime_webui_path import prime as _prime_webui_path

STRAY_JOB_ID = "0f4bfe1fde95"
OWNED_SCRIPT = "daily_brief_prepare_tick.py"


def _job_matches_stray(job: dict) -> bool:
    if job.get("id") != STRAY_JOB_ID:
        return False
    if not job.get("no_agent"):
        return False
    script = str(job.get("script") or "").strip()
    if script != OWNED_SCRIPT and not script.endswith(f"/{OWNED_SCRIPT}"):
        return False
    name = str(job.get("name") or "").lower()
    if "daily brief" not in name and "auto-prepare" not in name:
        return False
    return True


def main() -> int:
    webui = _prime_webui_path(__file__)
    staged = Path(__file__).resolve().parent.parent
    apply_cron_subprocess_webui_env()
    bootstrap_provision_import(webui, staged)

    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--hermes-home",
        default=os.environ.get("HERMES_HOME", ""),
        help="Biggy profile home (default: HERMES_HOME)",
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="Remove stray job after verification (default: verify only)",
    )
    args = parser.parse_args()
    if not args.hermes_home.strip():
        print("remove_stray_daily_brief_cron: --hermes-home or HERMES_HOME required", file=sys.stderr)
        return 2
    profile_home = Path(args.hermes_home).expanduser().resolve()

    ensure_hermes_agent_import_path()
    from api.pa_brief_auto_prepare import CRON_JOB_ID
    from api.pa_brief_auto_prepare_provision import CRON_OWNER_KEY, CRON_OWNER_TAG
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import get_job, remove_job

    report: dict[str, object] = {
        "stray_job_id": STRAY_JOB_ID,
        "canonical_job_id": CRON_JOB_ID,
        "profile_home": str(profile_home),
        "verified_stray": False,
        "canonical_present": False,
        "removed": False,
    }

    with cron_profile_context_for_home(str(profile_home)):
        stray = get_job(STRAY_JOB_ID)
        canonical = get_job(CRON_JOB_ID)
        report["canonical_present"] = canonical is not None and (
            canonical.get(CRON_OWNER_KEY) == CRON_OWNER_TAG
        )
        if stray is None:
            report["verified_stray"] = False
            report["note"] = "stray job absent"
        elif not _job_matches_stray(stray):
            print(
                json.dumps(
                    {
                        **report,
                        "error": "stray_job_fingerprint_mismatch",
                        "stray": {k: stray.get(k) for k in ("id", "name", "script", "no_agent")},
                    },
                    indent=2,
                )
            )
            return 3
        else:
            report["verified_stray"] = True
            if args.apply:
                report["removed"] = bool(remove_job(STRAY_JOB_ID))

    json.dump(report, sys.stdout, indent=2, sort_keys=True)
    sys.stdout.write("\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
