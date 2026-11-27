"""Signed owner Planner browser bridge; loopback alone grants no authority."""

import json
from urllib.parse import parse_qs, urlsplit


def authorize(handler, mutating=False):
    # Same established signed owner principal as Mail; never local-network trust.
    from api.pa_mail_owner import principal
    from api.routes import _check_same_origin_browser_request
    from api.auth import verify_csrf_token, CSRF_HEADER_NAME

    try:
        cookie, live = principal(handler)
    except PermissionError:
        raise PermissionError("Sign in normally to use Planner actions") from None
    if not _check_same_origin_browser_request(handler, require_provenance=True):
        raise PermissionError("Same-origin signed Biggy owner session required")
    if mutating and not verify_csrf_token(
        cookie,
        handler.headers.get(CSRF_HEADER_NAME)
        or handler.headers.get("X-CSRF-Token")
        or "",
    ):
        raise PermissionError("Planner CSRF verification required")
    headers = {
        k: handler.headers.get("X-Biggy-Planner-" + k)
        for k in ("Owner", "Session", "Turn", "Client", "Command", "Request")
    }
    if any(v is not None for v in headers.values()):
        import re
        from api.brain_artifacts import principal as owner_identity
        from api.models import get_session

        if (
            not all(isinstance(v, str) and 0 < len(v) <= 160 for v in headers.values())
            or not re.fullmatch("[a-f0-9]{12}", headers["Turn"])
            or not re.fullmatch("[a-f0-9]{32}", headers["Request"])
        ):
            raise PermissionError(
                "Exact Planner Voice owner/session/turn/client required"
            )
        initial_identity = owner_identity(handler)
        if initial_identity["account"] != headers["Owner"]:
            raise PermissionError("Planner owner changed")
        initial_session = get_session(headers["Session"])

        def current():
            live()
            session = get_session(headers["Session"])
            identity = owner_identity(handler)
            if (
                identity != initial_identity
                or session is not initial_session
                or session.profile != "biggy"
                or getattr(session, "read_only", False)
            ):
                raise PermissionError("Planner owner or active conversation changed")
            from api.voicemodule_proxy import _forward

            phase_path = urlsplit(handler.path).path
            phase = (
                "context"
                if phase_path.endswith("planner-context")
                else "list"
                if phase_path.endswith("planner-list")
                else "action"
            )
            status, mime, raw = _forward(
                "POST",
                "/v1/gui/ack",
                "",
                json.dumps(
                    {
                        "client_id": headers["Client"],
                        "command_id": headers["Command"],
                        "planner_check": headers["Request"],
                    }
                ).encode(),
                "application/json",
            )
            if status != 200 or len(raw) > 8192:
                raise PermissionError("Planner command is no longer current")
            proof = json.loads(raw)
            expected = {
                "ok": True,
                "client_id": headers["Client"],
                "command_id": headers["Command"],
                "request_id": headers["Request"],
                "turn_id": headers["Turn"],
                "phase": phase,
                "owner": {
                    "account": headers["Owner"],
                    "session_id": headers["Session"],
                },
            }
            if proof != expected:
                raise PermissionError("Planner command stopped, expired or changed")

        current()
        return current
    live()
    return live


def handle(handler, parsed, post=False):
    from api.helpers import j
    from api import pa_planner_writes as planner
    from api.office_planner import Conflict

    try:
        live = authorize(handler, mutating=post)
        if not post:
            query = parse_qs(parsed.query, keep_blank_values=True)
            if any(len(v) != 1 for v in query.values()):
                raise ValueError("Exact Planner query required")
            if parsed.path == "/api/biggy/pa/planner-context":
                if set(query) - {"task_id"}:
                    raise ValueError("Exact Planner task context required")
                result = planner.context(query.get("task_id", [None])[0])
            elif parsed.path == "/api/biggy/pa/planner-list":
                if set(query) - {"query"}:
                    raise ValueError("Bounded Planner query required")
                result = planner.listing(query.get("query", [""])[0])
            else:
                raise ValueError("Planner context/list only")
            live()
            return j(handler, result)
        if parsed.path != "/api/biggy/pa/planner-action":
            raise ValueError("Planner action only")
        if (
            handler.headers.get("Content-Type", "").split(";")[0].strip().lower()
            != "application/json"
        ):
            raise ValueError("application/json required")
        length = int(handler.headers.get("Content-Length", "0"))
        if not 0 < length <= 32768:
            raise ValueError("Bounded Planner request required")
        payload = json.loads(handler.rfile.read(length))
        return j(handler, planner.action(payload, authority_check=live))
    except PermissionError as exc:
        handler.close_connection = True
        return j(
            handler,
            {"ok": False, "state": "not_submitted", "error": str(exc)},
            status=403,
        )
    except Conflict as exc:
        handler.close_connection = True
        return j(
            handler, {"ok": False, "state": "conflict", "error": str(exc)}, status=409
        )
    except (ValueError, TypeError, KeyError) as exc:
        handler.close_connection = True
        return j(
            handler,
            {"ok": False, "state": "not_submitted", "error": str(exc)},
            status=400,
        )
    except Exception:
        handler.close_connection = True
        return j(
            handler,
            {
                "ok": False,
                "state": "unavailable",
                "error": "Planner unavailable; check the retained operation before retrying",
            },
            status=503,
        )
