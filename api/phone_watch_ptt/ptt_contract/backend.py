"""Pure mappings of inspected Biggy receipt shapes. No production IO/imports.

These are proposed server-internal wrappers for authorized fixture snapshots.
They are not mobile-accessible endpoints or live adapter registration.
"""
from dataclasses import dataclass
import hashlib
import json
import re

from .admission import Rejected
from .transport import canonical_uuid


@dataclass(frozen=True)
class Binding:
    owner: str  # already authorized, server-resolved identity
    profile: str
    session_id: str
    request_id: str
    digest: str

    def __post_init__(self):
        canonical_uuid(self.request_id)
        if (any(not isinstance(v,str) or not v or len(v)>128 for v in
                (self.owner,self.profile,self.session_id))
                or not isinstance(self.digest,str) or not re.fullmatch(r"[0-9a-f]{64}",self.digest)):
            raise Rejected("invalid_binding")

    @property
    def scope_hash(self):
        return hashlib.sha256((self.profile+":"+self.session_id).encode()).hexdigest()


def opencode_payload_digest(body):
    # Exact inspected api.opencode_start_gate.payload_identity serialization.
    return hashlib.sha256(json.dumps(body,sort_keys=True,separators=(",", ":"),
        ensure_ascii=False,allow_nan=False).encode()).hexdigest()


