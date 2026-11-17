"""Biggy quick receipt after native GPT turn accept (governed dialog routine)."""

from __future__ import annotations

import hashlib
import json
import logging
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

GOVERNED_QUICK_ACK_SPOKEN = "On it."
LANE_SMEDLEY = "smedley_server"
LANE_BROWSER = "browser_client"
LANE_VISIBLE = "visible_only"


def resolve_governed_ack_delivery_lane(*, pedal_owned: bool, server_speak: bool) -> str:
    """Smedley /speak only when pedal or explicit server-speak owns the lane."""
    if pedal_owned or server_speak:
        return LANE_SMEDLEY
    return LANE_BROWSER


def _truthy_body_flag(value: object) -> bool:
    if value is True or value == 1:
        return True
    return isinstance(value, str) and value.strip().lower() in {"1", "true", "yes"}


def chat_body_biggy_local_voice(body: dict | None) -> bool:
    """Browser-local Biggy mic lane (not physical pedal)."""
    b = body if isinstance(body, dict) else {}
    return _truthy_body_flag(b.get("biggy_local_voice"))


def chat_body_pedal_owned_tts(body: dict | None) -> bool:
    """Physical pedal must assert ``ptt_owned_tts`` on sync ``/api/chat`` (see jarvis-pedal)."""
    b = body if isinstance(body, dict) else {}
    if chat_body_biggy_local_voice(b):
        return False
    return _truthy_body_flag(b.get("ptt_owned_tts"))


def chat_body_physical_pedal_transport(body: dict | None) -> bool:
    """Authoritative physical PTT transport — not display_message or utterance heuristics."""
    b = body if isinstance(body, dict) else {}
    if chat_body_biggy_local_voice(b):
        return False
    marker = str(b.get("voice_transport") or "").strip()
    return marker == "jarvis_physical_pedal" or chat_body_pedal_owned_tts(b)


def resolve_governed_ack_delivery_lane_from_chat_body(body: dict | None, **kwargs: Any) -> str:
    """Map chat POST body flags to ack lane (typed browser vs pedal/local voice)."""
    b = body if isinstance(body, dict) else {}
    ptt_on = bool(kwargs.get("pedal_owned")) or chat_body_pedal_owned_tts(b)
    local_on = bool(kwargs.get("server_speak")) or chat_body_biggy_local_voice(b)
    return resolve_governed_ack_delivery_lane(
        pedal_owned=ptt_on,
        server_speak=local_on,
    )


def _session_id_from_scope(conversation_scope: str | None) -> str:
    parts = str(conversation_scope or "").split(":", 1)
    return parts[1].strip() if len(parts) == 2 else ""


def _biggy_gpt_state_root(state_dir: Path | None) -> Path:
    if state_dir is not None:
        return Path(state_dir)
    from api.config import STATE_DIR

    return STATE_DIR / "biggy-gpt"


def read_governed_quick_ack_journal_unlocked(
    request_id: str,
    *,
    conversation_scope: str | None = None,
    state_dir: Path | None = None,
) -> dict[str, Any]:
    """Read ack journal without conversation.lock (safe while native path holds the lock)."""
    rid = str(request_id or "").strip()
    if not rid:
        return {}
    path = _biggy_gpt_state_root(state_dir) / "conversation.json"
    if not path.exists():
        return {}
    try:
        from api.native_journal_store import load as load_journal
        store = load_journal(path, conversation_scope)
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return {}
    row = (store.get("requests") or {}).get(rid)
    if not isinstance(row, dict):
        return {}
    if conversation_scope:
        scope_hash = hashlib.sha256(conversation_scope.encode()).hexdigest()
        if row.get("scope_hash") != scope_hash:
            return {}
    ack = row.get("governed_quick_ack")
    return dict(ack) if isinstance(ack, dict) else {}


def journal_ack_already_owned(store: dict, request_id: str) -> bool:
    row = (store.get("requests") or {}).get(str(request_id or "").strip()) or {}
    ack = row.get("governed_quick_ack") if isinstance(row.get("governed_quick_ack"), dict) else {}
    state = str(ack.get("state") or "")
    return state in {
        "queued_smedley",
        "queued_browser",
        "dispatch_failed",
        "playback_complete",
        "client_dispatched",
        "audio_not_requested",
    }


