"""Provision dedicated Biggy routine session + enrollment (Bishop executes; no live calls here)."""
from __future__ import annotations

import json
import shutil
from dataclasses import dataclass
from datetime import time
from pathlib import Path
from typing import Any, Callable

from api.pa_brief_auto_prepare import (
    CRON_JOB_ID,
    PREPARE_ROUTINE,
    PrepareEnrollment,
    default_cron_job_spec,
    enrollment_path,
    load_enrollment,
    save_enrollment,
    schedule_path,
    _atomic_write_private,
)

CRON_OWNER_KEY = "auto_prepare_owner"
CRON_OWNER_TAG = "pa.brief.auto_prepare.v1"
from api.pa_brief_http import COMPLETED_ROUTINE, PreviewConfig
from api.pa_daily_brief import Clock

ROUTINE_TITLE = "Daily Brief auto-prepare routine"
ROUTINE_SOURCE = "daily_brief_auto_prepare"


@dataclass(frozen=True)
class ProvisionResult:
    routine_session_id: str
    enrollment_written: bool
    schedule_written: bool
    cron_job: dict[str, Any]
    reused_session: bool
    cron_registered: bool = False
    cron_job_id: str | None = None


@dataclass(frozen=True)
class ProvisionPlan:
    routine_session_id: str | None
    routine_session_action: str
    cron_job: dict[str, Any]
    enrollment_path: str
    schedule_path: str
    writes_on_apply: list[str]


def _session_is_routine(session, session_id: str) -> bool:
    if getattr(session, "session_id", None) != session_id:
        return False
    if getattr(session, "profile", None) != "biggy":
        return False
    if getattr(session, "readonly", False) or getattr(session, "parent_session_id", None):
        return False
    title = str(getattr(session, "title", "") or "")
    source = str(getattr(session, "source_tag", "") or getattr(session, "session_source", "") or "")
    return title == ROUTINE_TITLE or source == ROUTINE_SOURCE


def ensure_routine_session(
    *,
    profile_home: Path,
    state_root: Path,
    new_session: Callable[..., Any],
    get_session: Callable[[str], Any],
    save_session: Callable[[Any], None],
    clock: Clock = Clock(),
) -> str:
    config = PreviewConfig(profile_home, state_root, "biggy", COMPLETED_ROUTINE).validate()
    existing = load_enrollment(config)
    if existing and existing.enabled:
        try:
            session = get_session(existing.routine_session_id)
            if session and _session_is_routine(session, existing.routine_session_id):
                return existing.routine_session_id
        except (OSError, ValueError, TypeError):
            pass
    session = new_session(profile="biggy")
    session.title = ROUTINE_TITLE
    session.source_tag = ROUTINE_SOURCE
    session.session_source = ROUTINE_SOURCE
    save_session(session)
    return session.session_id


def _ensure_agent_cron_import_path() -> None:
    """Agent cron import path without importing api.routes or api.config."""
    import os
    import sys
    from pathlib import Path

    agent_path = os.environ.get("HERMES_WEBUI_AGENT_DIR", "").strip()
    if not agent_path:
        agent_path = os.environ.get("HERMES_AGENT_DIR", "").strip()
    if not agent_path:
        default = Path.home() / ".hermes" / "hermes-agent"
        if default.is_dir():
            agent_path = str(default)
    if not agent_path:
        return
    agent_path = str(Path(agent_path).expanduser().resolve())
    agent_cron_path = str(Path(agent_path) / "cron")
    cron_mod = sys.modules.get("cron")
    cron_file = str(getattr(cron_mod, "__file__", "") or "") if cron_mod else ""
    if cron_mod is not None and cron_file.startswith(agent_cron_path + os.sep):
        return
    while agent_path in sys.path:
        sys.path.remove(agent_path)
    sys.path.insert(0, agent_path)


OWNED_WEBUI_MODULES = (
    "api/pa_brief_auto_prepare.py",
    "api/pa_brief_auto_prepare_preflight.py",
    "api/pa_brief_auto_prepare_provision.py",
    "api/pa_brief_auto_bootstrap.py",
)


def preflight_install(webui_root: Path) -> None:
    """Refuse install when owned modules already exist in the target WebUI tree."""
    for rel in OWNED_WEBUI_MODULES:
        if (webui_root / rel).is_file():
            raise ValueError(f"brief_auto_prepare_install_already_present:{rel}")


