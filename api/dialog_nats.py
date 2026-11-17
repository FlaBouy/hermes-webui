"""Bounded service-relay adapter for the EXISTING Coordinator–Biggy dialog.

No daemon, GUI controls, worker dispatch or model/authorization selection.
One operation opens two exact-subject service connections, then closes both.
"""

import argparse
import asyncio
from datetime import datetime, UTC
import hashlib
import json
import os
from pathlib import Path
import time
import uuid
from urllib.request import Request, urlopen

REQUEST = "fleet.task.BIGGY_DIALOG"
REPLY = "fleet.receipt.CHIEF_DIALOG"
SID = "2b2f43a33884"
CONFIG = Path("/Users/rick/.hermes/webui/dialog-nats")
AUTHOR = {
    "source_thread_id": "01a15ac9-a650-7031-af57-a00b50d1b0f5",
    "logical_chief": "01a1024e-59d3-759b-bd36-ff88ecba600e",
    "executor_task": "01a1742e-4984-74bd-9c0b-3e66d5f3b0fc",
}
DIALOG_AUTHOR = {
    "kind": "authenticated_existing_dialog",
    "session_id": SID,
    "profile": "biggy",
}
OPS = {"communications_check", "dialog_message"}


def utc():
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def private_write(path, value):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(value, f, indent=2)
        f.flush()
        os.fsync(f.fileno())


def identity(role):
    path = CONFIG / (role + ".json")
    info = path.stat()
    if path.is_symlink() or info.st_mode & 0o077 or info.st_uid != os.getuid():
        raise PermissionError("private_identity_required")
    value = json.loads(path.read_text())
    expected = {
        "chief": ("chief_dialog_relay_v1", [REQUEST], [REPLY]),
        "biggy": ("biggy_dialog_backend_v1", [REPLY], [REQUEST]),
    }[role]
    if (
        value.get("schema") != "dialog-nats.identity.v1"
        or value.get("role") != role
        or (value.get("username"), value.get("publish"), value.get("subscribe"))
        != expected
        or value.get("broker") != "nats://100.110.47.3:4222"
        or not value.get("password")
    ):
        raise PermissionError("exact_identity_scope_required")
    return value


def validate(envelope, *, now=None):
    fields = {
        "schema",
        "request_id",
        "operation",
        "sender",
        "recipient",
        "session_id",
        "author",
        "message",
        "issued_at",
    }
    if not isinstance(envelope, dict) or set(envelope) != fields:
        raise ValueError("exact_envelope_required")
    if (
        envelope["schema"] != "dialog.nats.request.v1"
        or envelope["sender"] != "chief_dialog_relay_v1"
        or envelope["recipient"] != "biggy_dialog_backend_v1"
        or envelope["session_id"] != SID
        or envelope["author"] not in (AUTHOR, DIALOG_AUTHOR)
        or envelope["operation"] not in OPS
    ):
        raise ValueError("operation_or_identity_not_allowed")
    if str(uuid.UUID(envelope["request_id"])) != envelope["request_id"]:
        raise ValueError("canonical_request_uuid_required")
    if (
        not isinstance(envelope["message"], str)
        or not 0 < len(envelope["message"]) <= 8000
    ):
        raise ValueError("bounded_message_required")
    if (
        envelope["operation"] == "communications_check"
        and envelope["message"] != "transport_ping"
    ):
        raise ValueError("fixed_status_message_required")
    if (
        type(envelope["issued_at"]) not in (int, float)
        or not 0 <= (time.time() if now is None else now) - envelope["issued_at"] <= 10
    ):
        raise ValueError("fresh_request_required")
    return envelope


async def connect(role, errors):
    import nats

    value = identity(role)

    async def err(exc):
        errors.append(
            {"role": role, "type": type(exc).__name__, "message": str(exc)[:250]}
        )

    return await nats.connect(
        value["broker"],
        user=value["username"],
        password=value["password"],
        name=value["username"],
        allow_reconnect=False,
        max_reconnect_attempts=0,
        connect_timeout=5,
        error_cb=err,
    )


def existing_dialog(envelope):
    # Reuse the existing owner-authenticated, fixed-loopback dialog and its GPT/Core routing.
    base = "http://127.0.0.1:8790"
    with urlopen(base + "/api/session?session_id=" + SID, timeout=8) as response:
        session = json.load(response)["session"]
    if (
        session.get("profile") != "biggy"
        or session.get("session_id") != SID
        or session.get("is_streaming")
        or session.get("active_stream_id")
        or session.get("pending_user_message")
    ):
        raise RuntimeError("existing_dialog_not_idle")
    message = (
        "[Master Chief coordinator] "
        + envelope["message"]
        + "\n\nRelay provenance: authored by existing Chief parent "
        + AUTHOR["source_thread_id"]
        + "; executed by Smedley task "
        + AUTHOR["executor_task"]
        + ". Sent through subject-restricted NATS service relays; not a native Chief tool call or new model identity."
    )
    request = Request(
        base + "/api/chat",
        data=json.dumps(
            {
                "session_id": SID,
                "request_id": envelope["request_id"],
                "message": message,
            }
        ).encode(),
        headers={"Content-Type": "application/json", "Origin": base},
        method="POST",
    )
    with urlopen(request, timeout=90) as response:
        value = json.load(response)
    timing = value.get("voice_timing") or {}
    if (
        value.get("session_id") != SID
        or timing.get("request_id") != envelope["request_id"]
        or value.get("delivery_state") != "completed"
    ):
        raise RuntimeError("dialog_response_not_correlated")
    return {
        k: value.get(k)
        for k in (
            "session_id",
            "reply",
            "answer",
            "backend",
            "delivery_state",
            "status",
            "voice_timing",
        )
    }


