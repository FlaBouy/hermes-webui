"""Closed current-refresh recipes, constructed only after retained Core grant.

Neither a model nor an HTTP body can supply readers, paths or provider callbacks.
Existing source acquisition is caller-executed; no n8n child execution is claimed.
"""

from copy import deepcopy
from pathlib import Path


def make_current_brief_sources(config, *, source_request, verify_disposition):
    from .core_brief_source import REQUEST_KEYS, SOURCE_CONTRACTS, LEGACY_SOURCE_CONTRACTS, ACCEPTED_SOURCE_CONTRACTS, valid_uuid, valid_day

    request = deepcopy(source_request)
    config.validate()
    if (
        not isinstance(request, dict)
        or set(request) != REQUEST_KEYS
        or request.get("profile") != config.profile
        or config.profile != "biggy"
        or not isinstance(request.get("session_id"), str)
        or not request["session_id"]
        or request.get("namespace") != "daily_brief"
        or request.get("operation") != "current_refresh"
        or request.get("timezone") != "America/Chicago"
        or not valid_uuid(request.get("request_id"))
        or request.get("refresh_id") != request["request_id"]
        or not valid_day(request.get("local_date"))
        or not isinstance(request.get("operation_id"), str)
        or not request["operation_id"]
        or request.get("source_contracts") not in ACCEPTED_SOURCE_CONTRACTS
    ):
        raise ValueError("brief_recipe_server_binding_invalid")

    def guard(value):
        return value == request and verify_disposition(deepcopy(request)) is True

    if not callable(verify_disposition) or guard(request) is not True:
        raise ValueError("brief_recipe_retained_grant_required")
    # This import/constructor boundary is intentionally below the exact grant.
    from .core_record_sources import RecordSourceBinding
    from .core_record_runtime import workspace_snapshot_via_existing_proxy
    from .pa_brief_planner_recipe import make_planner_spec
    from .pa_brief_mail_agenda_acquisition import (
        MailAgendaBinding,
        existing_mail_agenda_recipes,
    )
    from .pa_brief_public_readers import public_source_specs
    from .pa_brief_http import PreviewConfig, LEGACY_ROUTINE
    from .pa_brief_local_recipes import make_projects_spec, make_unavailable_local_specs

    expected_planner = {
        "source": "planner",
        "source_contract": "brief-current-v1",
        "profile": config.profile,
        "session_id": request["session_id"],
        "request_id": request["request_id"],
        "operation_id": request["operation_id"],
        "namespaces": ["office_planner", "workspace_task"],
    }

    def planner_guard(value):
        return value == expected_planner and guard(request)

    planner = make_planner_spec(
        profile=config.profile,
        session_id=request["session_id"],
        request_id=request["request_id"],
        operation_id=request["operation_id"],
        profile_home=config.profile_home,
        state_root=config.state_root,
        office_binding=RecordSourceBinding(
            "office_planner",
            config.profile,
            request["session_id"],
            config.state_root / "office-planner/tasks.sqlite",
            True,
        ),
        workspace_binding=RecordSourceBinding(
            "workspace_task",
            config.profile,
            request["session_id"],
            Path("/var/lib/biggy-workspace/workspace.sqlite3"),
            True,
        ),
        workspace_fetcher=workspace_snapshot_via_existing_proxy,
        verify_parent_grant=planner_guard,
    )
    binding = MailAgendaBinding(
        config.profile,
        request["session_id"],
        config.profile_home,
        config.state_root,
        deepcopy(request),
    )
    mail_agenda = existing_mail_agenda_recipes(
        config,
        request,
        binding=binding,
        verify_disposition=guard,
        legacy_mail_config=PreviewConfig(
            config.profile_home, config.state_root, config.profile, LEGACY_ROUTINE
        ),
    )
    public = public_source_specs(
        request,
        profile=config.profile,
        session_id=request["session_id"],
        verify_disposition=guard,
    )
    from .pa_hal_dashboard_brief import hal_owner_feed_adapters

    hal_silver, hal_oura = hal_owner_feed_adapters(config.profile)
    expected_projects = {
        "source": "projects_gui",
        "source_contract": "brief-current-v1",
        "profile": config.profile,
        "session_id": request["session_id"],
        "request_id": request["request_id"],
        "operation_id": request["operation_id"],
    }

    def projects_guard(value):
        return value == expected_projects and guard(request)

    projects = make_projects_spec(
        config,
        session_id=request["session_id"],
        request_id=request["request_id"],
        operation_id=request["operation_id"],
        verify_parent_grant=projects_guard,
    )
    from .pa_daily_brief import SourceSpec

    if request["source_contracts"] == SOURCE_CONTRACTS:
        from .pa_brief_youtube import media_spec
        policy = (media_spec(config, request, guard),)
    else:
        policy = (SourceSpec("media", "owner_feeds", None),)
    # Choose HAL owner feeds in place of public/policy entries. The authenticated
    # source executor intentionally rejects duplicate identities before any read.
    return (
        planner,
        *mail_agenda,
        *(spec for spec in public if spec.name not in {"silver", "oura"}),
        projects,
        *make_unavailable_local_specs(),
        hal_silver.source_spec(),
        hal_oura.source_spec() if request["source_contracts"] != LEGACY_SOURCE_CONTRACTS
        else SourceSpec("oura", "owner_feeds", None, restricted=True),
        *policy,
    )
