"""Adapt an identity-bound Architecture A Core read final; no reads, replay or journal writes."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from typing import Any

from api.governed_presentation import (
    attach_presentation_fields,
    validate_delivery_presentation,
)

_BINDING_KEYS = (
    "request_id",
    "session_id",
    "conversation_scope_hash",
    "input_hash",
    "module_context_hash",
    "inference_tier",
)
_NO_ANSWER_STATUSES = frozenset({"UNSUPPORTED_SOURCE", "NO_VERIFIED_EVIDENCE"})
_PLANNING_TEXT = "Core admitted this read; evidence is required before an answer."
_VISUAL_FIELDS = (
    "recommendation_view_model",
    "lodging_view_model",
    "trip_plan_view_model",
    "source_cards",
    "document_view_model",
    "route_contract",
)


def _valid_citations(raw: Any) -> bool:
    if not isinstance(raw, list) or not raw:
        return False
    return all(
        isinstance(c, dict)
        and isinstance(c.get("url"), str)
        and c["url"].strip()
        and any(
            isinstance(c.get(k), str) and c[k].strip()
            for k in ("source", "title", "source_host")
        )
        for c in raw
    )


def _usable_evidence(value: Any) -> bool:
    if isinstance(value, list):
        return bool(value) and any(_usable_evidence(item) for item in value)
    if not isinstance(value, dict) or not value:
        return False
    if (
        value.get("ok") is False
        or value.get("available") is False
        or value.get("pending") is True
    ):
        return False
    if str(value.get("outcome") or "").lower() in {"error", "failed", "unavailable"}:
        return False
    if str(value.get("status") or "").upper() in {
        "ERROR",
        "FAILED",
        "UNAVAILABLE",
        "UNSUPPORTED_SOURCE",
        "NO_VERIFIED_EVIDENCE",
        "TOOL_PENDING",
    }:
        return False
    return True


def _has_evidence(result: dict[str, Any]) -> bool:
    answer = result.get("answer") if isinstance(result.get("answer"), dict) else {}
    candidates = [
        result.get("evidence"),
        answer.get("evidence"),
        result.get("calendar_evidence"),
        result.get("weather_briefing"),
    ]
    map_model = result.get("map_view_model")
    if isinstance(map_model, dict):
        candidates.append(map_model.get("route"))
    return any(_usable_evidence(value) for value in candidates)


def _verified_runtime_clock(result, binding, admission, plan):
    """A bound first-party clock receipt is not a public-web citation."""
    clock = result.get('clock_evidence')
    if plan.get('allowed_read_tools') != ['clock_read']:
        if clock is not None:
            raise ValueError('core_clock_unselected')
        return False
    if clock is None and result.get('status') in _NO_ANSWER_STATUSES and result.get('final_answer') is False:
        return False
    from datetime import datetime
    from zoneinfo import ZoneInfo
    keys = {'schema','source','core_execution_id','admission_execution_id','operation_id','correlation_id',
            'request_id','session_id','conversation_scope_hash','input_hash','observed_at_utc','timezone','local_date','spoken_text'}
    if not isinstance(clock, dict) or set(clock) != keys:
        raise ValueError('core_clock_shape')
    expected = {k:binding[k] for k in ('request_id','session_id','conversation_scope_hash','input_hash')}
    expected.update(schema='argus.runtime_clock.v1',source='pa_core_runtime_clock',
        core_execution_id=result.get('core_execution_id'),admission_execution_id=admission.get('core_execution_id'),
        operation_id=result.get('operation_id'),correlation_id=result.get('correlation_id'))
    if (any(clock.get(k) != v for k,v in expected.items()) or result.get('requestedTools') != ['clock']
            or clock.get('core_execution_id') == admission.get('core_execution_id')
            or result.get('status') != 'COMPLETED' or result.get('final_answer') is not True
            or clock.get('timezone') != (plan.get('clock_parameters') or {}).get('timezone')):
        raise ValueError('core_clock_binding')
    try:
        stamp=clock['observed_at_utc']
        if not isinstance(stamp,str) or len(stamp)>40 or not stamp.endswith('Z'):
            raise ValueError()
        instant=datetime.fromisoformat(stamp[:-1]+'+00:00')
        zone=ZoneInfo(clock['timezone'])
        if instant.astimezone(zone).date().isoformat() != clock['local_date']:
            raise ValueError()
    except (ValueError, TypeError, KeyError):
        raise ValueError('core_clock_instant') from None
    text=clock.get('spoken_text')
    if (not isinstance(text,str) or not 1<=len(text)<=500 or text in {'AGENT_TURN',_PLANNING_TEXT}
            or result.get('spokenText') != text or (result.get('answer') or {}).get('evidence') != {'clock':clock}
            or result.get('citations') != [{'title':'PA Core runtime clock','source_kind':'runtime_clock',
                'source':'pa_core_runtime_clock','observed_at':clock['observed_at_utc']}]):
        raise ValueError('core_clock_evidence')
    return True


def adapt_core_governed_read_result(
    native_primary: dict[str, Any],
    core_result: dict[str, Any],
    *,
    binding: dict[str, Any],
    admission_receipt: dict[str, Any],
    native_output: dict[str, Any],
    source_disposition_receipt: dict[str, Any] | None = None,
    source_result_receipt: dict[str, Any] | None = None,
    interpretation_admission_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replace planning output only with a bound, evidenced Core source final.

    The actual finalize-read.js contract uses final_answer as a boolean, spokenText
    as the source answer, and flat operation/binding receipts. Unsupported and
    unverifiable results are terminal unanswered outcomes, not durable pending tasks.
    Native planning history remains separate; this pure adapter never acknowledges it.
    """
    if isinstance(core_result, dict) and core_result.get("phase") in {
        "source_result",
        "final_disposition",
    }:
        from api.core_record_final_result import adapt_core_record_final_result

        return adapt_core_record_final_result(
            native_primary,
            core_result,
            binding=binding,
            admission_receipt=admission_receipt,
            source_disposition_receipt=source_disposition_receipt,
            source_result_receipt=source_result_receipt,
            native_output=native_output,
            interpretation_admission_receipt=interpretation_admission_receipt,
        )
    if any(
        not isinstance(value, dict)
        for value in (
            native_primary,
            core_result,
            binding,
            admission_receipt,
            native_output,
        )
    ):
        raise ValueError("core_read_result_shape_invalid")
    a, r, o = admission_receipt, core_result, native_output
    if (
        a.get("phase") != "admission"
        or a.get("permitted") is not True
        or a.get("status") != "accepted"
        or a.get("native_rpc_allowed") is not True
        or r.get("phase") != "disposition"
        or r.get("permitted") is not True
        or r.get("decision_kind") != "governed_read"
        or o.get("decision_kind") != "governed_read"
        or r.get("producer_kind") != "delegated_native_gpt"
        or r.get("named_agent_node_executed") is not False
    ):
        raise ValueError("core_read_result_authority_invalid")
    for key in _BINDING_KEYS:
        expected = binding.get(key)
        if (
            not isinstance(expected, str)
            or not expected
            or a.get(key) != expected
            or r.get(key) != expected
        ):
            raise ValueError("core_read_result_binding_mismatch")
    for key in ("conversation_scope_hash", "input_hash", "module_context_hash"):
        if not re.fullmatch(r"[0-9a-f]{64}", binding[key]):
            raise ValueError("core_read_result_hash_invalid")
    expected_context_hash = hashlib.sha256(
        json.dumps(
            binding.get("module_context"), sort_keys=True, ensure_ascii=False
        ).encode()
    ).hexdigest()
    if binding["module_context_hash"] != expected_context_hash:
        raise ValueError("core_read_result_context_hash_mismatch")
    if binding["inference_tier"] != "ordinary":
        raise ValueError("core_read_result_requires_explicit_heavy_path")
    operation = a.get("operation_id")
    execution = a.get("core_execution_id")
    correlation = a.get("correlation_id")
    if (
        not isinstance(execution, str)
        or not execution
        or operation != "core-admission-" + execution
        or a.get("scope_hash") != binding["conversation_scope_hash"]
        or not isinstance(correlation, str)
        or not correlation
        or r.get("operation_id") != operation
        or r.get("correlation_id") != correlation
        or r.get("admission_execution_id") != execution
        or not isinstance(r.get("core_execution_id"), str)
        or not r["core_execution_id"]
    ):
        raise ValueError("core_read_result_operation_mismatch")
    context = binding.get("module_context")
    if a.get("module_context") != context or o.get("module_context") != context:
        raise ValueError("core_read_result_context_mismatch")
    # finalize-read copies the binding hashes explicitly. Some existing evidence
    # assemblers omit plaintext context; if present it must still be exactly bound.
    if "module_context" in r and r["module_context"] != context:
        raise ValueError("core_read_result_context_mismatch")
    plan = o.get("gpt_planning")
    if not isinstance(plan, dict) or r.get("full_native_plan") != plan:
        raise ValueError("core_read_result_plan_mismatch")
    native_receipt = o.get("native_output_receipt")
    if not isinstance(native_receipt, dict):
        raise ValueError("core_read_result_native_receipt_missing")
    for key in (
        "request_id",
        "session_id",
        "conversation_scope_hash",
        "input_hash",
        "inference_tier",
    ):
        if native_receipt.get(key) != binding[key]:
            raise ValueError("core_read_result_native_binding_mismatch")
    timing = native_primary.get("timing")
    if (
        not isinstance(timing, dict)
        or native_primary.get("backend") != "gpt"
        or native_primary.get("delivery_state") != "completed"
        or timing.get("request_id") != binding["request_id"]
        or native_receipt.get("reasoning_authority") != "native_frontier_gpt"
    ):
        raise ValueError("core_read_result_native_binding_mismatch")
    for timing_key, receipt_key in (
        ("native_thread_id", "native_receiver"),
        ("native_turn_id", "native_turn_id"),
        ("response_id", "native_response_id"),
    ):
        value = native_receipt.get(receipt_key)
        if not isinstance(value, str) or not value or timing.get(timing_key) != value:
            raise ValueError("core_read_result_native_binding_mismatch")

    status = r.get("status")
    text = r.get("spokenText")
    source_text = text.strip() if isinstance(text, str) else ""
    runtime_clock = _verified_runtime_clock(r, binding, a, plan)
    completed = (
        status == "COMPLETED"
        and r.get("final_answer") is True
        and (runtime_clock or _valid_citations(r.get("citations")))
        and _has_evidence(r)
        and bool(source_text)
        and source_text not in {"AGENT_TURN", _PLANNING_TEXT}
    )
    terminal_status = (
        "COMPLETED"
        if completed
        else (status if status in _NO_ANSWER_STATUSES else "NO_VERIFIED_EVIDENCE")
    )
    out: dict[str, Any] = {
        "handled": True,
        "ok": completed,
        "pending": False,
        "terminal": True,
        "final_answer": completed,
        "status": terminal_status,
        "response_status": terminal_status,
        "backend": "governed_pa",
        "execution_backend": "governed_pa",
        "delivery_state": "completed" if completed else "governed_read_failed",
        "reply": source_text if completed else "",
        "spoken_text": source_text if completed else "",
        "spoken_reply": source_text if completed else "",
        "agent_handoff": False,
        "suppress_speech": not completed,
        "question_retained": not completed,
        "request_id": binding["request_id"],
        "session_id": binding["session_id"],
        "correlation_id": correlation,
        "operation_id": operation,
        "governed_handoff_request_id": binding["request_id"],
        "core_admission_receipt": copy.deepcopy(a),
        "core_disposition_receipt": copy.deepcopy(r),
        "native_planning_receipt": {
            **copy.deepcopy(native_receipt),
            "journal_reply": native_primary.get("reply"),
            "history_acknowledgement_performed": False,
        },
        "timing": {
            **copy.deepcopy(timing),
            "lane": "governed_pa_core_final",
            "operation_id": operation,
            "correlation_id": correlation,
        },
        "citations": copy.deepcopy(r["citations"]) if completed else [],
        "error": None if completed else terminal_status,
    }
    if context is not None:
        out["module_context"] = copy.deepcopy(context)
    if completed:
        for key in (
            "answer",
            "evidence",
            "auditChain",
            "stageTimings",
            "clock_evidence",
        ) + _VISUAL_FIELDS:
            if r.get(key) is not None:
                out[key] = copy.deepcopy(r[key])
        presentation_payload = copy.deepcopy(r)
        presentation_payload["delivery_presentation"] = validate_delivery_presentation(
            r.get("delivery_presentation") or plan.get("delivery_presentation")
        )
        for key in (
            "owner_request_verbatim",
            "weather_parameters",
            "weather_operation",
            "calendar_window",
        ):
            if key not in presentation_payload and plan.get(key) is not None:
                presentation_payload[key] = copy.deepcopy(plan[key])
            if presentation_payload.get(key) is not None:
                out[key] = copy.deepcopy(presentation_payload[key])
        if "native_plan_provenance" not in presentation_payload and plan.get(
            "provenance"
        ):
            presentation_payload["native_plan_provenance"] = plan["provenance"]
        from api.governed_presentation import governed_delivery_personality_from_planning
        performer = governed_delivery_personality_from_planning(plan)
        from api.biggy_pa_ownership import result_ownership
        ownership = result_ownership(plan.get("allowed_read_tools"))
        presentation_payload.update(assistant_identity=performer, voice_personality=performer,
                                    dialog_speaker=performer)
        presentation_payload.update(ownership)
        if r.get("rag_lane_status") in {"verified", "unavailable"}:
            out["rag_lane_status"] = r["rag_lane_status"]
            out["read_status"] = "completed" if r["rag_lane_status"] == "verified" else "partial"
            if isinstance(r.get("rag_evidence"), dict):
                out["rag_evidence"] = copy.deepcopy(r["rag_evidence"])
        attach_presentation_fields(out, presentation_payload)
        # Presentation attachment can carry speech fields; the source answer above
        # remains canonical rather than a model's plan or a presentation scaffold.
        out.update(reply=source_text, spoken_text=source_text, spoken_reply=source_text)
    else:
        if isinstance(r.get("unsupported_capabilities"), list):
            out["unsupported_capabilities"] = copy.deepcopy(
                r["unsupported_capabilities"]
            )
        out["core_terminal_reason"] = (
            "nonterminal_core_read"
            if status == "TOOL_PENDING"
            else "unverified_core_read"
        )
    return out
