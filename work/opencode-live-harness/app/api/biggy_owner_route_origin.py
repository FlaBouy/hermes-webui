"""Explicit owner route origin binding and route-clarification follow-up (no weather inference)."""

from __future__ import annotations

import json
import os
import re
from typing import Any

_ROUTE_ORIGIN_LABEL_ENV = (
    "HERMES_BIGGY_OWNER_ROUTE_ORIGIN",
    "BIGGY_OWNER_ROUTE_ORIGIN",
)
_ROUTE_ORIGIN_ZIP_ENV = (
    "HERMES_BIGGY_OWNER_ROUTE_ORIGIN_ZIP",
    "BIGGY_OWNER_ROUTE_ORIGIN_ZIP",
)
_SAFE_ZIP = re.compile(r"^\d{5}$")
_MAX_LABEL = 240

_ORIGIN_SUPPLY = re.compile(
    r"(?i)^(?:"
    r"starting\s+point\s+(?:will\s+be|is)\s+(.+?)"
    r"|start(?:ing)?\s+from\s+(.+?)"
    r")\s*\.?\s*$"
)
_ASSISTANT_ORIGIN_ASK = re.compile(
    r"(?i)\b(?:where\s+are\s+you\s+starting|what(?:'s|\s+is)\s+your\s+starting\s+point|"
    r"default\s+start\s+point|name\s+the\s+starting)\b"
)
_ROUTE_DEST_FROM_ASSISTANT = re.compile(
    r"(?i)\b(?:route|map|drive|trip)\s+to\s+(.+?)(?:\?|\.|$)"
)
_ROUTE_DEST_FROM_USER = re.compile(
    r"(?i)\b(?:map|route|drive|trip)\b.{0,60}\bto\s+(.+?)(?:\.|$)"
)
_NATIVE_MAP_USER = re.compile(
    r"(?i)\b(?:have|ask)\s+(?:argus|artis)\b.*\b(?:map|route|drive|trip)\b"
)


def resolve_explicit_owner_route_origin() -> dict[str, str] | None:
    """Return owner-configured route origin only when explicitly set (never from weather)."""
    label = ""
    for key in _ROUTE_ORIGIN_LABEL_ENV:
        value = str(os.environ.get(key) or "").strip()
        if value:
            label = value
            break
    if not label:
        # Existing Core travel default, retained as owner route configuration.
        # This is not inferred from a weather location or current geolocation.
        from api.config import STATE_DIR
        try:
            from pathlib import Path
            config = Path(STATE_DIR) / "owner-route-origin.json"
            if config.stat().st_size <= 4096:
                saved = json.loads(config.read_text())
                if saved.get("source") == "existing_core_travel_default":
                    label = str(saved.get("origin") or "").strip()
        except (OSError, ValueError, TypeError):
            pass
    if not label or len(label) > _MAX_LABEL:
        return None
    zip_code = ""
    for key in _ROUTE_ORIGIN_ZIP_ENV:
        value = str(os.environ.get(key) or "").strip()
        if _SAFE_ZIP.fullmatch(value):
            zip_code = value
            break
    out: dict[str, str] = {
        "label": label,
        "source": "explicit_owner_route_origin_env",
    }
    if zip_code:
        out["zip"] = zip_code
    return out


def owner_route_origin_context_block() -> str:
    resolved = resolve_explicit_owner_route_origin()
    if not resolved:
        return ""
    payload = {
        **resolved,
        "binding": "explicit_owner_route_origin",
        "instruction": (
            "For map/route/travel asks without a start in the current owner message, "
            "you may use this configured route origin. If the owner names a different "
            "start in this turn, that override wins. Do not infer departure from weather "
            "ZIP or forecast location."
        ),
    }
    return (
        "OWNER CONFIGURED ROUTE ORIGIN (explicit binding only; current owner message wins):\n"
        + json.dumps(payload, ensure_ascii=True)
    )