async def exchange(
    operation,
    message,
    output,
    *,
    negative_action=False,
    envelope_override=None,
    bridge=False,
):
    request_id = str(uuid.uuid4())
    errors = []
    receipts = []
    connections = []
    envelope = dict(
        schema="dialog.nats.request.v1",
        request_id=request_id,
        operation=operation,
        sender="chief_dialog_relay_v1",
        recipient="biggy_dialog_backend_v1",
        session_id=SID,
        author=AUTHOR,
        message=message,
        issued_at=time.time(),
    )
    if envelope_override is not None:
        envelope = envelope_override
        request_id = envelope["request_id"]
        operation = envelope["operation"]
    validate(envelope)
    if negative_action:
        envelope["operation"] = "production_dispatch"
    digest = sha(envelope)
    # Original-ID evidence is consumed before any publish; the CLI cannot replay a file.
    report = dict(
        schema="dialog.nats.exchange.v1",
        request=envelope,
        input_sha256=digest,
        state="reserved_once",
        native_chief_identity=False,
        started_at=utc(),
        receipts=receipts,
    )
    private_write(output, report)
    done = asyncio.Event()
    start = None
    backend_tasks = []

    def save():
        output.write_text(json.dumps(report, indent=2))

    try:
        chief = await connect("chief", errors)
        connections.append(chief)
        biggy = await connect("biggy", errors)
        connections.append(biggy)
        report["connections"] = [
            dict(
                role=role,
                username=identity(role)["username"],
                server_id=c._server_info.get("server_id"),
                auth_required=c._server_info.get("auth_required"),
            )
            for role, c in [("chief", chief), ("biggy", biggy)]
        ]

        async def emit(status, **fields):
            receipt = dict(
                schema="dialog.nats.receipt.v1",
                request_id=request_id,
                input_sha256=digest,
                message_id=str(uuid.uuid4()),
                sender="biggy_dialog_backend_v1",
                recipient="chief_dialog_relay_v1",
                status=status,
                created_at=utc(),
                **fields,
            )
            await biggy.publish(REPLY, canonical(receipt))
            await biggy.flush(timeout=3)

        async def handle(msg):
            try:
                incoming = json.loads(msg.data)
                if incoming != envelope:
                    return
                try:
                    validate(incoming)
                except (ValueError, TypeError, KeyError):
                    await emit(
                        "REJECTED",
                        reason="operation_or_envelope_not_allowed",
                        model_invoked=False,
                    )
                    return
                # Local durable claim prevents duplicate bus delivery from invoking a second model turn.
                claim = output.with_suffix(".backend-claim.json")
                try:
                    private_write(
                        claim,
                        dict(
                            request_id=request_id,
                            input_sha256=digest,
                            received_at=utc(),
                        ),
                    )
                except FileExistsError:
                    return
                await emit("ACKNOWLEDGED", model_invoked=False)
                if operation == "communications_check":
                    await emit(
                        "COMPLETED", result="transport_pong", model_invoked=False
                    )
                else:
                    begin = time.monotonic()
                    try:
                        if bridge:
                            print(
                                json.dumps(
                                    dict(
                                        event="delivered",
                                        request_id=request_id,
                                        input_sha256=digest,
                                    )
                                ),
                                flush=True,
                            )
                            import sys

                            raw = await asyncio.to_thread(sys.stdin.readline, 262145)
                            supplied = json.loads(raw)
                            if (
                                len(raw) > 262144
                                or set(supplied)
                                != {"request_id", "input_sha256", "result"}
                                or supplied["request_id"] != request_id
                                or supplied["input_sha256"] != digest
                                or not isinstance(supplied["result"], dict)
                            ):
                                raise ValueError("exact_inprocess_result_required")
                            result = supplied["result"]
                        else:
                            result = await asyncio.to_thread(existing_dialog, incoming)
                    except Exception as exc:
                        await emit(
                            "UNKNOWN",
                            error_type=type(exc).__name__,
                            model_outcome="do_not_retry",
                        )
                        return
                    measured = round((time.monotonic() - begin) * 1000, 3)
                    fields = {
                        "receiver_elapsed_ms"
                        if bridge
                        else "dialog_http_elapsed_ms": measured
                    }
                    await emit(
                        "COMPLETED",
                        result=result,
                        handler_invoked=True,
                        model_invoked=bool(
                            (
                                result.get("timing") or result.get("voice_timing") or {}
                            ).get("native_turn_id")
                        ),
                        **fields,
                    )
            except Exception as exc:
                report["backend_error_type"] = type(exc).__name__
                save()

        async def receive_request(msg):
            backend_tasks.append(asyncio.create_task(handle(msg)))

        async def receive_receipt(msg):
            value = json.loads(msg.data)
            if (
                value.get("schema") != "dialog.nats.receipt.v1"
                or value.get("request_id") != request_id
                or value.get("input_sha256") != digest
                or value.get("sender") != "biggy_dialog_backend_v1"
                or value.get("recipient") != "chief_dialog_relay_v1"
            ):
                return
            receipts.append(
                dict(
                    value,
                    received_elapsed_ms=round((time.monotonic() - start) * 1000, 3),
                )
            )
            if value.get("status") in {"COMPLETED", "REJECTED", "UNKNOWN"}:
                done.set()

        sub_reply = await chief.subscribe(REPLY, cb=receive_receipt)
        sub_request = await biggy.subscribe(REQUEST, cb=receive_request)
        await chief.flush(timeout=3)
        await biggy.flush(timeout=3)
        if errors:
            raise PermissionError("subscription_admission_failed")
        start = time.monotonic()
        report.update(state="publish_attempted_once", published_at=utc())
        save()
        await chief.publish(REQUEST, canonical(envelope))
        await chief.flush(timeout=3)
        report["publish_flush_ms"] = round((time.monotonic() - start) * 1000, 3)
        save()
        await asyncio.wait_for(done.wait(), 100)
        report.update(
            state=receipts[-1]["status"].lower(),
            finished_at=utc(),
            full_elapsed_ms=round((time.monotonic() - start) * 1000, 3),
        )
        await sub_reply.unsubscribe()
        await sub_request.unsubscribe()
    except Exception as exc:
        report.update(state="unknown_do_not_retry", error_type=type(exc).__name__)
    finally:
        for task in backend_tasks:
            if not task.done():
                task.cancel()
        for connection in connections:
            await connection.close()
        report["errors"] = errors
        save()
    if bridge:
        print(json.dumps(dict(event="finished", report=report)), flush=True)
    else:
        print(json.dumps(report, indent=2))
    return report


