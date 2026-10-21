"""Loopback HTTP API and static Today UI for the local foundation."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import threading
import time
import uuid
from datetime import datetime, timezone
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from biggy_workspace import adapters
from biggy_workspace import calendar_layers
from biggy_workspace import evidence as evidence_mod
from biggy_workspace import machine_interface as mi
from biggy_workspace.commands import OWNER_SESSION_COMMANDS
from biggy_workspace.commands import dispatch as dispatch_command
from biggy_workspace.auth import (
    AuthConfigError,
    credential_matches,
    extract_bearer,
    extract_session_token,
    format_session_cookie,
    load_credential,
    load_external_origin,
    load_hermes_bridge_secret,
    load_hermes_embed_origins,
    load_owner_credential,
    load_release_identity,
    load_runtime_mode,
    load_session_ttl_seconds,
    load_workspace_identity,
    origin_allowed,
    private_bind_opt_in_enabled,
    validate_bind_host,
    validate_owner_password_value,
)
from biggy_workspace.chief_outbox import ChiefOutbox, chief_connection_metadata
from biggy_workspace.db import open_db
from biggy_workspace.freshness import classify_freshness
from biggy_workspace.owner_access import (
    authenticate_owner,
    create_session,
    owner_configured,
    revoke_session,
    seed_owner_password,
    session_state,
    session_valid,
    setup_owner_password,
)
from biggy_workspace.records_view import (
    RecordsUnreadableError,
    list_registers,
    read_document,
    read_register,
    records_dir_from_env,
)
from biggy_workspace.store import ConflictError, NotFoundError, ValidationError, WorkspaceStore
from biggy_workspace.worker import OfflineWorker

STATIC_DIR = Path(__file__).resolve().parent / "static"
TASK_ID_RE = re.compile(r"^/api/v1/tasks/([A-Za-z0-9_-]+)$")
PROJECT_ID_RE = re.compile(r"^/api/v1/projects/([A-Za-z0-9_-]+)$")
JOB_ID_RE = re.compile(r"^/api/v1/jobs/([A-Za-z0-9_-]+)$")
CHIEF_OUTBOX_ID_RE = re.compile(r"^/api/v1/chief-outbox/(cobx_[a-f0-9]{16,64})$")
CHIEF_OUTBOX_ACTION_RE = re.compile(
    r"^/api/v1/chief-outbox/(cobx_[a-f0-9]{16,64})/"
    r"(claim|submitting|delivered|acknowledged|fail|ambiguous|reply)$"
)
EVIDENCE_ID_RE = re.compile(r"^/api/v1/evidence/(ev_[A-Za-z0-9]+)$")
EVIDENCE_ORIGINAL_RE = re.compile(
    r"^/api/v1/evidence/(ev_[A-Za-z0-9]+)/original(?:\.(?:png|jpe?g|webp))?$"
)
EVIDENCE_ANALYSIS_RE = re.compile(
    r"^/api/v1/evidence/(ev_[A-Za-z0-9]+)/analysis(?:\.txt)?$"
)
LAYER_GAMES_RE = re.compile(r"^/api/v1/calendar-layers/([a-z0-9-]{1,40})/games$")
LAYER_GAME_RE = re.compile(r"^/api/v1/calendar-layers/([a-z0-9-]{1,40})/games/([a-z0-9-]{1,80})$")
LAYER_ANNOTATIONS_RE = re.compile(r"^/api/v1/calendar-layers/([a-z0-9-]{1,40})/games/([a-z0-9-]{1,80})/annotations$")
LAYER_SYNC_RE = re.compile(r"^/api/v1/calendar-layers/([a-z0-9-]{1,40})/sync$")
RECORD_REGISTER_RE = re.compile(r"^/api/v1/records/registers/([A-Za-z0-9._-]+\.csv)$")
VISION_MAX_JSON = mi.VISION_ORIGINAL_MAX_BYTES + (mi.VISION_INFERENCE_MAX_BYTES * 2) + 16_384


class AppState:
    def __init__(
        self,
        *,
        db_path: str | Path,
        credential: str,
        host: str,
        port: int,
        external_origin: str | None = None,
        release_id: str = "local-dev",
        runtime_mode: str = "local",
        workspace_mode: str = "local_development",
        workspace_label: str = "LOCAL DEVELOPMENT · SYNTHETIC DATA",
        owner_credential: str | None = None,
        session_ttl_seconds: int = 12 * 60 * 60,
        hermes_bridge_secret: str | None = None,
        hermes_embed_origins: frozenset[str] | None = None,
    ):
        self.db_path = Path(db_path)
        self.credential = credential
        self.host = host
        self.port = port
        self.external_origin = external_origin
        self.release_id = release_id
        self.runtime_mode = runtime_mode
        self.workspace_mode = workspace_mode
        self.workspace_label = workspace_label
        self.owner_credential = owner_credential
        self.session_ttl_seconds = session_ttl_seconds
        self.hermes_bridge_secret = hermes_bridge_secret
        self.hermes_embed_origins = hermes_embed_origins or frozenset()
        self.lock = threading.RLock()
        self.chief_events = threading.Condition(self.lock)
        self.chief_epoch = uuid.uuid4().hex
        self.chief_revision = 0
        self.chief_worker_lease = None
        self.chief_worker_error = None
        self.chief_waiters = 0
        self.machine = mi.MachineRuntime()

def create_app_state(
    *,
    db_path: str | Path | None = None,
    credential: str | None = None,
    host: str | None = None,
    port: int | None = None,
    environ: dict[str, str] | None = None,
) -> AppState:
    env = environ if environ is not None else os.environ
    cred = credential if credential is not None else load_credential(env)
    bind_host = host if host is not None else env.get("BIGGY_WORKSPACE_HOST", "127.0.0.1")
    # Default: IPv4 loopback only. Explicit BIGGY_WORKSPACE_ALLOW_PRIVATE_BIND opt-in
    # permits one RFC1918 or Tailscale 100.64.0.0/10 address. Wildcard/public refused.
    # ::1 remains unsupported (AF_INET6 + bracketed Origins not claimed).
    bind_host = validate_bind_host(
        bind_host,
        allow_private_bind=private_bind_opt_in_enabled(env),
    )
    bind_port = port if port is not None else int(env.get("BIGGY_WORKSPACE_PORT", "8765"))
    path = db_path if db_path is not None else env.get("BIGGY_WORKSPACE_DB", "state/workspace.sqlite3")
    external_origin = load_external_origin(env)
    runtime_mode = load_runtime_mode(env)
    release_id = load_release_identity(env, mode=runtime_mode)
    identity = load_workspace_identity(env, runtime_mode=runtime_mode)
    owner_credential = load_owner_credential(env)
    session_ttl_seconds = load_session_ttl_seconds(env)
    hermes_bridge_secret = load_hermes_bridge_secret(env)
    hermes_embed_origins = load_hermes_embed_origins(env)
    return AppState(
        db_path=path,
        credential=cred,
        host=bind_host,
        port=bind_port,
        external_origin=external_origin,
        release_id=release_id,
        runtime_mode=runtime_mode,
        workspace_mode=identity["mode"],
        workspace_label=identity["label"],
        owner_credential=owner_credential,
        session_ttl_seconds=session_ttl_seconds,
        hermes_bridge_secret=hermes_bridge_secret,
        hermes_embed_origins=hermes_embed_origins,
    )


def make_handler(state: AppState):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, fmt: str, *args: Any) -> None:
            # Quiet default logging; tests assert behavior, not console noise.
            return

        def do_GET(self) -> None:  # noqa: N802
            self._dispatch("GET")

        def do_POST(self) -> None:  # noqa: N802
            self._dispatch("POST")

        def do_PATCH(self) -> None:  # noqa: N802
            self._dispatch("PATCH")

        def do_PUT(self) -> None:  # noqa: N802
            self._dispatch("PUT")

        def do_DELETE(self) -> None:  # noqa: N802
            self._dispatch("DELETE")

        def do_OPTIONS(self) -> None:  # noqa: N802
            self.send_response(HTTPStatus.NO_CONTENT)
            self._cors_headers()
            self.end_headers()

        def _dispatch(self, method: str) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            try:
                if method == "GET" and path == "/health":
                    return self._json(HTTPStatus.OK, {"status": "ok", "service": "biggy-workspace-local"})
                if method == "GET" and path in {"/", "/index.html"}:
                    return self._static("index.html")
                if method == "GET" and path.startswith("/static/"):
                    return self._static(path[len("/static/") :])

                if path.startswith("/api/"):
                    if method == "POST" and path == "/api/v1/session/hermes-bridge":
                        return self._session_hermes_bridge()
                    session_public = (
                        (method == "GET" and path == "/api/v1/session")
                        or (
                            method == "POST"
                            and path
                            in {
                                "/api/v1/session/login",
                                "/api/v1/session/setup",
                                "/api/v1/session/logout",
                            }
                        )
                    )
                    if session_public:
                        if method != "GET" and not self._mutation_origin_ok():
                            return self._json(HTTPStatus.FORBIDDEN, {"error": "origin_refused"})
                    else:
                        if not self._authorized():
                            return self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                        if method in {"POST", "PATCH", "PUT", "DELETE"} and not self._mutation_origin_ok():
                            return self._json(HTTPStatus.FORBIDDEN, {"error": "origin_refused"})

                if method == "GET" and path == "/api/v1/session":
                    return self._session_probe()
                if method == "POST" and path == "/api/v1/session/login":
                    return self._session_login()
                if method == "POST" and path == "/api/v1/session/setup":
                    return self._session_setup()
                if method == "POST" and path == "/api/v1/session/logout":
                    return self._session_logout()
                if method == "GET" and path == "/api/v1/health/detail":
                    return self._health_detail()
                if method == "GET" and path == "/api/v1/today":
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK,
                            self._with_workspace_identity(store.today()),
                        )
                    )
                if method == "GET" and path == "/api/v1/planner":
                    return self._planner(parsed.query)
                if path.startswith("/api/v1/calendar-layers"):
                    return self._calendar_layers(method, path, parsed.query)
                if method == "POST" and path == "/api/v1/commands":
                    body = self._read_json()
                    command = body.get("command") if isinstance(body, dict) else None
                    if command in OWNER_SESSION_COMMANDS and not self._owner_session_authorized():
                        return self._json(
                            HTTPStatus.UNAUTHORIZED, {"error": "owner_session_required"}
                        )
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK,
                            dispatch_command(store, body, runtime=state.machine),
                        )
                    )
                if method == "GET" and path == "/api/v1/ai":
                    # Bounded inventory probe only — never blocks planner refresh.
                    return self._json(
                        HTTPStatus.OK,
                        {
                            "ai": adapters.observe_ai_health(),
                            "senses": adapters.senses_status(state.machine),
                        },
                    )
                if method == "POST" and path == "/api/v1/vision/analyze":
                    if not self._owner_session_authorized():
                        return self._json(HTTPStatus.UNAUTHORIZED, {"error": "owner_session_required"})
                    return self._vision_analyze()
                if method == "GET" and path == "/api/v1/vision/capability":
                    return self._json(HTTPStatus.OK, {"capability": mi.vision_capability_status()})
                evidence_original = EVIDENCE_ORIGINAL_RE.match(path)
                if method == "GET" and evidence_original:
                    return self._with_store(
                        lambda store: self._evidence_original(store, evidence_original.group(1))
                    )
                evidence_analysis = EVIDENCE_ANALYSIS_RE.match(path)
                if method == "GET" and evidence_analysis:
                    return self._with_store(
                        lambda store: self._evidence_analysis_text(
                            store, evidence_analysis.group(1)
                        )
                    )
                evidence_meta = EVIDENCE_ID_RE.match(path)
                if method == "GET" and evidence_meta:
                    return self._with_store(
                        lambda store: self._evidence_meta(store, evidence_meta.group(1))
                    )
                if method == "GET" and path == "/api/v1/evidence":
                    qs = parse_qs(urlparse(self.path).query)
                    task_id = (qs.get("task_id") or [None])[0]
                    if not isinstance(task_id, str) or not task_id:
                        raise ValidationError("task_id query is required")
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK,
                            {"artifacts": evidence_mod.list_evidence_for_task(store, task_id)},
                        )
                    )
                if method == "GET" and path == "/api/v1/control/audit":
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK, {"audit": store.list_control_audit(50)}
                        )
                    )
                if method == "POST" and path == "/api/v1/capture":
                    body = self._read_json()
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.CREATED, {"task": store.capture(body)})
                    )
                if path.startswith('/api/v1/shared/'):
                    return self._shared_authority(method,path,parsed.query)
                if method == "GET" and path == "/api/v1/tasks":
                    return self._with_store(lambda store: self._json(HTTPStatus.OK, {"tasks": store.list_tasks()}))
                if method == "POST" and path == "/api/v1/tasks":
                    body = self._read_json()
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.CREATED, {"task": store.create_task(body)})
                    )
                match = TASK_ID_RE.match(path)
                if method == "PATCH" and match:
                    body = self._read_json()
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK, {"task": store.update_task(match.group(1), body)}
                        )
                    )
                if method == "GET" and path == "/api/v1/projects":
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.OK, {"projects": store.list_projects()})
                    )
                if method == "POST" and path == "/api/v1/projects":
                    body = self._read_json()
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.CREATED, {"project": store.create_project(body)})
                    )
                match = PROJECT_ID_RE.match(path)
                if method == "PATCH" and match:
                    body = self._read_json()
                    return self._with_store(
                        lambda store: self._json(
                            HTTPStatus.OK, {"project": store.update_project(match.group(1), body)}
                        )
                    )
                if method == "GET" and path == "/api/v1/activity":
                    limit = self._parse_activity_limit(parsed.query)
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.OK, {"activity": store.list_activity(limit)})
                    )
                if method == "GET" and path == "/api/v1/jobs":
                    return self._with_store(lambda store: self._json(HTTPStatus.OK, {"jobs": store.list_jobs()}))
                if method == "POST" and path == "/api/v1/jobs":
                    body = self._read_json()
                    return self._with_store(lambda store: self._create_job_response(store, body))
                if method == "POST" and path == "/api/v1/jobs/worker/run":
                    body = self._read_json()
                    return self._with_store(lambda store: self._run_offline_worker(store, body))
                match = JOB_ID_RE.match(path)
                if method == "GET" and match:
                    return self._with_store(
                        lambda store: self._json(HTTPStatus.OK, {"job": store.get_job(match.group(1))})
                    )
                if path == "/api/v1/chief-outbox" or path.startswith("/api/v1/chief-outbox/"):
                    return self._chief_outbox(method, path, parsed.query)
                if method == "GET" and path == "/api/v1/records":
                    return self._records_list()
                register_match = RECORD_REGISTER_RE.match(path)
                if method == "GET" and register_match:
                    return self._records_register(register_match.group(1))
                if method == "GET" and path == "/api/v1/records/documents":
                    return self._records_document(parsed.query)
                return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            except RecordsUnreadableError:
                return self._json(
                    HTTPStatus.SERVICE_UNAVAILABLE, {"error": "records_unreadable"}
                )
            except ValidationError as exc:
                return self._json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
            except ConflictError as exc:
                return self._json(HTTPStatus.CONFLICT, {"error": str(exc)})
            except NotFoundError as exc:
                return self._json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
            except json.JSONDecodeError:
                return self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_json"})
            except Exception:
                return self._json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": "internal_error"})

        def _chief_outbox(self, method: str, path: str, query: str = "") -> None:
            """Retained owner-only Chief records; active connection retired."""
            if not self._owner_session_authorized():
                return self._json(HTTPStatus.UNAUTHORIZED, {"error": "owner_session_required"})
            if method != "GET":
                self.close_connection = True
                return self._json(HTTPStatus.GONE, {"error": "chief_connection_retired", "auto_resend": False})
            if path == "/api/v1/chief-outbox/connection":
                identity = chief_connection_metadata()
                identity.update(transport="owner_outbox", dispatcher_verified=False, send_available=False,
                                state="disconnected", reason="Chief GUI connection retired; retained history only")
                identity["worker_lease"] = {"state": "unavailable", "relay_id": None, "remaining_ms": 0,
                    "expires_after_ms": 5000, "verification": "owner_reported_presence_only", "phase": "stopped", "error": "chief_connection_retired"}
                return self._json(HTTPStatus.OK, identity)
            if path == "/api/v1/chief-outbox/events":
                return self._json(HTTPStatus.GONE, {"error": "chief_connection_retired", "auto_resend": False})
            with state.lock:
                with open_db(state.db_path) as conn:
                    box = ChiefOutbox(conn)
                    if path == "/api/v1/chief-outbox":
                        task_id = (parse_qs(query or "").get("task_id") or [None])[0]
                        data = box.conversation_for_task(task_id) if task_id else {"requests": box.list_requests()}
                        return self._json(HTTPStatus.OK, data)
                    get_one = CHIEF_OUTBOX_ID_RE.match(path)
                    if get_one:
                        return self._json(HTTPStatus.OK, {"request": box.get(get_one.group(1))})
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def _authorized(self) -> bool:
            token = extract_bearer(self.headers)
            if credential_matches(token, state.credential):
                return True
            session = extract_session_token(self.headers)
            if not session:
                return False
            with state.lock:
                with open_db(state.db_path) as conn:
                    return session_valid(conn, session)

        def _session_cookie(self, token: str | None, *, clear: bool = False) -> str:
            return format_session_cookie(
                token,
                max_age=0 if clear else state.session_ttl_seconds,
                secure=bool(state.external_origin),
                clear=clear,
            )

        def _session_probe(self) -> None:
            session = extract_session_token(self.headers)
            with state.lock:
                with open_db(state.db_path) as conn:
                    current = session_state(conn, session)
            return self._json(HTTPStatus.OK, {"state": current})

        def _session_login(self) -> None:
            body = self._read_json()
            password = body.get("password")
            if not isinstance(password, str):
                password = ""
            with state.lock:
                with open_db(state.db_path) as conn:
                    if not owner_configured(conn):
                        return self._json(HTTPStatus.CONFLICT, {"error": "setup_required"})
                    if not authenticate_owner(conn, password):
                        return self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
                    token = create_session(conn, ttl_seconds=state.session_ttl_seconds)
            return self._json(
                HTTPStatus.OK,
                {"state": "authenticated"},
                extra_headers=[("Set-Cookie", self._session_cookie(token))],
            )

        def _session_setup(self) -> None:
            body = self._read_json()
            password = body.get("password")
            if not isinstance(password, str):
                raise ValidationError("owner password must be a non-empty secret")
            try:
                validate_owner_password_value(password)
            except AuthConfigError as exc:
                raise ValidationError(str(exc)) from exc
            with state.lock:
                with open_db(state.db_path) as conn:
                    setup_owner_password(conn, password)
                    token = create_session(conn, ttl_seconds=state.session_ttl_seconds)
            return self._json(
                HTTPStatus.OK,
                {"state": "authenticated"},
                extra_headers=[("Set-Cookie", self._session_cookie(token))],
            )

        def _session_logout(self) -> None:
            session = extract_session_token(self.headers)
            with state.lock:
                with open_db(state.db_path) as conn:
                    revoke_session(conn, session)
            return self._json(
                HTTPStatus.OK,
                {"state": "unauthenticated"},
                extra_headers=[("Set-Cookie", self._session_cookie(None, clear=True))],
            )

        def _session_hermes_bridge(self) -> None:
            """Mint a short-lived owner session for an authenticated Hermes GUI proxy.

            Server-to-server only. Bearer must be the Hermes bridge secret — never
            the owner password and never the developer API credential. Session token
            is returned in the JSON body for Hermes to inject upstream; it must not
            appear in browser URLs or client logs.
            """
            if not state.hermes_bridge_secret:
                return self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "bridge_not_configured"})
            token = extract_bearer(self.headers)
            if not credential_matches(token, state.hermes_bridge_secret):
                return self._json(HTTPStatus.UNAUTHORIZED, {"error": "unauthorized"})
            # Reject foreign Origin/Referer; allow absent (S2S) or allowlisted embed/external.
            origin = self.headers.get("Origin")
            referer = self.headers.get("Referer")
            if origin or referer:
                if not self._mutation_origin_ok():
                    return self._json(HTTPStatus.FORBIDDEN, {"error": "origin_refused"})
            with state.lock:
                with open_db(state.db_path) as conn:
                    if not owner_configured(conn):
                        return self._json(HTTPStatus.CONFLICT, {"error": "setup_required"})
                    session_token = create_session(conn, ttl_seconds=state.session_ttl_seconds)
            return self._json(
                HTTPStatus.OK,
                {
                    "state": "authenticated",
                    "session_token": session_token,
                    "ttl_seconds": state.session_ttl_seconds,
                },
            )

        def _mutation_origin_ok(self) -> bool:
            """Allow matching Origin/Referer; api client marker only when both are absent."""
            if origin_allowed(
                self.headers,
                host=state.host,
                port=state.port,
                external_origin=state.external_origin,
                extra_origins=state.hermes_embed_origins,
            ):
                return True
            origin = self.headers.get("Origin")
            referer = self.headers.get("Referer")
            # Explicit foreign Origin/Referer must never be overridden by X-Biggy-Client.
            if origin or referer:
                return False
            return self.headers.get("X-Biggy-Client") == "api"

        def _records_list(self) -> None:
            records_dir = records_dir_from_env(os.environ)
            if records_dir is None:
                return self._json(
                    HTTPStatus.OK, {"records": None, "state": "not_configured"}
                )
            try:
                if not records_dir.is_dir():
                    return self._json(HTTPStatus.OK, {"records": [], "state": "missing"})
                views = records_dir / "Views"
                if not views.is_dir():
                    return self._json(HTTPStatus.OK, {"records": [], "state": "missing"})
                items = list_registers(records_dir)
            except RecordsUnreadableError:
                raise
            except PermissionError as exc:
                raise RecordsUnreadableError("records_unreadable") from exc
            except ValueError as exc:
                raise ValidationError("invalid_records_path") from exc
            if not items:
                return self._json(HTTPStatus.OK, {"records": [], "state": "empty"})
            return self._json(HTTPStatus.OK, {"records": items, "state": "ready"})

        def _records_register(self, name: str) -> None:
            records_dir = records_dir_from_env(os.environ)
            if records_dir is None:
                raise NotFoundError("not_found")
            try:
                payload = read_register(records_dir, name)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            except FileNotFoundError as exc:
                raise NotFoundError("not_found") from exc
            except PermissionError as exc:
                raise RecordsUnreadableError("records_unreadable") from exc
            return self._json(HTTPStatus.OK, payload)

        def _records_document(self, query: str) -> None:
            qs = parse_qs(query)
            rel = (qs.get("path") or [None])[0]
            if not isinstance(rel, str) or not rel:
                raise ValidationError("path query is required")
            records_dir = records_dir_from_env(os.environ)
            if records_dir is None:
                raise NotFoundError("not_found")
            try:
                payload = read_document(records_dir, rel)
            except ValueError as exc:
                raise ValidationError(str(exc)) from exc
            except FileNotFoundError as exc:
                raise NotFoundError("not_found") from exc
            except PermissionError as exc:
                raise RecordsUnreadableError("records_unreadable") from exc
            return self._json(HTTPStatus.OK, payload)

        def _parse_activity_limit(self, query: str) -> int:
            qs = parse_qs(query)
            raw = qs.get("limit", ["50"])[0]
            try:
                limit = int(raw)
            except (TypeError, ValueError) as exc:
                raise ValidationError("invalid_activity_limit") from exc
            if limit < 1 or limit > 200:
                raise ValidationError("invalid_activity_limit")
            return limit

        def _planner(self, query: str) -> None:
            qs = parse_qs(query)
            on = qs.get("date", [None])[0]
            view = qs.get("view", ["day"])[0]
            if on is None:
                on = datetime.now(timezone.utc).date().isoformat()
            if view not in ("day", "week", "month"):
                raise ValidationError("Invalid planner view")

            def _build(store: WorkspaceStore):
                payload = self._with_workspace_identity(store.planner(on=on, view=view))
                version = store.conn.execute(
                    "SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations"
                ).fetchone()["v"]
                observed = (
                    datetime.now(timezone.utc)
                    .replace(microsecond=0)
                    .isoformat()
                    .replace("+00:00", "Z")
                )
                db_fresh = classify_freshness(
                    configured=True,
                    last_verified_at=observed,
                    now=datetime.now(timezone.utc),
                    stale_after_seconds=300,
                )
                payload["health"] = {
                    "database": {
                        "state": db_fresh["state"],
                        "last_verified_at": db_fresh["last_verified_at"],
                        "schema_version": int(version),
                        "path_kind": "local_file",
                    },
                    "worker": store.worker_health(),
                    "integrations": adapters.planner_integrations(),
                    "senses": adapters.senses_status(state.machine),
                }
                return self._json(HTTPStatus.OK, payload)

            return self._with_store(_build)

        def _calendar_layers(self, method: str, path: str, query: str) -> None:
            db = state.db_path
            if method == "GET" and path == "/api/v1/calendar-layers":
                with state.lock:
                    return self._json(HTTPStatus.OK, {"layers": calendar_layers.list_layers(db)})
            match = LAYER_GAMES_RE.match(path)
            if method == "GET" and match:
                qs = parse_qs(query)
                start = (qs.get("start") or [None])[0]
                end = (qs.get("end") or [None])[0]
                with state.lock:
                    games = calendar_layers.list_games(db, match.group(1), start, end)
                return self._json(HTTPStatus.OK, {"layer": match.group(1), "games": games})
            match = LAYER_GAME_RE.match(path)
            if method == "GET" and match:
                with state.lock:
                    game = calendar_layers.get_game(db, match.group(1), match.group(2))
                return self._json(HTTPStatus.OK, {"game": game})
            match = LAYER_SYNC_RE.match(path)
            if method == "POST" and match:
                body = self._read_json()
                with state.lock:
                    result = calendar_layers.sync_feed(db, match.group(1), body.get("feed"))
                return self._json(HTTPStatus.OK, result)
            match = LAYER_ANNOTATIONS_RE.match(path)
            if method == "PATCH" and match:
                body = self._read_json()
                actor = "owner_session" if self._owner_session_authorized() else "api"
                with state.lock:
                    game = calendar_layers.set_annotations(db, match.group(1), match.group(2), body, actor)
                return self._json(HTTPStatus.OK, {"game": game})
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})

        def _shared_authority(self,method,path,query):
            from biggy_workspace.shared_authority import WorkspaceAuthority,canonical
            import hashlib
            if not self._owner_session_authorized():
                return self._json(HTTPStatus.UNAUTHORIZED,{'error':'owner_session_required'})
            values=parse_qs(query or '',keep_blank_values=True)
            if any(len(v)!=1 for v in values.values()):raise ValidationError('Duplicate shared query')
            with state.lock:
                with open_db(state.db_path) as conn:
                    authority=WorkspaceAuthority(conn)
                    if method=='GET' and path=='/api/v1/shared/identity' and not values:
                        return self._json(HTTPStatus.OK,{'binding':authority.binding,'authority':'workspace','schema':9})
                    if method=='GET' and path=='/api/v1/shared/catalog':
                        if set(values)-{'limit','offset'}:raise ValidationError('Invalid catalog query')
                        return self._json(HTTPStatus.OK,authority.catalog(**{k:int(v[0]) for k,v in values.items()}))
                    if method=='GET' and path.startswith('/api/v1/shared/receipt/'):
                        if set(values)!={'namespace','payload_hash','authority_binding'} or values['authority_binding'][0]!=authority.binding:
                            raise ValidationError('Exact original authority receipt identity required')
                        operation=path.rsplit('/',1)[1];receipt=authority.receipt(operation)
                        if receipt is not None and (receipt['ref']['namespace']!=values['namespace'][0] or receipt['payload_hash']!=values['payload_hash'][0]):
                            return self._json(HTTPStatus.CONFLICT,{'state':'identity_mismatch','operation_id':operation,'resend':False})
                        return self._json(HTTPStatus.OK,receipt or {'state':'not_found','operation_id':operation,'resend':False})
                    if method=='POST' and path=='/api/v1/shared/action' and not values:
                        body=self._read_json()
                        try:result=authority.mutate(body)
                        except (ValidationError,ConflictError,NotFoundError) as error:
                            if conn.in_transaction:raise
                            return self._json(HTTPStatus.CONFLICT,{'state':'rejected','qualification':'authoritative_no_effect_refusal','operation_id':body.get('operation_id') if isinstance(body,dict) else None,'payload_hash':hashlib.sha256(canonical(body).encode()).hexdigest(),'binding':authority.binding,'error':str(error),'resend':False})
                        return self._json(HTTPStatus.OK,result)
            return self._json(HTTPStatus.NOT_FOUND,{'error':'Unknown shared route'})

        def _with_workspace_identity(self, payload: dict[str, Any]) -> dict[str, Any]:
            payload["mode"] = state.workspace_mode
            payload["label"] = state.workspace_label
            return payload

        def _with_store(self, fn):
            with state.lock:
                with open_db(state.db_path) as conn:
                    store = WorkspaceStore(conn)
                    return fn(store)

        def _owner_session_authorized(self) -> bool:
            session = extract_session_token(self.headers)
            if not session:
                return False
            with state.lock:
                with open_db(state.db_path) as conn:
                    return session_valid(conn, session)

        def _vision_analyze(self) -> None:
            import base64

            length = self._content_length()
            if length <= 0:
                raise ValidationError("Request body required")
            if length > VISION_MAX_JSON:
                self._drain_body(length)
                raise ValidationError("Request body too large")
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise ValidationError("invalid_json") from exc
            if not isinstance(data, dict):
                raise ValidationError("JSON body must be an object")
            content_type = data.get("content_type", "")
            image_b64 = data.get("image_base64", "")
            prompt = data.get("prompt", "Describe this frame briefly for the planner.")
            if not isinstance(content_type, str) or not isinstance(image_b64, str):
                raise ValidationError("content_type and image_base64 are required")
            try:
                image_bytes = base64.b64decode(image_b64, validate=True)
            except Exception as exc:
                raise ValidationError("Invalid image_base64") from exc
            inference_bytes = None
            if isinstance(data.get("inference_image_base64"), str) and data.get(
                "inference_image_base64"
            ):
                try:
                    inference_bytes = base64.b64decode(
                        data["inference_image_base64"], validate=True
                    )
                except Exception as exc:
                    raise ValidationError("Invalid inference_image_base64") from exc
            result = mi.analyze_vision_frame(
                content_type=content_type,
                image_bytes=image_bytes,
                prompt=prompt if isinstance(prompt, str) else "",
                source=data.get("source") if isinstance(data.get("source"), str) else None,
                captured_at=(
                    data.get("captured_at")
                    if isinstance(data.get("captured_at"), str)
                    else None
                ),
                host=data.get("host") if isinstance(data.get("host"), str) else None,
                inference_content_type=(
                    data.get("inference_content_type")
                    if isinstance(data.get("inference_content_type"), str)
                    else None
                ),
                inference_image_bytes=inference_bytes,
            )
            if result.get("available"):
                state.machine.set_sense(
                    "vision",
                    "on",
                    "Local vision text ready — save evidence or discard; frame not retained until save.",
                )
            else:
                state.machine.set_sense("vision", "unavailable", result.get("message") or "Unavailable")
            return self._json(HTTPStatus.OK, result)

        def _evidence_meta(self, store: WorkspaceStore, artifact_id: str) -> None:
            art = evidence_mod.get_evidence_artifact(store, artifact_id, include_bytes=False)
            if not art:
                raise NotFoundError("evidence not found")
            analyses = evidence_mod.list_analyses_for_artifact(store, artifact_id)
            return self._json(HTTPStatus.OK, {"artifact": art, "analyses": analyses})

        def _evidence_original(self, store: WorkspaceStore, artifact_id: str) -> None:
            art = evidence_mod.get_evidence_artifact(store, artifact_id, include_bytes=True)
            if not art:
                raise NotFoundError("evidence not found")
            raw = art["original_bytes"]
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", art["content_type"])
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Content-Disposition", f'inline; filename="{artifact_id}.png"')
            self.end_headers()
            self.wfile.write(raw)

        def _evidence_analysis_text(self, store: WorkspaceStore, artifact_id: str) -> None:
            """Latest saved analysis as text/plain for shared document viewer reopen."""
            art = evidence_mod.get_evidence_artifact(store, artifact_id, include_bytes=False)
            if not art:
                raise NotFoundError("evidence not found")
            analyses = evidence_mod.list_analyses_for_artifact(store, artifact_id)
            text_out = None
            for row in analyses:
                if row.get("available") and isinstance(row.get("text"), str) and row["text"].strip():
                    text_out = row["text"].strip()
                    break
            if not text_out:
                raise NotFoundError("analysis not found")
            raw = (text_out + "\n").encode("utf-8")
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "private, no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header(
                "Content-Disposition", f'inline; filename="{artifact_id}-analysis.txt"'
            )
            self.end_headers()
            self.wfile.write(raw)

        def _create_job_response(self, store: WorkspaceStore, body: dict[str, Any]) -> None:
            job, created = store.create_job(body)
            status = HTTPStatus.CREATED if created else HTTPStatus.OK
            return self._json(status, {"job": job})

        def _run_offline_worker(self, store: WorkspaceStore, body: dict[str, Any]) -> None:
            worker_id = body.get("worker_id") or "offline-local"
            if not isinstance(worker_id, str):
                raise ValidationError("Invalid worker_id")
            limit = body.get("limit", 25)
            if type(limit) is not int:
                raise ValidationError("Invalid limit")
            worker = OfflineWorker(store, worker_id=worker_id)
            processed = worker.run_once(limit=limit)
            return self._json(
                HTTPStatus.OK,
                {
                    "processed": len(processed),
                    "jobs": processed,
                    "worker": store.worker_health(),
                },
            )

        def _health_detail(self) -> None:
            with state.lock:
                with open_db(state.db_path) as conn:
                    version = conn.execute(
                        "SELECT COALESCE(MAX(version), 0) AS v FROM schema_migrations"
                    ).fetchone()["v"]
                    store = WorkspaceStore(conn)
                    worker = store.worker_health()
                    # Local DB open + schema read is a real observation for this process.
                    observed = (
                        datetime.now(timezone.utc)
                        .replace(microsecond=0)
                        .isoformat()
                        .replace("+00:00", "Z")
                    )
                    db_fresh = classify_freshness(
                        configured=True,
                        last_verified_at=observed,
                        now=datetime.now(timezone.utc),
                        stale_after_seconds=300,
                    )
            payload = {
                "status": "ok",
                "mode": state.workspace_mode,
                "label": state.workspace_label,
                "release": {
                    "id": state.release_id,
                    "runtime_mode": state.runtime_mode,
                },
                "bind": {"host": state.host, "port": state.port},
                "database": {
                    "state": db_fresh["state"],
                    "last_verified_at": db_fresh["last_verified_at"],
                    "schema_version": int(version),
                    "path_kind": "local_file",
                },
                "worker": worker,
                "integrations": adapters.integration_matrix(),
            }
            return self._json(HTTPStatus.OK, payload)

        def _drain_body(self, length: int) -> None:
            remaining = max(0, length)
            while remaining > 0:
                chunk = self.rfile.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)

        def _content_length(self) -> int:
            raw = self.headers.get("Content-Length", "0") or "0"
            try:
                length = int(raw)
            except (TypeError, ValueError) as exc:
                self.close_connection = True
                raise ValidationError("invalid_content_length") from exc
            if length < 0:
                self.close_connection = True
                raise ValidationError("invalid_content_length")
            return length

        def _read_json(self) -> dict[str, Any]:
            length = self._content_length()
            if length <= 0:
                return {}
            if length > 1_000_000:
                self._drain_body(length)
                raise ValidationError("Request body too large")
            raw = self.rfile.read(length)
            data = json.loads(raw.decode("utf-8"))
            if not isinstance(data, dict):
                raise ValidationError("JSON body must be an object")
            return data

        def _json(
            self,
            status: int,
            payload: dict[str, Any],
            extra_headers: list[tuple[str, str]] | None = None,
        ) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            if extra_headers:
                for name, value in extra_headers:
                    self.send_header(name, value)
            self._cors_headers()
            self.end_headers()
            self.wfile.write(body)

        def _static(self, name: str) -> None:
            safe = Path(name).name
            path = STATIC_DIR / safe
            if not path.is_file():
                return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
            data = path.read_bytes()
            ctype, _ = mimetypes.guess_type(str(path))
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", ctype or "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        def _cors_headers(self) -> None:
            # Same-origin UI; no wildcard CORS. Allow configured bind/loopback HTTP
            # plus optional exact BIGGY_WORKSPACE_EXTERNAL_ORIGIN. Never infer from
            # Host or X-Forwarded-* headers.
            origin = self.headers.get("Origin")
            allowed = {
                f"http://{state.host}:{state.port}",
                f"http://127.0.0.1:{state.port}",
                f"http://localhost:{state.port}",
            }
            if state.external_origin:
                allowed.add(state.external_origin)
            allowed.update(state.hermes_embed_origins)
            if origin in allowed:
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Headers", "Authorization, Content-Type, X-Biggy-Client")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS")

    return Handler


def serve(state: AppState | None = None, *, native_spool_dir=None, native_peer_id=None) -> ThreadingHTTPServer:
    app_state = state or create_app_state()
    # Ensure schema exists at startup. Seed a configured owner password when provided.
    with open_db(app_state.db_path) as conn:
        if app_state.owner_credential:
            seed_owner_password(conn, app_state.owner_credential)
    handler = make_handler(app_state)
    server = ThreadingHTTPServer((app_state.host, app_state.port), handler)
    server.app_state = app_state  # type: ignore[attr-defined]
    if native_spool_dir is not None or native_peer_id is not None:
        from biggy_workspace.private_spool import PrivateSpool
        try:
            spool = PrivateSpool(app_state, native_spool_dir, native_peer_id).start()
        except Exception:
            server.server_close()
            raise
        server.private_spool = spool
        original_close = server.server_close
        def close_with_spool():
            spool.close()
            original_close()
        server.server_close = close_with_spool
    return server
