"""Join the existing private Chief witness to Workspace and Codex services.

Only lookup selectors enter. Caller JSON never supplies actors, calls, receipts,
assignments, or approval. Unknown submissions are returned without automatic retry.
"""
import copy
import hashlib
import hmac
import json
import re
import time

HASH = re.compile(r"[a-f0-9]{64}")


def invoke_existing_command(transport_request_id, reply_message_id, command_sha256):
    from .http_gateway import lookup_existing_command
    from api.chief_agent_operations.qualification import qualify_existing_call
    from api.chief_agent_operations.output_verification import qualify_verification
    from api.chief_agent_operations.service import _workspace_post, execute_existing_operation
    from api.biggy_workspace_embed import load_bridge_secret
    return invoke(transport_request_id, reply_message_id, command_sha256,
        lookup=lookup_existing_command, qualify=lambda call,witness: (qualify_verification if call["action"] == "verify" else qualify_existing_call)(call,witness),
        post=_workspace_post, execute=execute_existing_operation,
        secret=load_bridge_secret())


def invoke(transport_request_id, reply_message_id, command_sha256, *, lookup,
           qualify, post, execute, secret, clock=None):
    from .lifecycle_command import digest
    clock = clock or (lambda: time.time_ns() // 1000000)
    if not isinstance(command_sha256, str) or not HASH.fullmatch(command_sha256):
        raise ValueError("exact_command_hash_required")
    def witness():
        actual = lookup(transport_request_id, reply_message_id, command_sha256)
        now = clock()
        if (not isinstance(actual, dict)
                or actual.get("schema") != "chief.coordination.command-observation.v1"
                or actual.get("transport_request_id") != transport_request_id
                or actual.get("reply_message_id") != reply_message_id
                or actual.get("command_sha256") != command_sha256
                or digest(actual.get("command")) != command_sha256
                or actual.get("room") != "212320ea54408196a7cdc61cb03f148a"
                or type(actual.get("fresh_checked_at_ms")) is not int
                or not 0 <= now - actual["fresh_checked_at_ms"] <= 5000):
            raise PermissionError("fresh_exact_chief_command_required")
        return actual
    actual = witness()
    command = actual["command"]
    if command.get("action") not in {"plan", "authority_check", "dispatch", "cancel", "progress", "escalate", "verify", "close"}:
        raise PermissionError("qualified_command_action_required")
    call = {key: copy.deepcopy(command[key]) for key in ("request_id", "revision", "action", "data")}
    if type(call["revision"]) is not int or call["revision"] < 1:
        raise ValueError("exact_revision_required")
    policy = qualify(call, witness) if call["action"] in {"authority_check", "dispatch", "cancel", "verify"} else None
    actual = witness()
    if not isinstance(secret, str) or len(secret) < 32:
        raise PermissionError("existing_private_bridge_required")
    now = clock()
    key_id = "hermes-chief-observer-v1"
    # Key ID is shared with the existing canonical gateway, never a new identity.
    key = hmac.new(secret.encode(), ("workspace-chief-coordination/" + key_id).encode(), hashlib.sha256).digest()
    proof = dict(schema="chief.coordination.service-receipt.v1", audience="workspace.chief-coordination",
        key_id=key_id, receipt_id="chief-observer-" + command_sha256,
        principal="smedley.chief-observer", purpose="chief_event", context_hash=digest(call),
        issued_at_ms=now, expires_at_ms=now + 5000, result="accepted", source=actual)
    proof["signature"] = hmac.new(key, json.dumps(proof,sort_keys=True,separators=(",",":"),
        ensure_ascii=False,allow_nan=False).encode(), hashlib.sha256).hexdigest()
    state = post("/api/v1/chief-coordination/" + call["request_id"] + "/peer",
        dict(call=call, source_receipt=proof, policy_receipt=policy))
    result = dict(canonical_state=state, command_sha256=command_sha256, auto_resend=False)
    if call["action"] in {"dispatch", "cancel"}:
        # Workspace committed the fence. Adapter reads it back and claims once.
        result["execution"] = execute(call["request_id"], call["data"]["operation_id"], call["action"])
    return result
