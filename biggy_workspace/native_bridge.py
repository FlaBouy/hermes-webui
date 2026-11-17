"""Pure protocol for an active authorized Codex worker; never an external MCP client.

Worker invokes hosted app tools and existing signed-in owner UI APIs. No model,
credential, socket, app-server, daemon, schedule or native send runs in this module.
"""
from __future__ import annotations
import json
import re
from typing import Any
from biggy_workspace.chief_outbox import CHIEF_TARGET_ID, payload_hash

UUID = re.compile(r"^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$")

class BridgeConflict(ValueError):
    pass

def verified_request(row: dict[str, Any]) -> dict[str, Any]:
    payload = row.get("payload")
    if not isinstance(payload, dict) or payload_hash(payload) != row.get("payload_hash"):
        raise BridgeConflict("immutable payload hash mismatch")
    if row.get("target_chief_id") != CHIEF_TARGET_ID or payload.get("target_chief_id") != CHIEF_TARGET_ID:
        raise BridgeConflict("retired or foreign destination; never retarget or replay")
    if not re.fullmatch(r"cobx_[a-f0-9]{16,64}", row.get("request_id", "")):
        raise BridgeConflict("invalid request ID")
    if not isinstance(payload.get("question"), str) or not payload["question"].strip():
        raise BridgeConflict("owner question absent")
    return {"request_id": row["request_id"], "payload_hash": row["payload_hash"], "target_chief_id": CHIEF_TARGET_ID}

def marker(row: dict[str, Any]) -> str:
    return "BIGGY_OWNER_REQUEST " + json.dumps(verified_request(row), sort_keys=True, separators=(",", ":"))

def prepare_native_prompt(row: dict[str, Any], relay_id: str) -> str:
    verified_request(row)
    if row.get("state") != "submitting" or row.get("claim_holder") != relay_id:
        raise BridgeConflict("confirm the owned submitting receipt BEFORE one native send")
    payload = row["payload"]
    return marker(row) + "\nOwner submitted this request through Biggy. Answer the owner in this exact coordinator chat. The header is internal receipt correlation; do not echo it. No unrelated fleet work.\n" + json.dumps({"question": payload["question"], "selected_context": payload}, ensure_ascii=False)

def recovery_action(row: dict[str, Any], relay_id: str) -> str:
    verified_request(row)
    if row.get("claim_holder") != relay_id:
        return "hold_foreign_owner"
    if row.get("assistant_reply_recorded"):
        return "already_recorded_no_send"
    return {"claimed":"prepare_once_before_any_send", "submitting":"read_native_only_no_resend", "ambiguous":"read_native_only_no_resend", "delivered":"read_native_and_record_ack_only", "acknowledged":"read_native_and_record_reply_only"}.get(row.get("state"), "hold_invalid_state")

def next_action(event: dict[str, Any], relay_id: str) -> dict[str, Any]:
    if event.get("execution_target_id") != CHIEF_TARGET_ID or event.get("truncated"):
        raise BridgeConflict("event identity/truncation requires reconciliation")
    for row in event.get("unresolved", []):
        return {"request": row, "action": recovery_action(row, relay_id)}
    queued = event.get("requests", [])
    if not queued:
        return {"request": None, "action":"wait_for_event"}
    verified_request(queued[0])
    if queued[0].get("state") != "queued":
        raise BridgeConflict("event queued receipt changed")
    return {"request": queued[0], "action":"claim_once_then_prepare"}

def read_snapshot(result: dict[str, Any]) -> dict[str, Any]:
    if result.get("isError"):
        raise BridgeConflict("native read failed; never infer delivery")
    if "thread" in result:
        return result
    for block in result.get("content", []):
        if block.get("type") == "text":
            parsed = json.loads(block["text"])
            if "thread" in parsed:
                return parsed
    raise BridgeConflict("native snapshot absent")

