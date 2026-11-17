"""Collect-route preflight for cron auto-prepare (no reservation, no Core I/O)."""
from __future__ import annotations

import os
import stat
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator

# Non-secret keys mirrored from ai.biggy.webui.plist for governed collect parity.
COLLECT_ROUTE_ENV_KEYS: tuple[str, ...] = (
    "BIGGY_GPT_PRIMARY",
    "HERMES_WEBUI_ARGUS_PA_CORE_ENABLED",
    "HERMES_WEBUI_ARGUS_PA_CORE_URL",
    "HERMES_WEBUI_CHAT_BACKEND",
    "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM",
    "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE",
    "GPT_BIGGY_PROPOSE_TOKEN_FILE",
)

COLLECT_ROUTE_PATH_KEYS: tuple[str, ...] = (
    "HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE",
    "GPT_BIGGY_PROPOSE_TOKEN_FILE",
)

DEFAULT_LAUNCHAGENT_PLIST = Path.home() / "Library" / "LaunchAgents" / "ai.biggy.webui.plist"

_TRUTHY_FLAGS = frozenset({"1", "true", "yes", "on"})


def _refuse_network(*_a: Any, **_k: Any) -> None:
    raise RuntimeError("brief_auto_prepare_preflight_refuse_network")


def resolve_launchagent_plist_path(path: Path | None = None) -> Path:
    """Resolve plist path without treating empty env as cwd (``Path('')`` → ``.``)."""
    if path is not None:
        return Path(path).expanduser()
    raw = os.environ.get("DAILY_BRIEF_LAUNCHAGENT_PLIST", "").strip()
    if not raw:
        return DEFAULT_LAUNCHAGENT_PLIST
    return Path(raw).expanduser()


def validate_launchagent_plist(path: Path | None = None) -> Path:
    """Require LaunchAgent plist to be an owned regular file (no secret reads)."""
    candidate = resolve_launchagent_plist_path(path)
    if candidate.is_symlink():
        raise ValueError("brief_auto_prepare_launchagent_plist_symlink_rejected")
    if not candidate.exists():
        raise ValueError("brief_auto_prepare_launchagent_plist_missing")
    st = candidate.stat()
    if not stat.S_ISREG(st.st_mode):
        raise ValueError("brief_auto_prepare_launchagent_plist_not_regular")
    if st.st_uid != os.getuid():
        raise ValueError("brief_auto_prepare_launchagent_plist_owner_invalid")
    return candidate.resolve()


def _collect_route_value_truthy(key: str, value: str) -> bool:
    raw = value.strip()
    if not raw:
        return False
    lowered = raw.lower()
    if key in ("BIGGY_GPT_PRIMARY", "HERMES_WEBUI_ARGUS_PA_CORE_ENABLED"):
        return lowered in _TRUTHY_FLAGS
    if key in (
        "HERMES_WEBUI_ARGUS_PA_CORE_URL",
        "HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM",
    ):
        return lowered.startswith("http://") or lowered.startswith("https://")
    if key == "HERMES_WEBUI_CHAT_BACKEND":
        return bool(lowered)
    if key in COLLECT_ROUTE_PATH_KEYS:
        return bool(raw)
    return bool(raw)


def load_launchagent_env(path: Path | None = None) -> dict[str, str]:
    import plistlib

    plist = validate_launchagent_plist(path)
    with plist.open("rb") as handle:
        doc = plistlib.load(handle)
    env = doc.get("EnvironmentVariables") if isinstance(doc, dict) else None
    if not isinstance(env, dict):
        raise ValueError("brief_auto_prepare_launchagent_env_missing")
    out: dict[str, str] = {}
    for key in COLLECT_ROUTE_ENV_KEYS:
        raw = env.get(key)
        if raw is None:
            raise ValueError(f"brief_auto_prepare_launchagent_flag_missing:{key}")
        if not isinstance(raw, str) or not _collect_route_value_truthy(key, raw):
            raise ValueError(f"brief_auto_prepare_launchagent_flag_untruthy:{key}")
        out[key] = raw.strip()
    return out


