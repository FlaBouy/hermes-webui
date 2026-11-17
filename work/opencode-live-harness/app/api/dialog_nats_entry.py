"""Transport selection at the existing authenticated dialog's native callback.

The delivered receiver calls the original in-process callback, never HTTP, and
never changes its persona, native thread, tool plan or Core authorization.
"""

import copy
import hashlib
import json
import os
from pathlib import Path
import select
import subprocess
import time
import uuid

from .dialog_nats import SID, DIALOG_AUTHOR, canonical, sha, validate, private_write

CONFIG = Path("/Users/rick/.hermes/webui/dialog-nats/runtime.json")


def blocked(rid, reason):
    return dict(
        reply="Dialog transport needs reconciliation. Nothing was resent.",
        backend="gpt",
        delivery_state=reason,
        spoken_text="",
        suppress_speech=True,
        timing=dict(request_id=rid, lane="dialog_nats", delivery_state=reason),
    )


def load_config(path=CONFIG):
    if not path.exists():
        return None
    info = path.stat()
    if path.is_symlink() or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("private_runtime_required")
    config = json.loads(path.read_text())
    if (
        set(config)
        != {
            "schema",
            "enabled",
            "session_id",
            "python",
            "helper",
            "source_sha256",
            "receipt_root",
        }
        or config["schema"] != "dialog.nats.runtime.v1"
        or config["enabled"] is not True
        or config["session_id"] != SID
        or config["python"] != "/Users/rick/FleetCommsPOC/.venv/bin/python"
        or config["helper"] != "/Users/rick/hermes-webui/api/dialog_nats.py"
        or config["receipt_root"]
        != "/Users/rick/.hermes/webui/dialog-nats/normal-receipts"
        or hashlib.sha256(Path(config["helper"]).read_bytes()).hexdigest()
        != config["source_sha256"]
    ):
        raise ValueError("fixed_runtime_binding_required")
    return config