async def acl_test(output):
    records = []
    for role in ("chief", "biggy"):
        errors = []
        connection = await connect(role, errors)
        try:
            unrelated = "dialog_acl_negative.unrelated"
            sub = await connection.subscribe(unrelated)
            await connection.flush(timeout=3)
            await asyncio.sleep(0.15)
            subscription_denied = any(
                "permissions violation" in e["message"].lower()
                and "subscription" in e["message"].lower()
                for e in errors
            )
            subscription_errors = list(errors)
            await sub.unsubscribe()
            errors.clear()
            await connection.publish(
                unrelated, b"bounded ACL rejection test; no worker subject"
            )
            await connection.flush(timeout=3)
            await asyncio.sleep(0.15)
            publish_denied = any(
                "permissions violation" in e["message"].lower()
                and "publish" in e["message"].lower()
                for e in errors
            )
            records.append(
                dict(
                    role=role,
                    unrelated_subscribe_denied=subscription_denied,
                    unrelated_publish_denied=publish_denied,
                    subscription_errors=subscription_errors,
                    publish_errors=list(errors),
                )
            )
        finally:
            await connection.close()
    private_write(output, dict(checked_at=utc(), tests=records))
    print(json.dumps(records, indent=2))
    if not all(
        r["unrelated_subscribe_denied"] and r["unrelated_publish_denied"]
        for r in records
    ):
        raise RuntimeError("ACL qualification failed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "mode", choices=["ping", "reject", "chat", "acl-test", "bridge"]
    )
    parser.add_argument("--message-file", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.mode == "bridge":
        import sys

        raw = sys.stdin.readline(16385)
        if len(raw) > 16384:
            raise SystemExit("bounded_envelope_required")
        envelope = json.loads(raw)
        asyncio.run(
            exchange(
                envelope["operation"],
                envelope["message"],
                args.output,
                envelope_override=envelope,
                bridge=True,
            )
        )
        return
    if args.mode == "acl-test":
        asyncio.run(acl_test(args.output))
        return
    if args.mode == "chat":
        if args.message_file is None:
            parser.error("Chief-authored message file required")
        message = args.message_file.read_text()
    else:
        message = "transport_ping"
    asyncio.run(
        exchange(
            "dialog_message" if args.mode == "chat" else "communications_check",
            message,
            args.output,
            negative_action=args.mode == "reject",
        )
    )


if __name__ == "__main__":
    main()
