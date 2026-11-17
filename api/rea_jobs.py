"""REA execution slot in the EXISTING conversation journal. No queue/router.
Every consumer loads retained owner/Core authorization; no browser receipt input.
"""

from __future__ import annotations
import copy, fcntl, json, os, threading, uuid
from pathlib import Path
from api.rea_action_contract import digest, clock, phase_body
from api.biggy_gpt import _save, QUALIFIED_RECEIVER

LIVE = {}
LIVE_LOCK = threading.RLock()


class ReaUncertain(RuntimeError):
    pass


class Jobs:
    def __init__(self, root, profile, sid):
        self.root = Path(root)
        self.profile = profile
        self.sid = sid
        self.scope_hash = (
            __import__("hashlib").sha256((profile + ":" + sid).encode()).hexdigest()
        )

    def tx(self, change):
        with (self.root / "conversation.lock").open("a+") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            path = self.root / "conversation.json"
            from api.native_journal_store import load
            store = load(path)
            if store.get("receiver") != QUALIFIED_RECEIVER:
                raise ValueError("rea_journal_receiver")
            result, modified = change(store)
            if modified:
                _save(path, store)
            return copy.deepcopy(result)

    def retain_owner(self, body):
        rid = body["request_id"]
        if (
            body["profile"] != self.profile
            or body["session_id"] != self.sid
            or body["conversation_scope_hash"] != self.scope_hash
        ):
            raise ValueError("rea_owner_scope")

        def mutate(store):
            prior = store["requests"].get(rid)
            if prior:
                if prior.get("rea_execution", {}).get("body") != body:
                    raise ValueError("rea_owner_immutable_conflict")
                return prior["rea_execution"], False
            slot = {
                "schema": "biggy.rea.execution-slot.v1",
                "body": body,
                "identity_hash": digest(body),
                "state": "owner_retained",
                "phases": {},
                "progress": {
                    "phase": "owner_retained",
                    "files_done": 0,
                    "total_files": len(body["target_manifest"]["files"]),
                },
                "process_identity": None,
                "stop_acknowledged": False,
                "process_exited": False,
                "result": None,
                "error_code": None,
            }
            store["requests"][rid] = {
                "request_id": rid,
                "scope_hash": self.scope_hash,
                "input_hash": body["input_hash"],
                "state": "owner_action",
                "rea_execution": slot,
            }
            return slot, True

        return self.tx(mutate)

    def get(self, rid):
        def read(store):
            row = store["requests"].get(rid)
            if (
                not row
                or row.get("scope_hash") != self.scope_hash
                or "rea_execution" not in row
            ):
                raise ValueError("rea_job_not_found")
            self._integrity(row, rid)
            return row["rea_execution"], False

        return self.tx(read)

    def update(self, rid, change):
        def mutate(store):
            row = store["requests"].get(rid)
            if (
                not row
                or row.get("scope_hash") != self.scope_hash
                or "rea_execution" not in row
            ):
                raise ValueError("rea_job_not_found")
            self._integrity(row, rid)
            return change(row["rea_execution"]), True

        return self.tx(mutate)

    def _integrity(self, row, rid):
        slot = row["rea_execution"]
        body = slot.get("body")
        if (
            not isinstance(body, dict)
            or body.get("request_id") != rid
            or body.get("session_id") != self.sid
            or body.get("profile") != self.profile
            or body.get("conversation_scope_hash") != self.scope_hash
        ):
            raise ValueError("rea_retained_scope_integrity")
        if slot.get("identity_hash") != digest(body) or row.get(
            "input_hash"
        ) != body.get("input_hash"):
            raise ValueError("rea_retained_identity_integrity")
        for key in [
            "owner_action",
            "owner_verification",
            "target_manifest",
            "runtime_binding",
            "job_binding",
        ]:
            if digest(body[key]) != body.get(key + "_hash"):
                raise ValueError("rea_retained_component_integrity")
        if (
            digest(
                {
                    k: v
                    for k, v in body.items()
                    if k not in {"core_phase", "input_hash", "admission_receipt"}
                }
            )
            != body["input_hash"]
        ):
            raise ValueError("rea_retained_whole_input_integrity")

    def phase(self, rid, name, submit):
        def reserve(slot):
            old = slot["phases"].get(name)
            if old:
                if old["state"] == "completed":
                    return {"cached": old["receipt"]}
                raise ReaUncertain("rea_core_phase_unknown_no_resubmit")
            slot["phases"][name] = {
                "state": "submitting",
                "attempt_id": str(uuid.uuid4()),
            }
            return {"body": slot["body"]}

        reserved = self.update(rid, reserve)
        if "cached" in reserved:
            return reserved["cached"]
        body = reserved["body"]
        admission = self.get(rid)["phases"].get("admission", {}).get("receipt")
        try:
            receipt = submit(phase_body(body, name, admission))
            validate_authorization(receipt, body, name, require_execution=False)
        except Exception:
            self.update(
                rid, lambda slot: slot["phases"][name].update(state="uncertain")
            )
            raise
        self.update(
            rid,
            lambda slot: slot["phases"][name].update(
                state="completed", receipt=receipt
            ),
        )
        return receipt

    def authorize(self, rid):
        slot = self.get(rid)
        body = slot["body"]
        phase = slot["phases"].get("disposition", {})
        if phase.get("state") != "completed":
            raise ValueError("rea_authorization_not_retained")
        validate_authorization(
            phase.get("receipt"), body, "disposition", require_execution=True
        )
        admission = slot["phases"].get("admission", {})
        if admission.get("state") != "completed":
            raise ValueError("rea_admission_not_retained")
        validate_authorization(
            admission.get("receipt"), body, "admission", require_execution=False
        )
        if phase["receipt"].get("admission_execution_id") != admission["receipt"].get(
            "core_execution_id"
        ) or phase["receipt"].get("core_execution_id") == admission["receipt"].get(
            "core_execution_id"
        ):
            raise ValueError("rea_distinct_core_execution_required")
        return slot

    def claim_start(self, rid):
        self.authorize(rid)

        def claim(slot):
            if slot["state"] != "owner_retained":
                raise ReaUncertain("rea_start_fence_already_claimed")
            slot.update(
                state="launching",
                attempt_id=uuid.uuid4().hex,
                launch_attempt_at=clock(),
            )
            return slot

        return self.update(rid, claim)

    def bind_process(self, rid, process):
        def bind(slot):
            if slot["state"] != "launching":
                raise ValueError("rea_launch_state")
            slot["process_identity"] = {
                "pid": process.pid,
                "pgid": process.pid,
                "start_token": slot["attempt_id"],
                "attempt_id": slot["attempt_id"],
            }
            slot["state"] = "running"
            return slot["process_identity"]

        identity = self.update(rid, bind)
        with LIVE_LOCK:
            LIVE[(str(self.root), rid)] = {"process": process, "identity": identity}

    def progress(self, rid, phase, done):
        def change(slot):
            if slot["state"] not in {"running", "stop_requested"}:
                raise ValueError("rea_progress_state")
            slot["progress"].update(phase=phase, files_done=done)
            return None

        self.update(rid, change)

    def finish(self, rid, result=None, error=None, exited=False):
        def change(slot):
            stopped = slot["stop_acknowledged"]
            slot.update(
                state="cancelled"
                if stopped and exited
                else "completed"
                if result and exited
                else "uncertain",
                result=result,
                error_code=error,
                process_exited=bool(exited),
            )
            return None

        self.update(rid, change)
        with LIVE_LOCK:
            LIVE.pop((str(self.root), rid), None)

    def stop(self, stop_rid, parent_rid):
        stopslot = self.authorize(stop_rid)
        parent = self.authorize(parent_rid)
        action = stopslot["body"]["owner_action"]
        if (
            action["action"] != "stop"
            or action["parent_request_id"] != parent_rid
            or stopslot["body"]["job_binding"]["parent_process"]
            != parent["process_identity"]
            or stopslot["body"]["owner_verification"]["actor_id"]
            != parent["body"]["owner_verification"]["actor_id"]
        ):
            raise ValueError("rea_stop_parent_binding")

        def fence(slot):
            if slot["state"] != "owner_retained":
                raise ReaUncertain("rea_stop_already_attempted_no_resignal")
            slot.update(
                state="control_submitting", control_attempt_id=str(uuid.uuid4())
            )
            return slot

        self.update(stop_rid, fence)  # durable BEFORE the process control side effect
        try:
            with LIVE_LOCK:
                live = LIVE.get((str(self.root), parent_rid))
                if (
                    not live
                    or live["identity"] != parent["process_identity"]
                    or live["process"].poll() is not None
                ):
                    raise ReaUncertain("rea_stop_process_not_owned_live")
                self.update(
                    parent_rid, lambda slot: slot.update(state="stop_requested")
                )
                import signal

                os.killpg(live["process"].pid, signal.SIGTERM)
            self.update(parent_rid, lambda slot: slot.update(stop_acknowledged=True))
            self.update(
                stop_rid,
                lambda slot: slot.update(
                    state="control_acknowledged", stop_acknowledged=True
                ),
            )
        except Exception:
            self.update(
                stop_rid,
                lambda slot: slot.update(
                    state="uncertain", error_code="rea_stop_control_uncertain"
                ),
            )
            raise
        return {
            "stop_acknowledged": True,
            "process_exited": False,
            "job_id": parent["body"]["job_binding"]["job_id"],
        }