def native_input_digest(messages):
    # Exact inspected api.biggy_gpt.request_gpt_reply serialization. It hashes
    # full resolved messages/persona/history, not just the ASR transcript.
    return hashlib.sha256(json.dumps(messages,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def check_owner(binding, authorized_owner):
    if binding.owner != authorized_owner:
        raise Rejected("wrong_owner")


def opencode_status(binding, authorized_owner, reservation, journal=None):
    check_owner(binding,authorized_owner)
    if not isinstance(reservation,dict):
        return {"state":"uncertain","reason":"reservation_missing","retry_submit":False}
    expected={"profile":binding.profile,"session_id":binding.session_id,
              "request_id":binding.request_id,"payload_digest":binding.digest}
    if any(reservation.get(k)!=v for k,v in expected.items()):
        raise Rejected("reservation_binding_mismatch")
    state=reservation.get("state")
    mapped={"prepared":"submitting","starting_guarded":"uncertain",
            "started":"processing","settled":"uncertain","cancelled":"cancelled"}.get(state,"uncertain")
    result={"request_id":binding.request_id,"state":mapped,"retry_submit":False,
            "ingress_reserved":True,"text_ready":False,"audio_ready":False}
    stream=reservation.get("stream_id")
    if journal is not None:
        if (not stream or not isinstance(journal,dict) or journal.get("session_id")!=binding.session_id
                or journal.get("run_id")!=stream or journal.get("stream_id")!=stream
                or type(journal.get("terminal")) is not bool):
            raise Rejected("journal_binding_mismatch")
        if journal.get("terminal") is True:
            terminal=journal.get("terminal_state")
            # Stream completion is execution evidence, never an audio/text payload.
            mapped={"completed":"complete","interrupted-by-user":"cancelled",
                    "errored":"failed","tool_limit_reached":"failed",
                    "interrupted-by-crash":"uncertain"}.get(terminal,"uncertain")
            result.update(state=mapped,terminal_evidence=terminal)
    return result


def native_status(binding, authorized_owner, row, admission=None, disposition=None):
    check_owner(binding,authorized_owner)
    if not isinstance(row,dict):
        return {"state":"uncertain","reason":"native_receipt_missing","retry_submit":False}
    if any(row.get(k)!=v for k,v in {"request_id":binding.request_id,
            "scope_hash":binding.scope_hash,"input_hash":binding.digest}.items()):
        raise Rejected("native_binding_mismatch")
    grant=row.get("core_admission")
    accepted=bool(isinstance(grant,dict) and isinstance(admission,dict)
        and all(isinstance(row.get(k),str) and row[k] for k in ("native_thread_id","native_turn_id"))
        and grant.get("status")=="accepted" and grant.get("native_rpc_allowed") is True
        and all(grant.get(k)==v for k,v in {"request_id":binding.request_id,
            "scope_hash":binding.scope_hash,"input_hash":binding.digest}.items())
        and all(isinstance(grant.get(k),str) and grant[k] for k in ("core_execution_id","correlation_id"))
        and admission.get("state")=="accepted" and admission.get("grant")==grant
        and all(admission.get(k)==v for k,v in {"request_id":binding.request_id,
            "scope_hash":binding.scope_hash,"input_hash":binding.digest}.items()))
    result={"request_id":binding.request_id,"state":"uncertain",
            "submission_accepted":accepted,"retry_submit":False,
            "text_ready":False,"audio_ready":False}
    if isinstance(disposition,dict):
        if disposition.get("request_id") != binding.request_id:
            raise Rejected("disposition_binding_mismatch")
        status=disposition.get("status")
        if status=="discussion_completed" and disposition.get("final_answer_recorded") is True and accepted:
            result["state"]="complete"
        elif status in {"governed_handoff_pending"}:
            result["state"]="processing" if accepted else "uncertain"
        elif status=="discussion_requires_review":
            result["review_required"]=True
    # A native completed plan/AGENT_TURN alone is never a completed governed action.
    return result


def opencode_stream_http_status(binding, authorized_owner, reservation, packet):
    """Map actual HTTP shape only after internal authorized reservation binding."""
    result=opencode_status(binding,authorized_owner,reservation)
    stream=(reservation or {}).get("stream_id")
    if (not stream or not isinstance(packet,dict) or packet.get("stream_id")!=stream
            or type(packet.get("active")) is not bool):
        raise Rejected("stream_http_binding_mismatch")
    journal=packet.get("journal")
    if journal is None:
        return {**result,"state":"processing" if packet["active"] else "uncertain"}
    if not isinstance(journal,dict) or "stream_id" in journal:
        raise Rejected("invalid_http_journal")
    # _run_journal_status_payload retains run_id/session but drops stream_id.
    # Restore it ONLY from the verified outer response for internal mapper.
    mapped=opencode_status(binding,authorized_owner,reservation,{**journal,"stream_id":stream})
    if journal.get("terminal") is False and packet["active"] is False:
        mapped.update(state="uncertain",reason="lost_worker_bookkeeping")
    return mapped


def cancellation_ack(binding, authorized_owner, reservation, packet):
    """Control acknowledgment is independent of terminal outcome; never undo."""
    plan=cancellation_plan(binding,authorized_owner,"opencode",reservation)
    if not isinstance(packet,dict):
        raise Rejected("invalid_cancel_ack")
    if plan["action"]=="review_prestart_cancel":
        if (packet.get("session_id")!=binding.session_id or packet.get("request_id")!=binding.request_id
                or packet.get("state")!="cancelled"):
            raise Rejected("cancel_ack_binding_mismatch")
        return {"state":"cancelled","scope":"prestart_only","undo_claimed":False}
    if plan["action"]=="review_stream_cancel":
        if (packet.get("stream_id")!=reservation["stream_id"] or packet.get("ok") is not True
                or type(packet.get("cancelled")) is not bool):
            raise Rejected("cancel_ack_binding_mismatch")
        return {"state":"cancel_requested" if packet["cancelled"] else "uncertain",
                "terminal_verified":False,"undo_claimed":False}
    return {"state":"uncertain","reason":"cancellation_unqualified","undo_claimed":False}


def cancellation_plan(binding, authorized_owner, backend, receipt):
    """Reviewable description only. No URLs are fetched and no callbacks invoked."""
    check_owner(binding,authorized_owner)
    if backend=="opencode":
        opencode_status(binding,authorized_owner,receipt)
        if receipt is None:
            return {"action":"reconcile","reason":"missing_reservation","undo_claimed":False}
        if receipt.get("state")=="cancelled":
            return {"action":"already_cancelled","undo_claimed":False}
        if receipt.get("state")=="prepared":
            return {"action":"review_prestart_cancel","method":"POST",
                "route":"/api/opencode/start-cancel",
                "body":{"session_id":binding.session_id,"request_id":binding.request_id},
                "undo_claimed":False,"execute":False}
        stream=receipt.get("stream_id")
        if receipt.get("state")=="started" and isinstance(stream,str) and re.fullmatch(r"[A-Za-z0-9_-]{1,128}",stream):
            return {"action":"review_stream_cancel","method":"GET",
                "route":"/api/chat/cancel","query":{"stream_id":stream},
                "confirmation_is_only_control_ack":True,"undo_claimed":False,"execute":False}
        return {"action":"reconcile","reason":"no_qualified_stream_cancel","undo_claimed":False}
    return {"action":"reconcile","reason":"native_uuid_cancel_not_qualified","undo_claimed":False}


class DisabledAdapter:
    """Deliberately no injectable live transport or production default."""
    def submit_transcript(self,*args,**kwargs):
        raise Rejected("live_binding_not_qualified")

    def execute_cancellation(self,*args,**kwargs):
        raise Rejected("live_binding_not_qualified")