def bridge(config, envelope, receiver):
    """One subprocess; one actual NATS delivery; zero HTTP recursion."""
    correlation = envelope["request_id"]
    digest = sha(envelope)
    evidence = Path(config["receipt_root"]) / (correlation + ".transport.json")
    process = subprocess.Popen(
        [config["python"], "-I", config["helper"], "bridge", "--output", str(evidence)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
        bufsize=1,
        env={"PATH": "/usr/bin:/bin", "LANG": "en_US.UTF-8"},
        start_new_session=True,
    )
    delivered = False
    local_result = None
    start = time.monotonic()
    deadline = start + 110
    try:
        process.stdin.write(json.dumps(envelope) + "\n")
        process.stdin.flush()
        while time.monotonic() < deadline:
            # readline consumes complete helper records. The source-pinned helper
            # flushes complete JSON lines and never includes credentials.
            if not select.select(
                [process.stdout], [], [], min(1, max(0, deadline - time.monotonic()))
            )[0]:
                continue
            raw = process.stdout.readline(524289)
            if not raw or len(raw) > 524288:
                raise RuntimeError("helper_outcome_unknown")
            value = json.loads(raw)
            if value.get("event") == "delivered":
                if (
                    delivered
                    or value.get("request_id") != correlation
                    or value.get("input_sha256") != digest
                ):
                    raise RuntimeError("delivery_identity_unconfirmed")
                delivered = True
                local_result = (
                    receiver()
                )  # Exact existing GPT/Core callback; no request redispatch.
                if (
                    not isinstance(local_result, dict)
                    or len(canonical(local_result)) > 240000
                ):
                    raise RuntimeError("bounded_original_result_required")
                process.stdin.write(
                    json.dumps(
                        dict(
                            request_id=correlation,
                            input_sha256=digest,
                            result=local_result,
                        )
                    )
                    + "\n"
                )
                process.stdin.flush()
            elif value.get("event") == "finished":
                report = value.get("report", {})
                rows = report.get("receipts", [])
                if report.get("state") != "completed":
                    raise RuntimeError("transport_completion_unknown")
                ack = next((r for r in rows if r.get("status") == "ACKNOWLEDGED"), None)
                final = next((r for r in rows if r.get("status") == "COMPLETED"), None)
                if (
                    not ack
                    or not final
                    or any(
                        r.get("request_id") != correlation
                        or r.get("input_sha256") != digest
                        or r.get("sender") != "biggy_dialog_backend_v1"
                        or r.get("recipient") != "chief_dialog_relay_v1"
                        for r in [ack, final]
                    )
                ):
                    raise RuntimeError("receipt_identity_unconfirmed")
                if envelope["operation"] == "communications_check":
                    if (
                        delivered
                        or final.get("model_invoked") is not False
                        or final.get("result") != "transport_pong"
                    ):
                        raise RuntimeError("status_model_boundary_violation")
                    result = dict(
                        reply="transport_pong",
                        backend="nats_communications",
                        delivery_state="completed",
                        timing={
                            "request_id": envelope.get(
                                "application_request_id", correlation
                            ),
                            "lane": "nats_communications",
                        },
                    )
                else:
                    if not delivered or sha(final.get("result")) != sha(local_result):
                        raise RuntimeError("result_identity_unconfirmed")
                    result = copy.deepcopy(local_result)
                result.setdefault("timing", {})["dialog_transport"] = {
                    "kind": "restricted_nats_service_relay",
                    "correlation_id": correlation,
                    "ack_receipt_id": ack["message_id"],
                    "completion_receipt_id": final["message_id"],
                    "ack_ms": ack["received_elapsed_ms"],
                    "full_ms": report["full_elapsed_ms"],
                    "receiver_elapsed_ms": final.get(
                        "receiver_elapsed_ms", final.get("dialog_http_elapsed_ms")
                    ),
                    "native_chief_tool": False,
                    "normal_dialog_entry": True,
                }
                return result
            else:
                raise RuntimeError("helper_protocol_unconfirmed")
        raise TimeoutError("dialog_transport_deadline")
    finally:
        try:
            process.stdin.close()
        except (OSError, ValueError):
            pass
        try:
            process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
        process.stdout.close()


def route_existing(
    session,
    message,
    kwargs,
    original,
    *,
    operation="dialog_message",
    config_loader=None,
    runner=None,
):
    """Only the existing configured dialog session opts into this transport."""
    if (
        getattr(session, "profile", None) != "biggy"
        or getattr(session, "session_id", None) != SID
    ):
        if operation != "dialog_message":
            return blocked(
                kwargs.get("conversation_request_id"),
                "dialog_nats_recipient_not_allowed",
            )
        return original()
    config_loader = config_loader or load_config
    runner = runner or bridge
    rid = kwargs.get("conversation_request_id")
    try:
        config = config_loader()
    except (ValueError, OSError, TypeError, KeyError):
        return blocked(rid, "dialog_nats_configuration_unqualified")
    if config is None:
        if operation != "dialog_message":
            return blocked(rid, "dialog_nats_not_enabled")
        return original()
    if (
        operation not in {"dialog_message", "communications_check"}
        or not isinstance(rid, str)
        or not 0 < len(rid) <= 200
        or not isinstance(message, str)
        or not message.strip()
        or len(message) > 8000
        or operation == "communications_check"
        and message != "transport_ping"
    ):
        return blocked(rid, "dialog_nats_request_rejected")
    request_hash = sha(
        dict(session_id=SID, request_id=rid, message=message, operation=operation)
    )
    root = Path(config["receipt_root"])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if root.is_symlink() or root.stat().st_mode & 0o077:
        return blocked(rid, "dialog_nats_receipt_root_unqualified")
    key = hashlib.sha256(rid.encode()).hexdigest()
    record_path = root / (key + ".request.json")
    # Request/correlation is reserved before helper creation or publish.
    correlation = str(uuid.uuid4())
    record = dict(
        request_id=rid,
        session_id=SID,
        input_sha256=request_hash,
        state="reserved",
        correlation_id=correlation,
    )
    try:
        private_write(record_path, record)
    except FileExistsError:
        try:
            old = json.loads(record_path.read_text())
        except (OSError, ValueError):
            return blocked(rid, "dialog_nats_receipt_unknown")
        if (
            old.get("request_id") != rid
            or old.get("session_id") != SID
            or old.get("input_sha256") != request_hash
        ):
            return blocked(rid, "dialog_nats_request_identity_conflict")
        return (
            copy.deepcopy(old["result"])
            if old.get("state") == "completed"
            else blocked(rid, "dialog_nats_outcome_unknown_no_retry")
        )
    envelope = dict(
        schema="dialog.nats.request.v1",
        request_id=correlation,
        operation=operation,
        sender="chief_dialog_relay_v1",
        recipient="biggy_dialog_backend_v1",
        session_id=SID,
        author=DIALOG_AUTHOR,
        message=message,
        issued_at=time.time(),
    )
    try:
        validate(envelope)
        result = runner(config, envelope, original)
        if not isinstance(result, dict):
            raise RuntimeError("original_result_unconfirmed")
        if operation == "communications_check":
            result["timing"]["request_id"] = rid
        record.update(state="completed", result=result)
    except Exception as exc:
        record.update(state="unknown", error_type=type(exc).__name__)
        result = blocked(rid, "dialog_nats_outcome_unknown_no_retry")
    temporary = record_path.with_suffix(".tmp")
    with temporary.open("x") as output:
        json.dump(record, output)
        output.flush()
        os.fsync(output.fileno())
    temporary.chmod(0o600)
    os.replace(temporary, record_path)
    return result
