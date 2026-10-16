"""Finite REA HTTP branches under existing routes/auth/CSRF/session guards.
Original Armory directory uses the existing Workspace discussion five-phase route;
no second analysis router, no browser path/PID/receipt authority.
"""

from pathlib import Path
from urllib.parse import parse_qs
from api.rea_execution import Execution
from api.rea_targets import list_targets
from api.real_tools_owner import authenticated_owner


def handle_http(handler, parsed, method, body, *, get_session, visible, respond):
    allowed_get = {
        "/api/biggy/rea/targets",
        "/api/biggy/rea/status",
        "/api/biggy/rea/result",
    }
    allowed_post = {"/api/biggy/rea/start", "/api/biggy/rea/stop"}
    if parsed.path not in (allowed_get if method == "GET" else allowed_post):
        return False
    data = (
        {k: v[0] for k, v in parse_qs(parsed.query).items()}
        if method == "GET"
        else body
    )
    try:
        if type(data) is not dict:
            raise ValueError("rea_request_fields")
        sid = data.get("session_id")
        session = get_session(sid, metadata_only=True)
        if (
            not sid
            or session.profile != "biggy"
            or not visible(session.profile, handler)
        ):
            raise PermissionError("rea_session_unavailable")
        from api.profiles import get_active_hermes_home, get_hermes_home_for_profile
        from api.config import STATE_DIR

        home = Path(get_hermes_home_for_profile("biggy"))
        if (
            home != Path(get_active_hermes_home())
            or Path(STATE_DIR) != home / "webui-state"
        ):
            raise PermissionError("rea_profile_home_mismatch")
        owner = authenticated_owner(handler, home)
        if parsed.path.endswith("/targets"):
            if set(data) != {"session_id"}:
                raise ValueError("rea_request_fields")
            return respond(
                handler,
                {
                    "schema": "biggy.rea.targets.v1",
                    "session_id": sid,
                    "targets": list_targets(),
                    "execution_authorized": False,
                    "note": "Start requires retained Core authorization and a separately qualified runtime.",
                },
            )
        engine = Execution(
            profile_home=home,
            journal_root=Path(STATE_DIR) / "biggy-gpt",
            profile="biggy",
            sid=sid,
            owner_info=owner,
        )
        if parsed.path.endswith("/start"):
            result = engine.start(data)
        elif parsed.path.endswith("/stop"):
            result = engine.stop(data)
        else:
            if set(data) not in (
                {"session_id", "request_id"},
                {"session_id", "request_id", "offset"},
            ):
                raise ValueError("rea_request_fields")
            if parsed.path.endswith("/status"):
                if "offset" in data:
                    raise ValueError("rea_request_fields")
                result = engine.status(data["request_id"])
            else:
                result = engine.result(data["request_id"], int(data.get("offset", "0")))
        return respond(handler, result)
    except PermissionError as exc:
        return respond(
            handler,
            {
                "schema": "biggy.rea.unavailable.v1",
                "status": "ACTION_UNAVAILABLE",
                "error": str(exc)
                if str(exc).startswith(
                    (
                        "rea_",
                        "server_owner_",
                        "authenticated_designated_owner_",
                        "owner_profile_",
                    )
                )
                else "owner_authentication_unavailable",
                "execution_started": False,
            },
            status=403,
        )
    except Exception as exc:
        # Exceptions never return private paths, raw stdout, auth, target contents or Core token.
        code = (
            str(exc)
            if type(exc) in (ValueError, RuntimeError) and str(exc).startswith("rea_")
            else "rea_action_uncertain_no_retry"
        )
        return respond(
            handler,
            {
                "schema": "biggy.rea.unavailable.v1",
                "status": "ACTION_UNAVAILABLE",
                "error": code,
                "automatic_retry": False,
            },
            status=409,
        )
