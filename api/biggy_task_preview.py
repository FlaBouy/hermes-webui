"""Finite task-preview navigation under a root-enrolled session lease.

No lease registration endpoint. No arbitrary URL, selector, JavaScript, profile,
window, filesystem path or backend mutation is accepted from a model.
"""

from datetime import datetime, timezone
from pathlib import Path
from tempfile import mkdtemp
import hashlib
import json
import os
import re
import signal
import selectors
import shutil
import time
import stat
import subprocess

from api.core_source_contract import canonical_hash

DESTINATIONS = (
    "chat",
    "tasks",
    "kanban",
    "skills",
    "memory",
    "spaces",
    "profiles",
    "todos",
    "insights",
    "logs",
    "settings",
    "tools",
    "biggy_tools",
)
ADDED_DESTINATIONS = ('pa_phone', 'pa_travel', 'pa_planner', 'pa_calendar', 'pa_mail', 'pa_weather', 'pa_lodging', 'pa_meals', 'pa_entertainment', 'pa_fuel', 'pa_tasks', 'pa_notes', 'pa_alerts', 'settings_conversation', 'settings_appearance', 'settings_preferences', 'settings_providers', 'settings_plugins', 'settings_extensions', 'settings_system', 'settings_help', 'armory_catalog', 'armory_connections', 'armory_find', 'armory_custom', 'vision_menu')
DESTINATIONS = DESTINATIONS + ADDED_DESTINATIONS
_DESTINATION_LABELS = {x: x.replace('_', ' ').title() for x in DESTINATIONS}
PATTERN = re.compile(r'\AIn the task-owned preview, open (' + '|'.join(re.escape(x) for x in _DESTINATION_LABELS.values()) + r')\.?\Z', re.I)


def schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {"destination": {"type": "string", "enum": list(DESTINATIONS)}},
        "required": ["destination"],
    }


def validate_selection(value):
    if (
        not isinstance(value, dict)
        or set(value) != {"destination"}
        or value["destination"] not in DESTINATIONS
    ):
        raise ValueError("task_preview_selection_invalid")
    return dict(value)


def _lease(session_id):
    from api.biggy_gpt import _state_dir_path

    path = _state_dir_path(None) / "task-preview-leases.json"
    if not path.exists():
        return None
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        meta = os.fstat(fd)
        if (
            not stat.S_ISREG(meta.st_mode)
            or meta.st_uid != os.getuid()
            or stat.S_IMODE(meta.st_mode) & 0o077
            or meta.st_size > 32768
        ):
            raise ValueError("task_preview_lease_file_invalid")
        data = json.loads(os.read(fd, 32769))
    finally:
        os.close(fd)
    if (
        not isinstance(data, dict)
        or set(data) != {"schema", "leases"}
        or data["schema"] != 1
        or not isinstance(data["leases"], list)
    ):
        raise ValueError("task_preview_lease_registry_invalid")
    rows = [
        x
        for x in data["leases"]
        if isinstance(x, dict) and x.get("session_id") == session_id
    ]
    if not rows:
        return None
    if len(rows) != 1:
        raise ValueError("task_preview_lease_ambiguous")
    lease = rows[0]
    if (
        set(lease) != {"task_id", "session_id", "profile", "expires_at", "destinations"}
        or lease["profile"] != "biggy"
        or not re.fullmatch(r"[A-Z0-9]+(?:-[A-Z0-9]+)+", lease["task_id"])
        or not isinstance(lease["destinations"], list)
        or not lease["destinations"]
        or any(x not in DESTINATIONS for x in lease["destinations"])
        or len(set(lease["destinations"])) != len(lease["destinations"])
    ):
        raise ValueError("task_preview_lease_invalid")
    expires = datetime.fromisoformat(lease["expires_at"])
    if expires.tzinfo is None or datetime.now(timezone.utc) >= expires:
        raise ValueError("task_preview_lease_expired")
    return lease