def mirror_collect_route_env_from_plist(path: Path | None = None) -> list[str]:
    """Apply plist non-secret collect flags via setdefault (before api import)."""
    applied: list[str] = []
    for key, value in load_launchagent_env(path).items():
        if not os.environ.get(key, "").strip():
            os.environ[key] = value
            applied.append(key)
    return applied


def validate_collect_route_env() -> None:
    """Refuse collect when required governed-route flags or credential paths are absent."""
    missing = [key for key in COLLECT_ROUTE_ENV_KEYS if not os.environ.get(key, "").strip()]
    if missing:
        raise ValueError(
            "brief_auto_prepare_collect_route_env_missing:" + ",".join(missing)
        )
    untruthy = [
        key
        for key in COLLECT_ROUTE_ENV_KEYS
        if not _collect_route_value_truthy(key, os.environ[key])
    ]
    if untruthy:
        raise ValueError(
            "brief_auto_prepare_collect_route_env_untruthy:" + ",".join(untruthy)
        )
    for key in COLLECT_ROUTE_PATH_KEYS:
        ref = os.environ.get(key, "").strip()
        if not ref:
            continue
        path = Path(ref).expanduser()
        if path.is_symlink():
            raise ValueError(f"brief_auto_prepare_collect_route_path_symlink:{key}")
        if not path.is_file():
            raise ValueError(f"brief_auto_prepare_collect_route_path_missing:{key}")
        pst = path.stat()
        if not stat.S_ISREG(pst.st_mode):
            raise ValueError(f"brief_auto_prepare_collect_route_path_not_regular:{key}")


@contextmanager
def diagnostic_refuse_network_core_phases() -> Iterator[None]:
    """Diagnostic-only: stub Core phase transport and restore all bindings."""
    import api.argus_route as argus_route

    originals = {
        "exchange_native_core_phase": argus_route.exchange_native_core_phase,
    }
    argus_route.exchange_native_core_phase = _refuse_network
    try:
        yield
    finally:
        argus_route.exchange_native_core_phase = originals["exchange_native_core_phase"]


def preflight_collect_route(
    config,
    session,
    *,
    governance_factory: Callable[..., dict] | None = None,
) -> dict[str, Any]:
    """Prove session + governed callback bundle before current-refresh reservation.

    ``existing_transport_core_governance`` performs no HTTP/native RPC at construct time.
    """
    validate_collect_route_env()
    if getattr(config, "profile", None) != "biggy":
        raise ValueError("brief_auto_prepare_route_profile_invalid")
    from api.profiles import get_active_profile_name

    if get_active_profile_name() != "biggy":
        raise ValueError("brief_auto_prepare_route_active_profile_invalid")
    sid = getattr(session, "session_id", None)
    if not sid or getattr(session, "profile", None) != "biggy":
        raise ValueError("brief_auto_prepare_route_session_invalid")
    from api.biggy_gpt import enabled as gpt_primary_enabled

    if not gpt_primary_enabled():
        raise ValueError("brief_auto_prepare_gpt_primary_disabled")
    from api.native_gpt_entry import conversation_scope_for

    scope = conversation_scope_for(session)
    if scope != f"biggy:{sid}":
        raise ValueError("brief_auto_prepare_route_scope_invalid")
    if governance_factory is None:
        from api.core_native_governance import existing_transport_core_governance

        governance_factory = existing_transport_core_governance
    probe_rid = "00000000-0000-4000-8000-000000000000"
    gov = governance_factory(session, request_id=probe_rid, conversation_scope=scope, brief_only=True)
    if not isinstance(gov, dict) or not callable(gov.get("admission")):
        raise ValueError("brief_auto_prepare_governance_callbacks_missing")
    from api.core_brief_source import describe_brief_capability
    if gov.get("source_capabilities") != [describe_brief_capability("biggy", sid)]:
        raise ValueError("brief_auto_prepare_governance_scope_invalid")
    return {
        "schema": "pa.brief.auto_prepare.collect_preflight.v1",
        "session_id": sid,
        "conversation_scope": scope,
        "gpt_primary_enabled": True,
        "governance_callbacks": sorted(gov.keys()),
    }
