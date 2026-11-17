"""Parse native GPT final-text governed read plans (no tool side effects)."""

from __future__ import annotations

import json
import re
from typing import Any

from api.biggy_gpt_governed_plan import GovernedPlanValidationError, validate_governed_read_plan

_JSON_FENCE = re.compile(
    r"```(?:json)?\s*(\{.*?\})\s*```",
    re.DOTALL | re.IGNORECASE,
)
_AGENT_TURN_TAIL = re.compile(r"\s*AGENT_TURN\s*\Z", re.I)
_PLAN_LINE = re.compile(r"^\s*(\{.*\})\s*$", re.DOTALL)


def extract_native_governed_plan_from_final(text: str) -> dict[str, Any] | None:
    """Return validated plan only when native final contains JSON + AGENT_TURN."""
    raw = str(text or "").strip()
    if not raw or not _AGENT_TURN_TAIL.search(raw):
        return None
    body = _AGENT_TURN_TAIL.sub("", raw).strip()
    if not body:
        return None
    candidate: str | None = None
    m = _JSON_FENCE.search(body)
    if m:
        candidate = m.group(1).strip()
    else:
        m2 = _PLAN_LINE.match(body)
        if m2:
            candidate = m2.group(1).strip()
    if not candidate:
        return None
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        return None
    try:
        plan = validate_governed_read_plan(parsed)
    except GovernedPlanValidationError:
        return None
    plan = dict(plan)
    plan["provenance"] = "native_gpt_json_final"
    return plan


def final_requires_governed_plan(text: str) -> bool:
    return bool(_AGENT_TURN_TAIL.search(str(text or "")))


def is_governed_handoff_reply(text: str, *, governed_plan: dict | None = None) -> bool:
    """True when native final is AGENT_TURN or validated JSON plan + AGENT_TURN tail."""
    raw = str(text or "")
    if governed_plan and isinstance(governed_plan, dict):
        return bool(_AGENT_TURN_TAIL.search(raw))
    if _AGENT_TURN_TAIL.search(raw) and extract_native_governed_plan_from_final(raw):
        return True
    return bool(re.match(r"^\s*AGENT_TURN\s*$", raw, re.I))

_READ_OBJECTIVE_KEY = re.compile(r'"read_objective"\s*:')
_ALLOWED_READ_TOOLS_KEY = re.compile(r'"allowed_read_tools"\s*:')
_STRUCTURED_INTENT_KEY = re.compile(r'"structured_intent"\s*:')


def _strip_agent_turn_tail(text: str) -> str:
    return _AGENT_TURN_TAIL.sub("", str(text or "")).strip()


def _governed_plan_control_json_candidates(body: str) -> list[str]:
    raw = str(body or "").strip()
    if not raw:
        return []
    out: list[str] = []
    m = _JSON_FENCE.search(raw)
    if m:
        out.append(m.group(1).strip())
    m2 = _PLAN_LINE.match(raw)
    if m2:
        out.append(m2.group(1).strip())
    brace = raw.find("{")
    if brace >= 0:
        out.append(raw[brace:].strip())
    return out


def _dict_looks_like_governed_plan_control(obj: dict[str, Any]) -> bool:
    if not str(obj.get("read_objective") or "").strip():
        return False
    intent = obj.get("structured_intent")
    if isinstance(intent, dict):
        return True
    tools = obj.get("allowed_read_tools")
    return isinstance(tools, list) and bool(tools)


def _truncated_json_looks_like_governed_plan_control(fragment: str) -> bool:
    cand = str(fragment or "").strip()
    if not cand.startswith("{") or not _READ_OBJECTIVE_KEY.search(cand):
        return False
    return bool(_ALLOWED_READ_TOOLS_KEY.search(cand) or _STRUCTURED_INTENT_KEY.search(cand))


def local_output_is_governed_plan_control(text: str) -> bool:
    """Detect reserved governed-plan control JSON in model output without requiring AGENT_TURN."""
    raw = str(text or "").strip()
    if not raw:
        return False
    if re.match(r"^\s*AGENT_TURN\s*$", raw, re.I):
        return True
    body = _strip_agent_turn_tail(raw)
    for candidate in _governed_plan_control_json_candidates(body):
        try:
            parsed = json.loads(candidate)
        except json.JSONDecodeError:
            parsed = None
        if isinstance(parsed, dict) and _dict_looks_like_governed_plan_control(parsed):
            return True
        if _truncated_json_looks_like_governed_plan_control(candidate):
            return True
    return False