def bind(handler, session, owner_text):
    match = PATTERN.fullmatch(owner_text) if isinstance(owner_text, str) else None
    if not match:
        return None
    from api.paperclip_attention_notifications import account_scope
    from api.biggy_rail_reads import _scope
    from api.models import get_session

    principal = account_scope(handler) if handler is not None else None
    if not principal:
        raise ValueError("task_preview_owner_required")
    scope = _scope(session)
    lease = _lease(scope[0])
    if lease is None:
        raise ValueError("task_preview_session_not_enrolled")
    requested = match.group(1).lower().replace(" ", "_")
    if requested not in lease["destinations"]:
        raise ValueError("task_preview_destination_not_enrolled")

    def assert_scope():
        if (
            account_scope(handler) != principal
            or _scope(session) != scope
            or _scope(get_session(scope[0])) != scope
            or _lease(scope[0]) != lease
        ):
            raise ValueError("task_preview_scope_changed")

    def finish(primary, binding, admission, native_receipt, selection):
        assert_scope()
        if validate_selection(selection) != {"destination": requested}:
            raise ValueError("task_preview_selection_mismatch")
        return execute(
            primary,
            binding,
            admission,
            native_receipt,
            selection,
            lease=lease,
            assert_scope=assert_scope,
        )

    return (
        "The current authenticated owner requests only task-owned isolated preview navigation. "
        'Select task_preview_navigation:{"destination":"'
        + requested
        + '"}; allowed_read_tools:[], '
        "delivery_presentation:text_only, structured_intent.needs_evidence:true, write_requested:false. "
        "Copy the original request verbatim. This changes only disposable browser presentation; "
        "backend data and owner desktop are unavailable. Await the actual preview observation. "
        "If the resumed schema lacks task_preview_navigation, emit full validated plan JSON before AGENT_TURN.",
        finish,
    )


BROWSER_PYTHON = Path("/Users/rick/hermes-webui/.venv/bin/python")