def preflight_cron_job(profile_home: Path) -> None:
    """Fail before install if cron job id is occupied by a non-owned job."""
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import get_job

    with cron_profile_context_for_home(str(profile_home)):
        job = get_job(CRON_JOB_ID)
        if job is None:
            return
        if job.get(CRON_OWNER_KEY) != CRON_OWNER_TAG:
            raise ValueError("brief_auto_prepare_foreign_cron_job")


_PROFILE_SCRIPT_NAMES = (
    "daily_brief_prepare_tick.py",
    "_bootstrap_cron_webui_env.py",
    "_prime_webui_path.py",
    "_load_staged_api.py",
)


def sync_profile_tick_script(profile_home: Path, webui_root: Path) -> Path:
    """Copy tick entrypoint + helpers into profile HERMES_HOME/scripts (cron contract)."""
    dest_dir = profile_home / "scripts"
    dest_dir.mkdir(parents=True, exist_ok=True)
    main = dest_dir / "daily_brief_prepare_tick.py"
    for name in _PROFILE_SCRIPT_NAMES:
        src = webui_root / "scripts" / name
        if not src.is_file():
            raise ValueError(f"brief_auto_prepare_tick_script_missing:{name}")
        dest = dest_dir / name
        shutil.copy2(src, dest)
        dest.chmod(dest.stat().st_mode | 0o111)
    return main


def validate_cron_script_surface(profile_home: Path, webui_root: Path) -> dict[str, str]:
    """Prove Hermes cron can resolve the owned script under profile HERMES_HOME/scripts."""
    sync_profile_tick_script(profile_home, webui_root)
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    with cron_profile_context_for_home(str(profile_home)):
        from cron.scheduler_script import _resolve_script_path

        path, err = _resolve_script_path("daily_brief_prepare_tick.py")
        if path is None:
            raise ValueError(f"brief_auto_prepare_cron_script_unresolved:{err}")
        return {
            "resolved_script": str(path),
            "workdir": str(webui_root.resolve()),
            "profile_home": str(profile_home.resolve()),
        }


def backup_owned_cron_job(profile_home: Path) -> dict[str, Any] | None:
    """Return prior owned job record for rollback, or None if absent."""
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import get_job

    with cron_profile_context_for_home(str(profile_home)):
        job = get_job(CRON_JOB_ID)
        if job is None:
            return None
        if job.get(CRON_OWNER_KEY) != CRON_OWNER_TAG:
            raise ValueError("brief_auto_prepare_foreign_cron_job")
        return job


def register_owned_cron_job(
    profile_home: Path,
    webui_root: Path,
    *,
    dry_run: bool = False,
) -> str:
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import create_job, get_job, load_jobs, remove_job, save_jobs, update_job

    spec = default_cron_job_spec(webui_root, profile_home)
    schedule_expr = spec["schedule"]["expr"]
    with cron_profile_context_for_home(str(profile_home)):
        existing = get_job(CRON_JOB_ID)
        if existing is not None and existing.get(CRON_OWNER_KEY) != CRON_OWNER_TAG:
            raise ValueError("brief_auto_prepare_foreign_cron_job")
        if dry_run:
            return CRON_JOB_ID
        sync_profile_tick_script(profile_home, webui_root)
        if existing is not None:
            update_job(
                CRON_JOB_ID,
                {
                    "script": spec["script"],
                    "workdir": spec["workdir"],
                    "schedule": schedule_expr,
                    "schedule_display": spec["schedule"]["display"],
                    "no_agent": True,
                    CRON_OWNER_KEY: CRON_OWNER_TAG,
                    "enabled": True,
                    "profile": spec["profile"],
                },
            )
            return CRON_JOB_ID
        created = create_job(
            prompt="no_agent script owns Daily Brief auto-prepare tick",
            schedule=schedule_expr,
            name=spec["name"],
            script=spec["script"],
            workdir=spec["workdir"],
            no_agent=True,
            deliver="local",
        )
        prior_id = created["id"]
        remove_job(prior_id)
        created[CRON_OWNER_KEY] = CRON_OWNER_TAG
        created["profile"] = spec["profile"]
        created["id"] = CRON_JOB_ID
        jobs = [j for j in load_jobs() if j.get("id") != CRON_JOB_ID]
        jobs.append(created)
        save_jobs(jobs, removed_ids={prior_id, CRON_JOB_ID})
        return CRON_JOB_ID


