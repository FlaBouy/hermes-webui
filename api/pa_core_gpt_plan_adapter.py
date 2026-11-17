"""Map validated native GPT plans to PA Core n8n planner contracts."""

from __future__ import annotations

import copy

from typing import Any

# Canonical tool ids consumed by Governed PA Response / tool IF nodes.
N8N_CANONICAL_TOOLS = frozenset(
    {"rag_core", "weather", "maps", "lodging_poi", "calendar_read", "gmail_read", "research"}
)

NATIVE_TO_N8N_TOOL: dict[str, str] = {
    "calendar_read": "calendar_read",
    "mail_read": "gmail_read",
    "weather_read": "weather",
    "rag_read": "rag_core",
    "web_research_read": "research",
    "maps_read": "maps",
}


def native_plan_to_agent_plan(native_plan: dict[str, Any]) -> dict[str, Any]:
    """Produce the JSON plan shape expected by Governed PA Response (required_tools)."""
    tools_in = native_plan.get("allowed_read_tools") or []
    if not isinstance(tools_in, list) or not tools_in:
        raise ValueError("native_plan_tools_invalid")
    if any(raw in {"records_read", "memory_search"} for raw in tools_in if isinstance(raw, str)):
        raise ValueError("native_plan_requires_core_source_decision")
    if any(not isinstance(raw, str) or raw not in NATIVE_TO_N8N_TOOL for raw in tools_in):
        raise ValueError("native_plan_unknown_tool")
    required: list[str] = []
    for raw in tools_in:
        canon = NATIVE_TO_N8N_TOOL.get(str(raw).strip())
        if canon and canon in N8N_CANONICAL_TOOLS and canon not in required:
            required.append(canon)
    if not required:
        raise ValueError("native_plan_has_no_n8n_tools")
    intent = str((native_plan.get("structured_intent") or {}).get("kind") or "owner_read")
    objective = str(native_plan.get("read_objective") or "").strip()
    presentation = str(native_plan.get("delivery_presentation") or "text_only")
    return {
        "intent": intent,
        "required_tools": required,
        "origin": "",
        "destination": "",
        "evidence_required": True,
        "memory_action": "read_none",
        "requires_approval": False,
        "spoken_summary": "Using the native governed read plan for approved tools.",
        "read_objective": objective[:4000],
        "native_plan_provenance": native_plan.get("provenance"),
        "delivery_presentation": presentation,
        "owner_request_verbatim": str(native_plan.get("owner_request_verbatim") or "").strip()[:4000],
        "weather_operation": str(native_plan.get("weather_operation") or "none"),
        "weather_parameters": native_plan.get("weather_parameters") or {},
        "calendar_window": native_plan.get("calendar_window"),
    }


def enrich_webhook_body_with_native_plan(body: dict[str, Any]) -> dict[str, Any]:
    planning = body.get("gpt_planning")
    if not isinstance(planning, dict):
        return body
    if body.get("gpt_primary_unavailable"):
        return body
    tier = str(body.get("inference_tier") or planning.get("tier") or "ordinary")
    if tier == "heavy":
        return body
    native = {
        "read_objective": planning.get("read_objective"),
        "structured_intent": planning.get("structured_intent"),
        "allowed_read_tools": planning.get("allowed_read_tools"),
        "provenance": planning.get("provenance"),
        "delivery_presentation": planning.get("delivery_presentation"),
        "owner_request_verbatim": planning.get("owner_request_verbatim"),
        "weather_operation": planning.get("weather_operation"),
        "weather_parameters": planning.get("weather_parameters"),
        "calendar_window": planning.get("calendar_window"),
        "route_parameters": planning.get("route_parameters"),
        "record_read": planning.get("record_read"),
        "document_read": planning.get("document_read"),
    }
    # Native intent enters Core unchanged. Core owns source resolution and disposition.
    # A caller-preselected execution plan would restore the bypass this boundary removes.
    if "agent_plan" in body or "requested_tools" in body:
        raise ValueError("caller_source_selection_not_authoritative")
    from api.biggy_gpt_governed_plan import validate_governed_read_plan
    validate_governed_read_plan({k: v for k, v in native.items() if k != "provenance" and v is not None})
    out = copy.deepcopy(body)
    out["planner_path"] = "native_gpt_core_decision"
    return out
