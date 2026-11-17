"""Independent, narrowly qualified supplied-source output verification.

Reads the existing canonical journal. It cannot approve or close a task.
"""
import time
from .exact_task_adapter import Refused, digest
from .qualification import qualified_package, approved_assignment, ROOT
from .canonical_fence import read_existing_request
from .journal_bridge import JournalBridge
from .source_attestation import sign_journal_call, sign_source
from .policy_acceptance import verify_policy_analysis

VERIFIER = "smedley.codex-policy-output-verifier.v1"


def qualify_verification(call, witness):
    from .paperclip_current_service import is_current_state
    if is_current_state(read_existing_request(call['request_id'])):
        from .paperclip_current_verification import qualify_verification as qualify_current
        return qualify_current(call,witness)
    if not callable(witness): raise Refused("fresh_witness_required")
    actual = witness()
    if not isinstance(actual,dict): raise Refused("fresh_witness_required")
    command = actual.get("command", {})
    now = time.time_ns()//1000000
    if (actual.get("schema") != "chief.coordination.command-observation.v1"
            or actual.get("room") != "212320ea54408196a7cdc61cb03f148a"
            or actual.get("command_sha256") != digest(command)
            or type(actual.get("fresh_checked_at_ms")) is not int
            or not 0 <= now-actual["fresh_checked_at_ms"] <= 5000):
        raise Refused("fresh_exact_chief_command_required")
    if ({k:command.get(k) for k in ("request_id","revision","action","data")} != call
            or call.get("action") != "verify"):
        raise Refused("exact_verification_command_required")
    state = read_existing_request(call["request_id"])
    if type(call.get("revision")) is not int or call["revision"] != state["revision"]:
        raise Refused("current_canonical_revision_required")
    data = call.get("data")
    if (not isinstance(data,dict) or set(data) != {"dispatch_operation_id","verifier","evidence"}
            or data.get("verifier") != VERIFIER):
        raise Refused("exact_independent_verifier_required")
    package = qualified_package()
    assignment = approved_assignment(state,package)
    operation = state.get("operations",{}).get(data["dispatch_operation_id"])
    if (not operation or operation.get("kind") != "dispatch" or operation.get("status") != "receipted"
            or operation["envelope"]["data"] != assignment):
        raise Refused("qualified_receipted_dispatch_required")
    journal = JournalBridge(state["id"],sign_journal_call).get(data["dispatch_operation_id"])
    if (not journal or journal.get("request_id") != state["id"]
            or journal.get("operation_id") != data["dispatch_operation_id"]
            or journal.get("context_hash") != digest(operation["envelope"])):
        raise Refused("exact_canonical_execution_journal_required")
    source = (ROOT/"api/chief_agent_operations/codex_adapter.py").read_bytes().decode("utf-8")
    accepted = verify_policy_analysis(journal,source,package["supplied_source_sha256"])
    evidence = [dict(source="workspace.activity.chief_coordination_v1/"+state["id"]+
        "/execution-journal/"+data["dispatch_operation_id"],sha256=digest(journal)),
        dict(source=VERIFIER,sha256=digest(accepted))]
    if data["evidence"] != evidence:
        raise Refused("independently_checked_output_evidence_required")
    return sign_source("verification",call,dict(provider="codex",verifier=VERIFIER,
        accepted_output=accepted,evidence=evidence,chief_witness_sha256=digest(actual)))
