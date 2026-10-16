"""Closed NON-native row discriminator. Hashes establish shape, never execution authority."""

from api.rea_action_contract import digest, LIMITS, job_id

BODY_KEYS = set(
    "source authority requester correlation_id request_id session_id profile conversation_scope_hash core_phase owner_action owner_action_hash owner_verification owner_verification_hash target_manifest target_manifest_hash runtime_binding runtime_binding_hash job_binding job_binding_hash input_hash".split()
)
SLOT_STATES = {
    "owner_retained",
    "launching",
    "running",
    "stop_requested",
    "cancelled",
    "completed",
    "uncertain",
    "control_submitting",
    "control_acknowledged",
}


def is_rea_owner_action_row(row, scope_hash):
    try:
        if (
            type(row) is not dict
            or set(row)
            != {"request_id", "scope_hash", "input_hash", "state", "rea_execution"}
            or row["state"] != "owner_action"
            or row["scope_hash"] != scope_hash
        ):
            return False
        slot = row["rea_execution"]
        b = slot["body"]
        required = set(
            "schema body identity_hash state phases progress process_identity stop_acknowledged process_exited result error_code".split()
        )
        if (
            type(slot) is not dict
            or not required <= set(slot)
            or not set(slot)
            <= required | {"attempt_id", "launch_attempt_at", "control_attempt_id"}
        ):
            return False
        if (
            type(slot["stop_acknowledged"]) is not bool
            or type(slot["process_exited"]) is not bool
            or type(slot["phases"]) is not dict
            or not set(slot["phases"]) <= {"admission", "disposition"}
        ):
            return False
        progress = slot["progress"]
        if (
            type(progress) is not dict
            or set(progress) != {"phase", "files_done", "total_files"}
            or type(progress["phase"]) is not str
            or not 0 < len(progress["phase"]) <= 200
        ):
            return False
        if (
            any(
                type(progress[k]) is not int or progress[k] < 0
                for k in ["files_done", "total_files"]
            )
            or progress["files_done"] > progress["total_files"]
        ):
            return False

        if (
            slot["schema"] != "biggy.rea.execution-slot.v1"
            or slot["state"] not in SLOT_STATES
            or set(b) != BODY_KEYS
            or slot["identity_hash"] != digest(b)
            or b["request_id"] != row["request_id"]
            or b["input_hash"] != row["input_hash"]
            or b["conversation_scope_hash"] != scope_hash
            or b["source"] != "owner_gui_rea"
            or b["authority"] != "owner_local_biggy_chat"
            or b["requester"] != "owner_gui"
            or b["profile"] != "biggy"
            or b["core_phase"] != "admission"
            or b["correlation_id"] != "biggy-rea-" + row["request_id"]
        ):
            return False
        structures = {
            "owner_action": "schema action profile session_id request_id job_id target_manifest_hash runtime_binding_hash captured_at owner_input parent_request_id reason",
            "owner_verification": "schema qualified actor_id auth_type profile session_id request_id action_hash scope_hash retention retained source captured_at",
            "target_manifest": "schema profile session_id target_id root files manifest_revision captured_at",
            "runtime_binding": "schema qualified execution_interface worker_sha256 node_sha256 policy_sha256 supervisor_sha256 consumer_sha256 limits output_root network target_execution host_process_inspection review_receipt_sha256",
            "job_binding": "schema job_id profile session_id request_id target_id target_manifest_hash runtime_binding_hash operation output_scope parent_process",
        }
        if any(
            type(b[k]) is not dict or set(b[k]) != set(keys.split())
            for k, keys in structures.items()
        ):
            return False
        q, v, t, r, j = [b[k] for k in structures]
        if (
            type(v["qualified"]) is not bool
            or type(r["qualified"]) is not bool
            or v["request_id"] != row["request_id"]
            or q["request_id"] != row["request_id"]
            or q["owner_input"] != "explicit_button"
            or v["scope_hash"] != scope_hash
            or v["action_hash"] != b["owner_action_hash"]
            or t["schema"] != "biggy.rea.target-manifest.v1"
            or r["schema"] != "biggy.rea.runtime-binding.v1"
            or j["schema"] != "biggy.rea.job-binding.v1"
            or r["execution_interface"] != "qualified_rea_static_worker_v1"
            or digest(r["limits"]) != digest(LIMITS)
            or r["network"] is not False
            or r["target_execution"] is not False
            or r["host_process_inspection"] is not False
            or j["operation"] != "javascript_static_analysis"
            or j["target_id"] != t["target_id"]
            or j["target_manifest_hash"] != b["target_manifest_hash"]
            or j["runtime_binding_hash"] != b["runtime_binding_hash"]
            or q["target_manifest_hash"] != b["target_manifest_hash"]
            or q["runtime_binding_hash"] != b["runtime_binding_hash"]
            or q["job_id"] != j["job_id"]
            or j["output_scope"] != r["output_root"] + "/" + j["job_id"]
            or t["manifest_revision"] != digest(t["files"])
        ):
            return False
        if q["action"] == "start" and (
            q["parent_request_id"] is not None
            or j["request_id"] != row["request_id"]
            or j["job_id"] != job_id("biggy", b["session_id"], row["request_id"])
            or j["parent_process"] is not None
        ):
            return False
        if q["action"] == "stop" and (
            q["parent_request_id"] != j["request_id"]
            or j["job_id"] != job_id("biggy", b["session_id"], j["request_id"])
            or type(j["parent_process"]) is not dict
            or set(j["parent_process"]) != {"pid", "pgid", "start_token", "attempt_id"}
        ):
            return False
        if (
            b["owner_action"]["schema"] != "biggy.rea.owner-action.v1"
            or b["owner_action"]["action"] not in {"start", "stop"}
            or b["owner_verification"]["schema"] != "biggy.rea.authenticated-owner.v1"
            or b["owner_verification"]["retained"] is not True
        ):
            return False
        if (
            b["owner_verification"]["retention"] != "existing_native_journal"
            or b["owner_verification"]["source"] != "ensure_trusted_auth_session"
        ):
            return False
        import hashlib, uuid

        uuid.UUID(row["request_id"])
        if (
            hashlib.sha256(("biggy:" + b["session_id"]).encode()).hexdigest()
            != scope_hash
        ):
            return False
        for key in [
            "owner_action",
            "owner_verification",
            "target_manifest",
            "runtime_binding",
            "job_binding",
        ]:
            if digest(b[key]) != b[key + "_hash"]:
                return False
            if key in {
                "owner_action",
                "owner_verification",
                "target_manifest",
                "job_binding",
            } and (
                b[key]["profile"] != "biggy" or b[key]["session_id"] != b["session_id"]
            ):
                return False
        if (
            digest(
                {
                    k: v
                    for k, v in b.items()
                    if k not in {"core_phase", "input_hash", "admission_receipt"}
                }
            )
            != b["input_hash"]
        ):
            return False
        return True
    except (KeyError, TypeError, ValueError, AttributeError):
        return False
