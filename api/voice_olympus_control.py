"""One native display mutation under the existing coordinated Voice authority."""
from __future__ import annotations

import copy
import time

from api.olympus_control import BROWSER_COMMANDS, action_reply, validate_action_for_owner

CAPABILITY = "olympus.display.control"


def execute(admission, session, turn_id, call):
    admission.authorize_tool_dispatch(session, call)
    with admission.lock:
        row = admission.pending.get(turn_id)
        if not row or row.get("session") is not session or row.get("core_call") != call:
            raise ValueError("olympus_voice_custody_changed")
        receiver, cancelled = row.get("olympus_receiver"), row.get("cancelled")
    inp = call["input"]
    command = validate_action_for_owner(inp["olympus_request"], inp["objective"], receiver=receiver)
    deadline = time.monotonic() + min(10.0, max(0.0, (call["deadline_ms"] - int(admission.wall_time() * 1000)) / 1000))
    receipt = BROWSER_COMMANDS.execute(receiver, call["correlation_id"], command,
                                       cancelled=cancelled, deadline=deadline)
    admission.authorize_tool_dispatch(session, call)
    return {"schema": "biggy.voice.olympus-result.v1", "request_id": call["correlation_id"],
            "session_id": session.session_id, "action": command["action"],
            "state": receipt["state"], "native_receipt": receipt, "replay_allowed": False}


def commit(admission, session, turn_id, call, coordinator):
    from api.voice_coordinator_admission import AdmissionRefused, _digest

    rid = call["correlation_id"]
    gate = admission.realtime_core_gate
    gate.authorize_olympus(session, turn_id, rid, call, coordinator)
    with admission.lock:
        initial = admission.pending.get(turn_id)
    if not initial:
        raise AdmissionRefused("olympus_voice_custody_changed")
    with admission._bounded_custody_locks(session, cancelled=lambda: initial.get("cancelled", lambda: False)()), admission.lock:
        row = admission.pending.get(turn_id)
        admission._check_tool_dispatch_locked(session, call, turn_id, row)
        core = coordinator["core_result"]
        result = core["result"]
        if (result != row.get("dispatch_result") or coordinator.get("voice_turn") != row.get("voice_turn")
                or not gate.verify_olympus(session, turn_id, rid, call, coordinator)):
            raise AdmissionRefused("olympus_voice_receipt_changed")
        receipt = result["native_receipt"]
        state = receipt["state"]
        spoken = (action_reply(result["action"], receipt) if state == "committed"
                  else "I could not confirm that OLYMPUS command on the active display.")
        targets = [entry for entry in session.messages if isinstance(entry, dict)
                   and entry.get("role") == "assistant"
                   and (entry.get("biggy_realtime") or {}).get("turn_id") == turn_id
                   and (entry.get("biggy_realtime") or {}).get("state") == "pending"]
        if len(targets) != 1:
            raise AdmissionRefused("olympus_voice_history_unavailable")
        from api.voice_realtime_core import _canonical
        with admission._shared_commit_scope(row):
            decision = admission.ledger.decision(rid, row["claim"], "PA_CORE", _digest(_canonical(coordinator)))
            if decision.get("duplicate"):
                raise AdmissionRefused("already_decided_or_unknown")
            targets[0].update(assistant_identity="biggy", voice_personality="biggy",
                              capability_owners={"olympus": "biggy"}, olympus_receipt=copy.deepcopy(receipt))
            try:
                session.save()
            except Exception:
                row["stage"] = "commit_unknown"
                raise AdmissionRefused("olympus_voice_history_commit_unknown") from None
        row.update(stage="decided", output_sha256=_digest(spoken))
    return {"state": "authorized_for_managed_output", "request_id": rid, "text": spoken,
            "result": copy.deepcopy(result), "voice_personality": "biggy", "playback_complete": False}