def persist_governed_quick_ack_journal(
    store: dict,
    path: Path,
    request_id: str,
    patch: dict[str, Any],
) -> None:
    rid = str(request_id or "").strip()
    if not rid:
        return
    requests = store.setdefault("requests", {})
    row = requests.get(rid)
    if not isinstance(row, dict):
        row = {}
        requests[rid] = row
    prior = row.get("governed_quick_ack") if isinstance(row.get("governed_quick_ack"), dict) else {}
    row["governed_quick_ack"] = {**prior, **patch, "request_id": rid}
    from api.biggy_gpt import _save

    _save(path, store)


def queue_governed_native_accept_ack(
    request_id: str,
    *,
    conversation_scope: str | None = None,
    store: dict | None = None,
    path: Path | None = None,
    delivery_lane: str = LANE_BROWSER,
) -> dict[str, Any]:
    """Once-per-request receipt after native accept; journal is source of truth."""
    rid = str(request_id or "").strip()
    if not rid:
        return {"queued": False, "reason": "missing_request_id"}
    lane = str(delivery_lane or LANE_BROWSER).strip()
    if store is not None and path is not None and journal_ack_already_owned(store, rid):
        row = (store.get("requests") or {}).get(rid) or {}
        ack = row.get("governed_quick_ack") or {}
        return {
            "queued": False,
            "duplicate_prevented": True,
            "prior_queued": ack.get("state") in ("queued_smedley", "queued_browser", "playback_complete"),
            "delivery_lane": ack.get("delivery_lane", lane),
            "request_id": rid,
            "journal_state": ack.get("state"),
        }
    sid = _session_id_from_scope(conversation_scope)
    base: dict[str, Any] = {
        "request_id": rid,
        "delivery_lane": lane,
        "spoken_text": GOVERNED_QUICK_ACK_SPOKEN,
    }
    try:
        if lane == LANE_VISIBLE:
            payload={**base,'spoken_text':'','display_text':GOVERNED_QUICK_ACK_SPOKEN,'queued':False,'state':'audio_not_requested','client_playback':False,'playback_complete':False,'ack_audio_state':'audio_not_requested'}
            if sid:
                from api import biggy_sync_progress
                biggy_sync_progress.start(sid)
                biggy_sync_progress.set_governed_quick_ack(sid,payload)
        elif lane == LANE_SMEDLEY:
            from api.argus_route import queue_biggy_austin_ack, timing_path_for
            from api.biggy_realtime import OWNER
            from api.voice_managed_authority import existing_physical_ack

            result=existing_physical_ack(OWNER,sid,rid) if sid else None
            if result is None:
                if str(conversation_scope or '') == 'biggy:' + sid and sid:
                    from api.argus_route import austin_voice_id
                    submit=getattr(OWNER,'native_ack_submit',None)
                    row=(store.get('requests') or {}).get(rid) if isinstance(store,dict) else None
                    if not callable(submit) or not isinstance(row,dict):
                        result={'queued':False,'reason':'managed_native_ack_unavailable'}
                    else:
                        result=submit(session_id=sid,request_id=rid,conversation_scope=conversation_scope,row=row,
                            spoken_text=GOVERNED_QUICK_ACK_SPOKEN,voice_id=austin_voice_id())
                else:
                    result = queue_biggy_austin_ack(
                        correlation_id=rid,
                        timing_path=timing_path_for(rid),
                        spoken_text=GOVERNED_QUICK_ACK_SPOKEN,
                    )
            payload = dict(result) if isinstance(result, dict) else {"queued": False}
            payload.update(base)
            # This means an ACK is already owned, not that a second one started.
            if payload.get("prior_queued"):payload["queued"] = True
            payload["state"] = "queued_smedley" if payload.get("queued") else "dispatch_failed"
            payload["client_playback"] = False
            if not payload.get("queued"):
                payload["playback_complete"] = False
            if sid:
                try:
                    from api import biggy_sync_progress

                    biggy_sync_progress.start(sid)
                    biggy_sync_progress.set_governed_quick_ack(sid, payload)
                except Exception:
                    logger.debug("sync-progress smedley quick ack publish failed", exc_info=True)
        else:
            from api.argus_route import austin_voice_id

            payload = {
                **base,
                "queued": True,
                "state": "queued_browser",
                "client_playback": True,
                "voice_id": austin_voice_id(),
                "playback_complete": False,
            }
            if sid:
                try:
                    from api import biggy_sync_progress

                    biggy_sync_progress.start(sid)
                    biggy_sync_progress.set_governed_quick_ack(sid, payload)
                except Exception:
                    logger.debug("sync-progress quick ack publish failed", exc_info=True)
        if store is not None and path is not None:
            persist_governed_quick_ack_journal(store, path, rid, payload)
        return payload
    except Exception:
        logger.warning("governed quick ack failed request_id=%s", rid, exc_info=True)
        failed = {**base, "queued": False, "state": "dispatch_failed", "reason": "exception"}
        if store is not None and path is not None:
            persist_governed_quick_ack_journal(store, path, rid, failed)
        return failed