def remove_owned_cron_job(profile_home: Path) -> bool:
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import get_job, load_jobs, save_jobs

    with cron_profile_context_for_home(str(profile_home)):
        existing = get_job(CRON_JOB_ID)
        if existing is None:
            return False
        if existing.get(CRON_OWNER_KEY) != CRON_OWNER_TAG:
            raise ValueError("brief_auto_prepare_foreign_cron_job")
        save_jobs([j for j in load_jobs() if j.get("id") != CRON_JOB_ID])
        return True


def restore_owned_cron_job(profile_home: Path, backup: dict[str, Any] | None) -> None:
    """Restore cron job from install backup (None removes owned job if present)."""
    _ensure_agent_cron_import_path()
    from api.profiles import cron_profile_context_for_home
    from cron.jobs import load_jobs, save_jobs

    with cron_profile_context_for_home(str(profile_home)):
        jobs = [j for j in load_jobs() if j.get("id") != CRON_JOB_ID]
        if backup is not None:
            if backup.get(CRON_OWNER_KEY) != CRON_OWNER_TAG:
                raise ValueError("brief_auto_prepare_foreign_cron_backup")
            jobs.append(backup)
        save_jobs(jobs)


def plan_auto_prepare(
    config: PreviewConfig,
    *,
    webui_root: Path,
) -> ProvisionPlan:
    enroll = load_enrollment(config)
    if enroll and enroll.enabled:
        sid = enroll.routine_session_id
        action = "reuse_enrolled_session"
    else:
        sid = None
        action = "create_routine_session_on_apply"
    cron_job = default_cron_job_spec(webui_root, config.profile_home)
    writes = [
        str(config.profile_home / "scripts" / "daily_brief_prepare_tick.py"),
        str(enrollment_path(config)),
        str(schedule_path(config)),
        f"cron:{CRON_JOB_ID}",
    ]
    if action == "create_routine_session_on_apply":
        writes.insert(0, "session:new_routine_biggy")
    return ProvisionPlan(
        routine_session_id=sid,
        routine_session_action=action,
        cron_job=cron_job,
        enrollment_path=str(enrollment_path(config)),
        schedule_path=str(schedule_path(config)),
        writes_on_apply=writes,
    )


def provision_auto_prepare(
    config: PreviewConfig,
    *,
    webui_root: Path,
    routine_session_id: str,
    dry_run: bool = True,
    clock: Clock = Clock(),
    register_cron: bool = True,
) -> ProvisionResult:
    enroll_path = enrollment_path(config)
    if enroll_path.is_file():
        current = load_enrollment(config)
        if current and current.routine_session_id != routine_session_id:
            raise ValueError("brief_auto_prepare_enrollment_conflict")
    enrollment = PrepareEnrollment(
        profile="biggy",
        enabled=True,
        routine_session_id=routine_session_id,
        lead_local_time=time(1, 55),
        ready_by_local_time=time(2, 0),
        timezone="America/Chicago",
    )
    cron_job = default_cron_job_spec(webui_root, config.profile_home)
    schedule_doc = {
        "schema": "pa.brief.auto_prepare.schedule.v1",
        "profile": "biggy",
        "routine_id": PREPARE_ROUTINE,
        "cron_job_id": CRON_JOB_ID,
        "webui_root": str(webui_root.resolve()),
        "cron_job": cron_job,
        "provisioned_at": clock.now().isoformat(),
    }
    cron_registered = False
    if not dry_run:
        sync_profile_tick_script(config.profile_home, webui_root)
        save_enrollment(config, enrollment)
        _atomic_write_private(schedule_path(config), schedule_doc)
        if register_cron:
            register_owned_cron_job(config.profile_home, webui_root, dry_run=False)
            cron_registered = True
    return ProvisionResult(
        routine_session_id=routine_session_id,
        enrollment_written=not dry_run,
        schedule_written=not dry_run,
        cron_job=cron_job,
        reused_session=False,
        cron_registered=cron_registered,
        cron_job_id=CRON_JOB_ID if cron_registered else None,
    )


def provision_plan_json(config: PreviewConfig, webui_root: Path, routine_session_id: str) -> str:
    result = provision_auto_prepare(
        config,
        webui_root=webui_root,
        routine_session_id=routine_session_id,
        dry_run=True,
    )
    return json.dumps(
        {
            "schema": "pa.brief.auto_prepare.provision_plan.v1",
            "routine_session_id": result.routine_session_id,
            "enrollment_path": str(enrollment_path(config)),
            "schedule_path": str(schedule_path(config)),
            "cron_job": result.cron_job,
        },
        indent=2,
        sort_keys=True,
    )
