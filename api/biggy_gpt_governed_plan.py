"""Validated native GPT governed-read plan (dynamic tool output only)."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any

GOVERNED_READ_PLAN_TOOL = "biggy_governed_read_plan"
PLAN_SCHEMA_VERSION = 2

ALLOWED_READ_TOOLS = frozenset(
    {
        "calendar_read",
        "mail_read",
        "memory_search",
        "records_read",
        "weather_read",
        "rag_read",
        "web_research_read",
        "maps_read",
    }
)

ALLOWED_WEATHER_OPERATIONS = frozenset(
    {"none", "gulf_storm_tracking", "regional_forecast", "current_conditions"}
)

# Canonical examples (not an exhaustive allowlist). Tool authority is allowed_read_tools.
ALLOWED_INTENT_KINDS = frozenset(
    {
        "owner_read",
        "owner_research_read",
        "weather_tracking_map",
        "weather_summary",
        "weather_conditions_read",
    }
)

STRUCTURED_INTENT_KIND_MAX_LEN = 120
CALENDAR_WINDOW_MAX_SPAN_DAYS = 31

# Every governed native turn/start (new or resumed thread) must carry this contract text.
GOVERNED_NATIVE_PLAN_TURN_APPENDIX = (
    "Governed-read handoffs require one validated native plan and a completed final AGENT_TURN marker when reads are needed. "
    "After biggy_governed_read_plan returns success, the accepted tool plan is already recorded: "
    "your final message MUST be exactly AGENT_TURN, without repeating JSON, rewriting the plan, reasoning or commentary. "
    "Only when no plan tool call has succeeded, supply the complete validated JSON plan once before AGENT_TURN. "
    "For driving routes/maps use maps_read and route_parameters={origin: the supplied or configured departure, destination: the named destination}. Do not ask for a departure when the OWNER CONFIGURED ROUTE ORIGIN context supplies it. If the resumed tool schema lacks maps_read or route_parameters, emit the complete JSON plan before AGENT_TURN instead. "
    "When calendar_read is in allowed_read_tools, the plan MUST include calendar_window with ISO-8601 "
    "time_min and time_max, IANA timezone, and optional expression in the owner's timezone—never guess dates "
    "from keywords or client heuristics. "
    "If the bound dynamic tool schema on this resumed thread cannot accept calendar_window, emit the complete "
    "JSON plan on its own line in your final message immediately before AGENT_TURN (same fields as "
    "biggy_governed_read_plan, including calendar_window when calendar_read is listed). "
    "You may correct a rejected plan tool call while no successful plan is recorded yet; after one successful "
    "plan, do not call biggy_governed_read_plan again. "
    "When an admitted library_document capability is supplied, rag_read requires document_read with "
    "operation search or detail; detail must carry the exact selected source and selection_hash. "
    "For an explicitly named document, search must carry source as the exact user-supplied canonical Library relative path when provided (with target_title null); otherwise carry target_title as the exact user-named title; never invent or guess a path; do not use generic semantic matches as that named target. If this resumed thread's tool schema cannot accept document_read, emit the complete validated "
    "JSON plan on its own line immediately before AGENT_TURN, including document_read. "
    "Never omit the document selector or silently substitute a generic retrieval. "
    "For a current Daily Brief refresh with admitted daily_brief capability, use only records_read and "
    "record_read={namespace:daily_brief,request_id:the original request UUID,refresh_id:the same UUID,local_date:the supplied Chicago date}. "
    "No record_id, revision, status or limit fields apply to this selector. Do not replace the refresh with an Office task list. "
    "When answering about the admitted Task Sources collection, select both existing task capabilities "
    "with record_read={sources:[{namespace:office_planner},{namespace:workspace_task}]} and only records_read. "
    "UI collection metadata is context, never source evidence or approval authority. "
    "For admitted tool_catalog metadata, use only records_read and record_read={namespace:tool_catalog,operation:list,limit:100} "
    "or operation:detail with exact catalog_id and SHA-string expected_revision. Never use task IDs/integer revisions, invoke tools, "
    "connect servers, install apps or infer execution readiness from catalog metadata. "
    "For Biggy Notes reads, use only records_read and record_read={namespace:biggy_notes}; for a specific note use its exact UUID and observed expected_revision. Notes are first-party; Obsidian remains an explicit separate source. "
    "When Rick explicitly asks to save, take, edit, delete or restore a Biggy Note, use the same plan tool with notes_action={action:create,note:{title,body,folder_id,links}} or action:update with exact id/version and full note content, or delete/restore with exact id/version. This Notes-only action uses allowed_read_tools:[] and structured_intent.write_requested:true; never mix it with a read. First read unknown note UUID/version; do not invent them. At most one task and one project link, using exact current IDs; omit links if none requested. Wait for the retained action result before claiming success. If a resumed schema cannot carry notes_action, emit the full JSON plan before AGENT_TURN as with current record selectors. "
    "Preserve restricted OURA and owner-deferred Media; no missing source may be described as complete."

)
CALENDAR_WINDOW_EXPRESSION_MAX_LEN = 240
_ISO_OFFSET_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:Z|[+-]\d{2}:\d{2})$"
)


def _string_enum_schema(allowed: frozenset[str], *, description: str = "") -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "string", "enum": sorted(allowed)}
    if description:
        schema["description"] = description
    return schema


_PLAN_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "read_objective": {
            "type": "string",
            "description": "Neutral read objective for governed tools (not a fabricated answer).",
        },
        "structured_intent": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "kind": {
                    "type": "string",
                    "minLength": 1,
                    "maxLength": STRUCTURED_INTENT_KIND_MAX_LEN,
                    "description": (
                        "Descriptive read-intent label for tracing (not tool authority). "
                        "Use owner_read or a short natural label such as calendar_daily_agenda."
                    ),
                },
                "needs_evidence": {"type": "boolean"},
                "write_requested": {"type": "boolean"},
            },
            "required": ["kind", "needs_evidence", "write_requested"],
        },
        "delivery_presentation": _string_enum_schema(
            frozenset({"text_only", "gulf_storm_tracking_map", "weather_summary_card"}),
            description="Model-selected UI delivery shape for governed reads.",
        ),
        "weather_parameters": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "location_label": {"type": "string"},
                "postal_code": {"type": "string"},
                "region": {"type": "string"},
                "storm_selector": {"type": "string"},
            },
        },
        "weather_operation": _string_enum_schema(
            ALLOWED_WEATHER_OPERATIONS,
            description="Required when weather_read is listed; use gulf_storm_tracking for Gulf hurricane map handoffs.",
        ),
        "owner_request_verbatim": {
            "type": "string",
            "description": "Owner natural wording for traceability (not a substitute for read_objective).",
        },
        "allowed_read_tools": {
            "type": "array",
            "items": _string_enum_schema(ALLOWED_READ_TOOLS),
            "minItems": 0,
        },
        "route_parameters": {"type": "object", "additionalProperties": False, "properties": {"origin": {"type": "string"}, "destination": {"type": "string"}}, "required": ["origin", "destination"]},
        "calendar_window": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "time_min": {"type": "string", "description": "ISO-8601 inclusive window start in owner timezone context."},
                "time_max": {"type": "string", "description": "ISO-8601 exclusive window end."},
                "timezone": {"type": "string", "description": "IANA timezone for agenda presentation, e.g. America/Chicago."},
                "expression": {
                    "type": "string",
                    "maxLength": CALENDAR_WINDOW_EXPRESSION_MAX_LEN,
                    "description": "Short owner-facing label for the planned window.",
                },
            },
            "required": ["time_min", "time_max", "timezone"],
        },
    },
    "required": ["read_objective", "structured_intent", "allowed_read_tools"],
}

# Typed record selection is model output, never a caller-side source alias.
from api.core_source_contract import RECORD_READ_SCHEMA, validate_record_selection
_PLAN_INPUT_SCHEMA['properties']['record_read'] = RECORD_READ_SCHEMA
from api.core_document_source import DOCUMENT_READ_SCHEMA, validate_document_read
_PLAN_INPUT_SCHEMA['properties']['document_read'] = DOCUMENT_READ_SCHEMA

from api.core_notes_action import ACTION_SCHEMA, validate_action
_PLAN_INPUT_SCHEMA['properties']['notes_action']=ACTION_SCHEMA

# Bundled app-server DynamicToolSpec (FunctionDynamicToolSpec): type + name + inputSchema
DYNAMIC_TOOL_SPEC: dict[str, Any] = {
    "type": "function",
    "name": GOVERNED_READ_PLAN_TOOL,
    "description": (
        "Record the governed read plan for this turn. Required once before you reply AGENT_TURN "
        "when owner data or tools are needed. After success, reply only AGENT_TURN; do not repeat the recorded JSON plan. "
        "Do not claim reads were performed. For shared Tasks, Projects, Records and Content, use the finite shared_call tool/access/arguments schema exclusively with allowed_read_tools empty, text_only delivery and write_requested matching the fixed access. Read catalog/record first to obtain exact source authority, ID and revision. Never invent an authority binding, revision, account or owner approval. For a new mutation generate one fresh canonical operation UUID; preserve it for all reconciliation. Preserve the exact operation UUID and arguments when reconciling an uncertain result. "
        "Set delivery_presentation to gulf_storm_tracking_map when the owner requested a tracking map or GUI storm view, "
        "even if advisory or context text is available; the model selects output shape, not only facts."
    ),
    "inputSchema": _PLAN_INPUT_SCHEMA,
}


def validation_failure_detail(exc: GovernedPlanValidationError) -> str:
    code = str(exc.args[0] if exc.args else exc)
    tools = ", ".join(sorted(ALLOWED_READ_TOOLS))
    weather_ops = ", ".join(sorted(ALLOWED_WEATHER_OPERATIONS))
    from api.governed_presentation import ALLOWED_DELIVERY_PRESENTATIONS

    presentations = ", ".join(sorted(ALLOWED_DELIVERY_PRESENTATIONS))
    details = {
        "plan_not_json": "arguments must be a JSON object for biggy_governed_read_plan.",
        "plan_not_object": "arguments must be a JSON object for biggy_governed_read_plan.",
        "read_objective_invalid": "read_objective must be a non-empty string (max 4000 chars).",
        "structured_intent_missing": "structured_intent object is required.",
        "structured_intent_kind_invalid": (f"structured_intent.kind must be a non-empty descriptive string (max {STRUCTURED_INTENT_KIND_MAX_LEN} chars)."),
        "structured_intent_needs_evidence_invalid": "structured_intent.needs_evidence must be boolean.",
        "structured_intent_write_invalid": "structured_intent.write_requested must be boolean false for governed reads.",
        "structured_intent_write_requested_true": "structured_intent.write_requested must be false for governed reads.",
        "allowed_read_tools_missing": "allowed_read_tools must be a non-empty array.",
        "allowed_read_tool_not_allowlisted": f"allowed_read_tools entries must be from: {tools}.",
        "delivery_presentation_invalid": f"delivery_presentation must be one of: {presentations}.",
        "weather_operation_invalid": f"weather_operation must be one of: {weather_ops}.",
        "weather_parameters_invalid": "weather_parameters must be an object with optional location fields.",
        "weather_operation_required": "When weather_read is listed, weather_operation cannot be none.",
        "weather_parameters_required": "regional_forecast/current_conditions require postal_code or location_label in weather_parameters.",
        "calendar_window_missing": "calendar_read requires calendar_window with time_min, time_max, and timezone.",
        "calendar_window_invalid": "calendar_window must use valid ISO-8601 bounds, IANA timezone, end after start, and span at most 31 days.",
    }
    return details.get(code, f"Governed read plan invalid ({code}).")


def tool_call_failure_response(detail: str) -> dict[str, Any]:
    return {
        "success": False,
        "contentItems": [{"type": "inputText", "text": detail[:4000]}],
    }



class GovernedPlanValidationError(ValueError):
    pass


def _parse_calendar_instant(raw: Any) -> datetime:
    text = str(raw or "").strip()
    if not text or not _ISO_OFFSET_RE.match(text):
        raise GovernedPlanValidationError("calendar_window_invalid")
    normalized = text.replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(normalized)
    except ValueError as exc:
        raise GovernedPlanValidationError("calendar_window_invalid") from exc


def validate_calendar_window(raw: Any, *, required: bool) -> dict[str, str] | None:
    if raw is None:
        if required:
            raise GovernedPlanValidationError("calendar_window_missing")
        return None
    if not isinstance(raw, dict):
        raise GovernedPlanValidationError("calendar_window_invalid")
    start = _parse_calendar_instant(raw.get("time_min"))
    end = _parse_calendar_instant(raw.get("time_max"))
    if end <= start:
        raise GovernedPlanValidationError("calendar_window_invalid")
    span_days = (end - start).total_seconds() / 86400
    if span_days > CALENDAR_WINDOW_MAX_SPAN_DAYS:
        raise GovernedPlanValidationError("calendar_window_invalid")
    tz = str(raw.get("timezone") or "").strip()
    if not tz or len(tz) > 80:
        raise GovernedPlanValidationError("calendar_window_invalid")
    try:
        from zoneinfo import ZoneInfo

        ZoneInfo(tz)
    except Exception as exc:
        raise GovernedPlanValidationError("calendar_window_invalid") from exc
    expression = str(raw.get("expression") or "").strip()[:CALENDAR_WINDOW_EXPRESSION_MAX_LEN]
    out = {
        "time_min": start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "time_max": end.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "timezone": tz,
    }
    if expression:
        out["expression"] = expression
    return out


def validate_structured_intent_kind(raw_kind: Any) -> str:
    if not isinstance(raw_kind, str):
        raise GovernedPlanValidationError("structured_intent_kind_invalid")
    kind = raw_kind.strip()
    if not kind or len(kind) > STRUCTURED_INTENT_KIND_MAX_LEN:
        raise GovernedPlanValidationError("structured_intent_kind_invalid")
    return kind


def validate_governed_read_plan(raw: Any, *, retained_shared_admission=None) -> dict[str, Any]:
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise GovernedPlanValidationError("plan_not_json") from exc
    if not isinstance(raw, dict):
        raise GovernedPlanValidationError("plan_not_object")
    objective = str(raw.get("read_objective") or "").strip()
    if not objective or len(objective) > 4000:
        raise GovernedPlanValidationError("read_objective_invalid")
    intent = raw.get("structured_intent")
    if not isinstance(intent, dict):
        raise GovernedPlanValidationError("structured_intent_missing")
    kind = validate_structured_intent_kind(intent.get("kind"))
    if not isinstance(intent.get("needs_evidence"), bool):
        raise GovernedPlanValidationError("structured_intent_needs_evidence_invalid")
    if raw.get('shared_call') is not None:
        from api.shared_backend_contract import validate_call,validate_retained_call
        try: call=(validate_retained_call(raw['shared_call'],admission=retained_shared_admission) if retained_shared_admission is not None else validate_call(raw['shared_call']))
        except (ValueError,TypeError) as exc: raise GovernedPlanValidationError(str(exc)) from exc
        if (intent.get('write_requested') is not (call['access']=='write') or raw.get('allowed_read_tools')!=[]
                or any(raw.get(k) is not None for k in ('notes_action','record_read','document_read','calendar_window','route_parameters'))
                or raw.get('delivery_presentation','text_only')!='text_only'):
            raise GovernedPlanValidationError('shared_call_exclusive_capability_contract')
        return {'schema_version':PLAN_SCHEMA_VERSION,'read_objective':objective,
                'structured_intent':{'kind':kind,'needs_evidence':intent['needs_evidence'],'write_requested':call['access']=='write'},
                'allowed_read_tools':[],'delivery_presentation':'text_only','owner_request_verbatim':str(raw.get('owner_request_verbatim') or '')[:4000],
                'weather_operation':'none','weather_parameters':{},'shared_call':call}
    if raw.get('notes_action') is not None:
        if (intent.get('write_requested') is not True or raw.get('allowed_read_tools')!=[]
                or any(raw.get(k) is not None for k in ('record_read','document_read','calendar_window','route_parameters'))
                or raw.get('delivery_presentation','text_only')!='text_only'):
            raise GovernedPlanValidationError('notes_action_exclusive_write_contract')
        try: action=validate_action(raw['notes_action'])
        except ValueError as exc: raise GovernedPlanValidationError(str(exc)) from exc
        return {'schema_version':PLAN_SCHEMA_VERSION,'read_objective':objective,
                'structured_intent':{'kind':kind,'needs_evidence':intent['needs_evidence'],'write_requested':True},
                'allowed_read_tools':[],'delivery_presentation':'text_only','owner_request_verbatim':str(raw.get('owner_request_verbatim') or '')[:4000],
                'weather_operation':'none','weather_parameters':{},'notes_action':action}
    if intent.get("write_requested") is not False:
        if not isinstance(intent.get("write_requested"), bool):
            raise GovernedPlanValidationError("structured_intent_write_invalid")
        raise GovernedPlanValidationError("structured_intent_write_requested_true")
    tools_raw = raw.get("allowed_read_tools")
    if not isinstance(tools_raw, list) or not tools_raw:
        raise GovernedPlanValidationError("allowed_read_tools_missing")
    presentation = str(raw.get("delivery_presentation") or "text_only").strip()
    from api.governed_presentation import validate_delivery_presentation

    try:
        presentation = validate_delivery_presentation(presentation)
    except ValueError as exc:
        raise GovernedPlanValidationError("delivery_presentation_invalid") from exc
    owner_verbatim = str(raw.get("owner_request_verbatim") or "").strip()[:4000]
    tools: list[str] = []
    for entry in tools_raw:
        name = str(entry or "").strip()
        if name not in ALLOWED_READ_TOOLS:
            raise GovernedPlanValidationError("allowed_read_tool_not_allowlisted")
        if name not in tools:
            tools.append(name)
    weather_op = str(raw.get("weather_operation") or "none").strip()
    if weather_op not in ALLOWED_WEATHER_OPERATIONS:
        raise GovernedPlanValidationError("weather_operation_invalid")
    weather_params: dict[str, str] = {}
    raw_wp = raw.get("weather_parameters")
    if raw_wp is not None:
        if not isinstance(raw_wp, dict):
            raise GovernedPlanValidationError("weather_parameters_invalid")
        for key in ("location_label", "postal_code", "region", "storm_selector"):
            val = str(raw_wp.get(key) or "").strip()
            if val:
                weather_params[key] = val[:200]
    if "weather_read" in tools and weather_op == "none":
        raise GovernedPlanValidationError("weather_operation_required")
    if "weather_read" in tools and weather_op in {"regional_forecast", "current_conditions"} and not weather_params.get("postal_code") and not weather_params.get("location_label"):
        raise GovernedPlanValidationError("weather_parameters_required")
    route_parameters = raw.get("route_parameters")
    if "maps_read" in tools:
        if (not isinstance(route_parameters, dict) or set(route_parameters) != {"origin", "destination"}
                or any(not isinstance(v, str) or not v.strip() or len(v) > 500
                       or any(ord(c) < 32 for c in v) for v in route_parameters.values())):
            raise GovernedPlanValidationError("route_parameters_required")
    elif route_parameters is not None:
        raise GovernedPlanValidationError("route_parameters_without_maps")
    calendar_window = validate_calendar_window(raw.get("calendar_window"), required="calendar_read" in tools)
    plan_out = {
        "schema_version": PLAN_SCHEMA_VERSION,
        "read_objective": objective,
        "structured_intent": {
            "kind": kind,
            "needs_evidence": bool(intent.get("needs_evidence")),
            "write_requested": bool(intent.get("write_requested")),
        },
        "allowed_read_tools": tools,
        "delivery_presentation": presentation,
        "owner_request_verbatim": owner_verbatim,
        "weather_operation": weather_op,
        "weather_parameters": weather_params,
    }
    if route_parameters is not None:
        plan_out["route_parameters"] = {k: v.strip() for k, v in route_parameters.items()}
    if calendar_window:
        plan_out["calendar_window"] = calendar_window
    if raw.get('record_read') is not None:
        if isinstance(raw['record_read'],dict) and raw['record_read'].get('namespace') in {'original_armory','original_armory_registry'} and tools!=['records_read']:
            raise GovernedPlanValidationError('rea_requires_single_records_tool')
        if isinstance(raw['record_read'], dict) and raw['record_read'].get('namespace') == 'tool_catalog' and tools != ['records_read']:
            raise GovernedPlanValidationError('catalog_requires_single_records_tool')
        if isinstance(raw['record_read'], dict) and 'sources' in raw['record_read'] and tools != ['records_read']:
            raise GovernedPlanValidationError('task_sources_requires_single_records_tool')
        if isinstance(raw['record_read'],dict) and raw['record_read'].get('namespace') == 'daily_brief' and tools != ['records_read']:
            raise GovernedPlanValidationError('brief_requires_single_records_tool')
        if 'records_read' not in tools:
            raise GovernedPlanValidationError('record_selection_without_tool')
        try:
            plan_out['record_read'] = validate_record_selection(raw['record_read'])
        except ValueError as exc:
            raise GovernedPlanValidationError(str(exc)) from exc
    if raw.get('document_read') is not None:
        if tools != ['rag_read'] or raw.get('record_read') is not None:
            raise GovernedPlanValidationError('document_selection_requires_single_rag_tool')
        try:
            plan_out['document_read'] = validate_document_read(raw['document_read'])
        except ValueError as exc:
            raise GovernedPlanValidationError(str(exc)) from exc
    return plan_out


def tool_call_success_response() -> dict[str, Any]:
    return {
        "success": True,
        "contentItems": [{"type": "inputText", "text": "Governed read plan validated and recorded for this native turn. Your final message must now be exactly AGENT_TURN. Do not repeat or rewrite the recorded JSON plan or add commentary."}],
    }

# Installed finite model tool schema; adapters remain server-bound.
from api.shared_backend_contract import call_schema as _shared_call_schema
_PLAN_INPUT_SCHEMA['properties']['shared_call']=_shared_call_schema()