def owns_native_input(item: dict[str, Any], row: dict[str, Any], relay_id: str) -> bool:
    """Accept exact raw request or the hosted tool's genuine delegation envelope."""
    prompt = prepare_native_prompt({**row, "state": "submitting"}, relay_id)
    if item.get("type") == "userMessage":
        return any(block.get("type") == "text" and block.get("text") == prompt for block in item.get("content", []))
    if item.get("type") != "functionCallOutput" or item.get("name") != "send_message_to_thread" or item.get("namespace") != "codex_app":
        return False
    output = item.get("output")
    if not isinstance(output, dict) or output.get("truncated") is not False or not isinstance(output.get("text"), str):
        return False
    envelope = re.fullmatch(r"<codex_delegation>\s*<source_thread_id>([a-f0-9-]+)</source_thread_id>\s*<input>([\s\S]*)</input>\s*</codex_delegation>", output["text"])
    return bool(envelope and envelope.group(1) == relay_id and envelope.group(2) == prompt)

def correlated_final(row: dict[str, Any], relay_id: str, result: dict[str, Any]) -> dict[str, Any] | None:
    frozen = verified_request(row)
    if row.get("claim_holder") != relay_id or row.get("state") not in {"submitting", "ambiguous", "delivered", "acknowledged"}:
        raise BridgeConflict("native receipt holder/state mismatch")
    snap = read_snapshot(result)
    if snap.get("thread", {}).get("id") != CHIEF_TARGET_ID:
        raise BridgeConflict("native target mismatch")
    matches = []
    for turn in snap.get("turns", []):
        owned = any(owns_native_input(item, row, relay_id) for item in turn.get("items", []))
        if owned:
            matches.append(turn)
    if len(matches) > 1:
        raise BridgeConflict("multiple native turns match; reconcile without resend")
    if not matches:
        return None
    turn = matches[0]
    if turn.get("status") in {"failed", "interrupted"}:
        raise BridgeConflict("native turn failed/interrupted; no fabricated reply")
    if turn.get("status") != "completed":
        return None
    finals = [item for item in turn.get("items", []) if item.get("type") == "agentMessage" and item.get("phase") == "final_answer" and isinstance(item.get("text"), str) and item["text"].strip()]
    if len(finals) != 1 or not UUID.fullmatch(turn.get("id", "")):
        raise BridgeConflict("one genuine final response and native UUID required")
    final = finals[0]
    if not isinstance(final.get("id"), str) or not final["id"].strip() or len(final["id"]) > 200 or len(final["text"]) > 4000:
        raise BridgeConflict("native final identity/text exceeds supported receipt limits")
    return {**frozen, "relay_id": relay_id, "native_turn_id": turn["id"], "response_id": final["id"], "assistant_text": final["text"], "native_readback_authorized": True, "receipt_evidence": json.dumps({"source": "hosted_codex_app_read_thread", "thread_id": CHIEF_TARGET_ID, "turn_id": turn["id"], "response_id": final["id"], "terminal_status": turn["status"], "correlation": frozen}, sort_keys=True)}


def recovery_projection(row: dict[str, Any], relay_id: str, result: dict[str, Any]) -> dict[str, Any] | None:
    """Read-only matching; absence is unresolved, never permission to send."""
    final = correlated_final(row, relay_id, result)
    if final is None:
        return None
    snap = read_snapshot(result)
    turn = next(t for t in snap['turns'] if t.get('id') == final['native_turn_id'])
    inputs = [i for i in turn.get('items', []) if owns_native_input(i, row, relay_id)]
    if len(inputs) != 1:
        raise BridgeConflict('exactly one genuine input required for recovery')
    message = next(i for i in turn['items'] if i.get('id') == final['response_id'] and i.get('phase') == 'final_answer')
    item = inputs[0]
    projected_input = ({k:item[k] for k in ('type','name','namespace','output')} if item['type'] == 'functionCallOutput' else {'type':'userMessage','content':[{'type':'text','text':prepare_native_prompt({**row,'state':'submitting'},relay_id)}]})
    return {'thread':{'id':CHIEF_TARGET_ID},'turns':[{'id':turn['id'],'status':'completed','items':[projected_input,{k:message[k] for k in ('type','id','phase','text')}]}]}