def _stop_owned_group(child):
    try:
        os.killpg(child.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    try:
        child.wait(timeout=3)
    except subprocess.TimeoutExpired:
        pass
    # Parent exit alone does not prove its browser descendants settled.
    try:
        os.killpg(child.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    child.wait(timeout=3)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        try:
            os.killpg(child.pid, 0)
        except ProcessLookupError:
            return
        time.sleep(0.02)
    raise RuntimeError("task_preview_process_group_unconfirmed")


def _capture_bounded(argv, env, *, timeout=90, limit=131072):
    child = subprocess.Popen(
        argv,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    selector = selectors.DefaultSelector()
    buffers = {}
    deadline = time.monotonic() + timeout
    try:
        for stream in (child.stdout, child.stderr):
            os.set_blocking(stream.fileno(), False)
            selector.register(stream, selectors.EVENT_READ)
            buffers[stream] = bytearray()
        while selector.get_map():
            if time.monotonic() > deadline:
                raise ValueError("task_preview_browser_timeout")
            for key, _ in selector.select(
                min(0.2, max(0, deadline - time.monotonic()))
            ):
                raw = os.read(key.fd, min(8192, limit - len(buffers[key.fileobj]) + 1))
                if not raw:
                    selector.unregister(key.fileobj)
                    continue
                buffers[key.fileobj].extend(raw)
                if len(buffers[key.fileobj]) > limit:
                    raise ValueError("task_preview_result_bound")
        child.wait(timeout=max(0.1, deadline - time.monotonic()))
        if child.returncode:
            raise ValueError("task_preview_browser_failed")
        return bytes(buffers[child.stdout])
    finally:
        try:
            try:
                _stop_owned_group(child)
            except BaseException as exc:
                raise RuntimeError("task_preview_process_group_unconfirmed") from exc
        finally:
            selector.close()
            child.stdout.close()
            child.stderr.close()


def _capture_browser(argv, env, area, *, timeout=90):
    # The parent owns this root even if a terminated child cannot run finally.
    area = Path(area).resolve(strict=True)
    info = area.stat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid():
        raise ValueError("task_preview_area_ownership")
    owned = Path(mkdtemp(prefix="browser-owned-", dir=area))
    identity = owned.stat()
    settled = True
    try:
        return _capture_bounded(argv, {**env, "TMPDIR": str(owned)}, timeout=timeout)
    except RuntimeError as exc:
        if str(exc) == "task_preview_process_group_unconfirmed":
            settled = False
        raise
    finally:
        current = owned.lstat()
        if (
            owned.is_symlink()
            or current.st_uid != os.getuid()
            or (current.st_dev, current.st_ino) != (identity.st_dev, identity.st_ino)
        ):
            # Preserve an unexpected replacement; never remove a foreign root.
            raise ValueError("task_preview_temp_root_changed")
        if settled:
            shutil.rmtree(owned)


def run_browser(selection, area):
    runner = Path(__file__).with_name("biggy_task_preview_browser.py")
    if not BROWSER_PYTHON.is_file() or not runner.is_file():
        raise ValueError("task_preview_runtime_unavailable")
    # One declared existing browser-only tool runtime; never fall back/install.
    env = {"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8", "HOME": str(Path.home())}
    raw = _capture_browser(
        [str(BROWSER_PYTHON), str(runner), str(area), selection["destination"]],
        env,
        area,
    )
    packet = json.loads(raw)
    if (
        packet.get("destination") != selection["destination"]
        or packet.get("closed") is not True
        or packet.get("backend_data") != "withheld"
    ):
        raise ValueError("task_preview_result_invalid")
    return packet


def execute(
    primary,
    binding,
    admission,
    native_receipt,
    selection,
    *,
    lease,
    assert_scope,
    runner=run_browser,
):
    from api.biggy_gpt import (
        _state_dir_path,
        begin_governed_handoff,
        consume_governed_handoff,
        _save,
    )

    validate_selection(selection)
    assert_scope()
    if (
        binding.get("session_id") != lease["session_id"]
        or binding.get("module_context") is not None
    ):
        raise ValueError("task_preview_binding_mismatch")
    root = _state_dir_path(None)
    rid = binding["request_id"]
    scope = "biggy:" + binding["session_id"]
    key = hashlib.sha256((scope + ":" + rid).encode()).hexdigest()
    area = root / "task-previews" / key
    area.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = area / "receipt.json"
    identity = {
        "schema": "biggy.native_task_preview.v1",
        "request_id": rid,
        "session_id": binding["session_id"],
        "task_id": lease["task_id"],
        "core_operation_id": admission["operation_id"],
        "core_admission_sha256": canonical_hash(admission),
        "native_output_receipt": native_receipt,
        "selection": selection,
        "lease_sha256": canonical_hash(lease),
    }
    if path.is_file():
        receipt = json.loads(path.read_text())
        if (
            any(receipt.get(k) != v for k, v in identity.items())
            or canonical_hash(receipt["observation"]) != receipt["observation_sha256"]
        ):
            raise ValueError("task_preview_receipt_binding_mismatch")
    else:
        begin_governed_handoff(rid, conversation_scope=scope, state_dir=root)
        if not consume_governed_handoff(rid, conversation_scope=scope, state_dir=root):
            raise ValueError("task_preview_original_result_unconfirmed")
        assert_scope()
        observation = runner(selection, area)
        assert_scope()
        receipt = {
            **identity,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "observation": observation,
            "observation_sha256": canonical_hash(observation),
        }
        _save(path, receipt)
    assert_scope()
    return {
        **primary,
        "reply": "Opened "
        + selection["destination"].replace("_", " ")
        + " in the task-owned isolated preview and verified the resulting presentation. Backend data was withheld. The disposable preview is now closed; this is not evidence of a change on Rick’s screen.",
        "agent_handoff": False,
        "execution_backend": "task_owned_browser_preview",
        "task_preview_receipt": receipt,
    }