def extract_owner_supplied_origin(message: str) -> str | None:
    text = str(message or "").strip()
    if not text:
        return None
    match = _ORIGIN_SUPPLY.match(text)
    if not match:
        return None
    origin = match.group(1) or match.group(2)
    origin = re.sub(r"\s+", " ", str(origin or "")).strip(" .")
    if not origin or len(origin) > _MAX_LABEL:
        return None
    if re.search(r"(?i)\b(?:argus|artis)\b", origin):
        return None
    return origin


def _route_clarification_scan_end(messages: list, current: str) -> int | None:
    """Highest transcript index to scan from when correlating a pending owner origin supply.

    The current utterance may not be persisted yet (voice/browser handoff fetches session
    before begin() appends the user row). Reject when the durable tail is a different user
    turn (stale session or intervening unrelated message).
    """
    if not messages:
        return None
    last = messages[-1]
    if not isinstance(last, dict):
        return None
    role = last.get("role")
    if role == "user":
        last_content = str(last.get("content") or "").strip()
        if last_content == current:
            return len(messages) - 2
        if last_content:
            return None
        return len(messages) - 1
    if role == "assistant":
        return len(messages) - 1
    return None


def _pending_route_clarification(messages: Any, *, current_text: str) -> str | None:
    """Correlate origin supply to the nearest native map handoff + origin ask."""
    if not isinstance(messages, list):
        return None
    current = str(current_text or "").strip()
    if not current:
        return None
    rows = [item for item in messages if isinstance(item, dict)]
    if not rows:
        return None
    scan_end = _route_clarification_scan_end(rows, current)
    if scan_end is None:
        return None

    origin_ask_idx = None
    destination = None
    native_idx = None
    max_lookback = 8
    start = max(0, scan_end - (max_lookback - 1))
    for idx in range(scan_end, start - 1, -1):
        item = rows[idx]
        role = item.get("role")
        content = str(item.get("content") or "")
        if role == "assistant" and origin_ask_idx is None:
            if _ASSISTANT_ORIGIN_ASK.search(content) and re.search(
                r"(?i)\b(?:route|map|drive|trip)\b", content
            ):
                dest_match = _ROUTE_DEST_FROM_ASSISTANT.search(content)
                if dest_match:
                    destination = dest_match.group(1).strip()
                origin_ask_idx = idx
            continue
        if role == "user" and origin_ask_idx is not None and native_idx is None:
            if item.get("biggy_native_request_id") and _NATIVE_MAP_USER.search(content):
                user_dest = _ROUTE_DEST_FROM_USER.search(content)
                if user_dest:
                    destination = destination or user_dest.group(1).strip()
                native_idx = idx
                break
        if role == "user" and origin_ask_idx is None:
            if item.get("biggy_native_request_id") and _NATIVE_MAP_USER.search(content):
                # Stale unrelated native map below a newer thread — stop.
                break

    if origin_ask_idx is None or native_idx is None or not destination:
        return None
    if native_idx >= origin_ask_idx:
        return None
    destination = re.sub(r"\s+", " ", destination).strip(" .")
    return destination


def _owner_text_without_library_appendix(message: str) -> str:
    text = str(message or "").strip()
    return re.split(
        r"(?i)\n?\s*[—-]{4,}\s*library\s+matches\s*[—-]{4,}\s*",
        text,
        maxsplit=1,
    )[0].strip()


def argus_route_origin_clarification_followup(session, message: str) -> str | None:
    """Bind owner origin supply after a route-start clarification into an Argus map objective."""
    text = _owner_text_without_library_appendix(message)
    origin = extract_owner_supplied_origin(text)
    if not origin:
        return None
    destination = _pending_route_clarification(
        getattr(session, "messages", None),
        current_text=text,
    )
    if not destination:
        return None
    return (
        "Have ARGUS map a driving route from "
        + origin
        + " to "
        + destination
        + ". Use the owner's stated start exactly; do not ask again for a default "
        "origin when this message names one. Owner follow-up: "
        + text
    )