def validate_authorization(receipt, body, phase, require_execution):
    schema = (
        "core.rea-action-admission.v1"
        if phase == "admission"
        else "core.rea-action-authorization.v1"
    )
    if (
        not isinstance(receipt, dict)
        or receipt.get("schema") != schema
        or receipt.get("phase") != phase
    ):
        raise ValueError("rea_core_receipt_schema")
    for key in [
        "request_id",
        "session_id",
        "profile",
        "conversation_scope_hash",
        "correlation_id",
        "input_hash",
        "owner_action_hash",
        "owner_verification_hash",
        "target_manifest_hash",
        "runtime_binding_hash",
        "job_binding_hash",
    ]:
        if receipt.get(key) != body[key]:
            raise ValueError("rea_core_receipt_binding")
    if (
        receipt.get("operation_id")
        != "rea-action-"
        + digest({"request_id": body["request_id"], "input_hash": body["input_hash"]})
        or receipt.get("source") != "owner_gui_rea"
        or receipt.get("action") != body["owner_action"]["action"]
        or receipt.get("job_id") != body["job_binding"]["job_id"]
        or receipt.get("parent_request_id") != body["owner_action"]["parent_request_id"]
    ):
        raise ValueError("rea_core_action_binding")
    if (
        receipt.get("native_rpc_allowed") is not False
        or receipt.get("producer_kind") != "authenticated_owner_gui"
        or receipt.get("decision_kind") != "rea_action"
    ):
        raise ValueError("rea_core_receipt_authority")
    if (
        not isinstance(receipt.get("core_execution_id"), str)
        or not receipt["core_execution_id"].isdigit()
    ):
        raise ValueError("rea_core_execution_missing")
    if (
        receipt.get("named_agent_node_executed") is not False
        or receipt.get("final_answer") is not False
    ):
        raise ValueError("rea_core_receipt_execution_scope")
    if require_execution and (
        receipt.get("status") != "ACTION_AUTHORIZED"
        or receipt.get("execution_authorized") is not True
        or receipt.get("permitted") is not True
    ):
        raise ValueError("rea_execution_not_authorized")
    if phase == "admission" and receipt.get("execution_authorized") is not False:
        raise ValueError("rea_admission_cannot_execute")


def public_status(slot):
    body = slot["body"]
    authorization = slot["phases"].get("disposition", {}).get("receipt")
    return {
        "schema": "biggy.rea.job-status.v1",
        "profile": body["profile"],
        "session_id": body["session_id"],
        "request_id": body["job_binding"]["request_id"],
        "job_id": body["job_binding"]["job_id"],
        "job_state": slot["state"],
        "phase": slot["progress"]["phase"],
        "files_done": slot["progress"]["files_done"],
        "total_files": slot["progress"]["total_files"],
        "target_manifest_hash": body["target_manifest_hash"],
        "runtime_binding_hash": body["runtime_binding_hash"],
        "authorization_hash": digest(authorization) if authorization else None,
        "stop_acknowledged": slot["stop_acknowledged"],
        "process_exited": slot["process_exited"],
        "result": copy.deepcopy(slot["result"]),
        "error_code": slot["error_code"],
    }