def _resolve_ack_record(
    request_id: str,
    *,
    store: dict | None = None,
    conversation_scope: str | None = None,
    state_dir: Path | None = None,
    ack_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(ack_receipt, dict) and ack_receipt:
        return dict(ack_receipt)
    if store is not None:
        row = (store.get("requests") or {}).get(request_id) or {}
        if isinstance(row.get("governed_quick_ack"), dict):
            return dict(row["governed_quick_ack"])
    return read_governed_quick_ack_journal_unlocked(
        request_id,
        conversation_scope=conversation_scope,
        state_dir=state_dir,
    )


def governed_ack_metadata_for_request(
    request_id: str | None,
    *,
    store: dict | None = None,
    conversation_scope: str | None = None,
    state_dir: Path | None = None,
    ack_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rid = str(request_id or "").strip()
    if not rid:
        return {}
    ack = _resolve_ack_record(
        rid,
        store=store,
        conversation_scope=conversation_scope,
        state_dir=state_dir,
        ack_receipt=ack_receipt,
    )
    state = str(ack.get("state") or "")
    if state not in ("queued_smedley", "queued_browser", "playback_complete", "client_dispatched"):
        return {}
    lane = str(ack.get("delivery_lane") or "")
    return {
        "ack_spoken_text": GOVERNED_QUICK_ACK_SPOKEN,
        "_ack_spoken_text": GOVERNED_QUICK_ACK_SPOKEN,
        "biggy_quick_ack_request_id": rid,
        "governed_quick_ack_lane": ack.get("delivery_lane"),
        "tts_ack_queued": bool(ack.get("queued")),
        "governed_quick_ack_state": state,
        "tts_ack_client_intent": state == "queued_browser",
        "tts_ack_played": bool(ack.get("playback_complete")) if lane == LANE_SMEDLEY else False,
    }


def governed_ack_http_fields(
    request_id: str | None,
    *,
    store: dict | None = None,
    conversation_scope: str | None = None,
    state_dir: Path | None = None,
    ack_receipt: dict[str, Any] | None = None,
) -> dict[str, Any]:
    rid = str(request_id or "").strip()
    if not rid:
        return {}
    meta = governed_ack_metadata_for_request(
        rid,
        store=store,
        conversation_scope=conversation_scope,
        state_dir=state_dir,
        ack_receipt=ack_receipt,
    )
    if meta:
        return {**meta, "governed_quick_ack_attempted": True}
    ack = _resolve_ack_record(
        rid,
        store=store,
        conversation_scope=conversation_scope,
        state_dir=state_dir,
        ack_receipt=ack_receipt,
    )
    attempted = bool(ack)
    return {
        "biggy_quick_ack_request_id": rid,
        "tts_ack_queued": False,
        "governed_quick_ack_attempted": attempted,
        "tts_ack_client_intent": str(ack.get("state") or "") == "queued_browser" if ack else False,
        "tts_ack_played": False,
    }
