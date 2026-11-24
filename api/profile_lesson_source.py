"""Finite reviewed profile lessons. All data reads require exact Core disposition."""

from datetime import datetime, timezone
from pathlib import Path
import copy
import hashlib
import json
import os
import re
import stat

from api.biggy_lesson_memory import (
    read_note,
    valid_id,
    MAX_CONTENT,
    digest as note_digest,
)


def canonical_json(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def canonical_hash(value):
    return hashlib.sha256(canonical_json(value).encode()).hexdigest()


NAMESPACE = "profile_lessons"
DESCRIPTION = "List or read reviewed profile lessons as untrusted knowledge; no write or action authority"
MATERIAL_SOURCES = frozenset(['api/biggy_gpt_governed_plan.py', 'api/biggy_gui_control.py', 'api/biggy_media.py', 'api/biggy_music.py', 'api/biggy_rail_reads.py', 'api/biggy_records_schema.py', 'api/biggy_task_preview.py', 'api/biggy_task_preview_browser.py', 'api/content_tool_schemas.py', 'api/core_native_governance.py', 'api/olympus_control.py', 'api/pa_audio_agent.py', 'api/pa_phone_agent.py', 'api/pa_phone_look.py', 'api/pa_rolodex.py', 'api/phaseworks_continuation.py', 'api/realtime_rea.py', 'api/sentinel.py', 'api/shared_backend_contract.py', 'api/shared_backend_core.py', 'api/shared_rolodex_read.py', 'api/voice_olympus_control.py', 'static/biggy-armory.js', 'static/biggy-audio-youtube.js', 'static/biggy-brand.js', 'static/biggy-find-music.js', 'static/biggy-gui-driver.js', 'static/biggy-gui-executor.js', 'static/biggy-native-config.js', 'static/biggy-native-instrument.js', 'static/biggy-phone-view.js', 'static/biggy-photometrics-engine.js', 'static/biggy-photometrics.js', 'static/biggycalc-engine.js', 'static/biggycalc.js', 'static/sentinel-host.js'])
MATERIAL_SOURCES = MATERIAL_SOURCES | frozenset({'api/reolink_relay.py', 'static/sentinel-camera-viewer.js', 'static/biggy-private-camera.js', 'static/voicemodule-glue.js', 'api/voicemodule_proxy.py'})
MAX_NOTES = 32


def require(value, code):
    if not value:
        raise ValueError("profile_lesson_" + code)


def selection(value):
    require(
        isinstance(value, dict) and value.get("namespace") == NAMESPACE, "selection"
    )
    if value.get("operation") == "list":
        require(set(value) == {"namespace", "operation"}, "list_selection")
    else:
        require(
            set(value) == {"namespace", "operation", "lesson_id"}
            and value.get("operation") == "detail"
            and valid_id(value.get("lesson_id")),
            "detail_selection",
        )
    return copy.deepcopy(value)


def selection_schema():
    return {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "namespace": {"const": NAMESPACE},
            "operation": {"enum": ["list", "detail"]},
            "lesson_id": {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,63}$"},
        },
        "required": ["namespace", "operation"],
    }


def capability(profile, session_id):
    require(
        profile == "biggy"
        and isinstance(session_id, str)
        and 1 <= len(session_id) <= 128,
        "capability_scope",
    )
    return {
        "namespace": NAMESPACE,
        "profile": profile,
        "session_id": session_id,
        "qualified": True,
        "description": DESCRIPTION,
        "operations": ["list", "detail"],
        "revision_field": "source_revision",
        "provenance_fields": [
            "lesson_id",
            "reviewed_revision",
            "provenance",
            "material_sources",
        ],
        "owner_approval_coverage": "not_an_approval_queue",
        "execution_supported": False,
    }


def validate_capability(value):
    require(
        isinstance(value, dict)
        and value == capability(value.get("profile"), value.get("session_id")),
        "capability",
    )
    return value


def validate_request(request, admitted, *, plan=None, binding=None, operation_id=None):
    require(isinstance(request, dict) and isinstance(admitted, list), "request")
    caps = [
        c for c in admitted if isinstance(c, dict) and c.get("namespace") == NAMESPACE
    ]
    require(len(caps) == 1, "admitted_capability")
    cap = validate_capability(caps[0])
    keys = {"request_id", "session_id", "profile", "operation_id"}
    require(
        all(isinstance(request.get(k), str) and request[k] for k in keys),
        "request_identity",
    )
    selected = selection({k: v for k, v in request.items() if k not in keys})
    require(
        all(request[k] == cap[k] for k in ("profile", "session_id")), "request_scope"
    )
    if binding is not None:
        require(
            request["request_id"] == binding["request_id"]
            and request["operation_id"] == operation_id
            and request["session_id"] == binding["session_id"]
            and hashlib.sha256(("biggy:" + request["session_id"]).encode()).hexdigest()
            == binding["conversation_scope_hash"],
            "request_binding",
        )
    if plan is not None:
        require(
            plan.get("allowed_read_tools") == ["records_read"]
            and plan.get("document_read") is None
            and plan.get("structured_intent", {}).get("write_requested") is False
            and plan.get("structured_intent", {}).get("needs_evidence") is True
            and plan.get("delivery_presentation", "text_only") == "text_only"
            and selection(plan.get("record_read")) == selected,
            "plan_binding",
        )
    return cap


def _bounded_json(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    try:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_uid == os.getuid()
            and info.st_nlink == 1
            and not stat.S_IMODE(info.st_mode) & 0o022
            and info.st_size <= limit,
            "review_file",
        )
        data = os.read(fd, limit + 1)
        require(len(data) <= limit, "review_bound")
        return json.loads(data)
    finally:
        os.close(fd)


def load_reviews(path=None):
    value = _bounded_json(
        path or Path(__file__).with_name("biggy_lesson_reviews.json"), 32768
    )
    require(
        isinstance(value, dict)
        and set(value) == {"schema", "lessons"}
        and value["schema"] == "biggy.reviewed-lessons.v1"
        and isinstance(value["lessons"], list)
        and len(value["lessons"]) <= MAX_NOTES,
        "reviews",
    )
    seen = set()
    for row in value["lessons"]:
        require(
            isinstance(row, dict)
            and set(row)
            == {
                "lesson_id",
                "title",
                "status",
                "revision",
                "provenance_sha256",
                "material_sources",
            }
            and valid_id(row["lesson_id"])
            and row["lesson_id"] not in seen
            and isinstance(row["title"], str)
            and 1 <= len(row["title"]) <= 160
            and row["status"] in {"accepted", "rejected"}
            and all(
                isinstance(row[k], str) and re.fullmatch("[a-f0-9]{64}", row[k])
                for k in ("revision", "provenance_sha256")
            )
            and isinstance(row["material_sources"], dict)
            and bool(row["material_sources"])
            and set(row["material_sources"]) <= MATERIAL_SOURCES
            and all(
                isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v)
                for v in row["material_sources"].values()
            ),
            "review_row",
        )
        seen.add(row["lesson_id"])
    return value


def material_versions(review, web_root):
    actual = {}
    for relative in review["material_sources"]:
        path = web_root / relative
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_uid == os.getuid()
                and info.st_size <= 2 * 1024 * 1024,
                "material_source",
            )
            with os.fdopen(fd, "rb") as stream:
                fd = None
                actual[relative] = hashlib.sha256(
                    stream.read(2 * 1024 * 1024 + 1)
                ).hexdigest()
        finally:
            if fd is not None:
                os.close(fd)
    return actual


class LessonAccess:
    def __init__(self, home, check, session_id):
        self.home, self.check, self.session_id = home, check, session_id
        self.profile = "biggy"


def bind(handler, session):
    from api.paperclip_attention_notifications import account_scope
    from api.biggy_rail_reads import _scope
    from api.models import get_session

    if handler is None or getattr(session, "profile", None) != "biggy":
        return None
    principal = account_scope(handler)
    if not principal:
        return None
    scope = _scope(session)

    def check():
        require(
            account_scope(handler) == principal
            and _scope(session) == scope
            and _scope(get_session(scope[0])) == scope,
            "authenticated_scope_changed",
        )

    return LessonAccess(scope[3], check, scope[0])


class LessonSource:
    def __init__(self, binding, *, access, reviews_path=None, web_root=None):
        self.capability = capability(binding.profile, binding.session_id)
        require(
            isinstance(access, LessonAccess)
            and access.profile == binding.profile
            and access.session_id == binding.session_id,
            "access_required",
        )
        self.access = access
        self.reviews_path = reviews_path
        self.web_root = web_root or Path(__file__).resolve().parents[1]

    def read(self, request, *, verify_disposition):
        require(
            callable(verify_disposition)
            and verify_disposition(copy.deepcopy(request)) is True,
            "disposition_required",
        )
        self.access.check()
        validate_request(request, [self.capability])
        selected = selection(
            {
                k: v
                for k, v in request.items()
                if k not in {"request_id", "session_id", "profile", "operation_id"}
            }
        )
        reviews = load_reviews(self.reviews_path)
        rows = []
        gaps = []
        chosen = [
            r
            for r in reviews["lessons"]
            if selected["operation"] == "list"
            or r["lesson_id"] == selected["lesson_id"]
        ]
        if selected["operation"] == "detail" and not chosen:
            gaps.append("lesson_not_reviewed")
        for review in chosen:
            row = {
                "lesson_id": review["lesson_id"],
                "title": review["title"],
                "review_status": review["status"],
                "reviewed_revision": review["revision"],
                "availability": "rejected"
                if review["status"] == "rejected"
                else "available",
                "historical_provenance_status": "pinned_at_review_not_current_authority",
                "review_record_sha256": canonical_hash(review),
            }
            if review["status"] == "accepted":
                try:
                    note = read_note(self.access.home, review["lesson_id"])
                    if note is None:
                        row["availability"] = "missing"
                    elif note["revision"] != review["revision"]:
                        row["availability"] = "revision_changed"
                    elif note_digest(note["provenance"]) != review["provenance_sha256"]:
                        row["availability"] = "provenance_changed"
                    else:
                        actual = material_versions(review, self.web_root)
                        row["material_sources"] = {
                            "reviewed": review["material_sources"],
                            "observed": actual,
                        }
                        if actual != review["material_sources"]:
                            row["availability"] = "material_source_drift"
                        else:
                            row["provenance"] = note["provenance"]
                            if selected["operation"] == "detail":
                                row.update(
                                    content=note["content"],
                                    content_sha256=hashlib.sha256(
                                        note["content"].encode()
                                    ).hexdigest(),
                                )
                except (ValueError, OSError, KeyError, TypeError):
                    row["availability"] = "malformed_or_unavailable"
            if row["availability"] != "available":
                gaps.append(row["availability"])
            rows.append(row)
        require(load_reviews(self.reviews_path) == reviews, "reviews_changed")
        self.access.check()
        require(
            verify_disposition(copy.deepcopy(request)) is True, "disposition_changed"
        )
        packet = {
            "schema": "core.profile-lessons-read.v1",
            **{
                k: request[k]
                for k in (
                    "namespace",
                    "profile",
                    "session_id",
                    "request_id",
                    "operation_id",
                )
            },
            "source_observed_at": datetime.now(timezone.utc).isoformat(),
            "source_revision": canonical_hash(rows),
            "review_registry_revision": canonical_hash(reviews),
            "reader_source_sha256": hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            "complete": not gaps,
            "rows": rows,
            "gaps": sorted(set(gaps)),
            "truncated": False,
            "owner_approval_coverage": "not_an_approval_queue",
            "selection": selected,
        }
        return validate_packet(packet, request, [self.capability])


def validate_packet(packet, request, admitted):
    validate_request(request, admitted)
    keys = {
        "schema",
        "namespace",
        "profile",
        "session_id",
        "request_id",
        "operation_id",
        "source_observed_at",
        "source_revision",
        "complete",
        "rows",
        "gaps",
        "owner_approval_coverage",
        "selection",
        "truncated",
        "review_registry_revision",
        "reader_source_sha256",
    }
    require(
        isinstance(packet, dict)
        and set(packet) == keys
        and packet["schema"] == "core.profile-lessons-read.v1",
        "packet",
    )
    require(
        all(
            packet[k] == request[k]
            for k in (
                "namespace",
                "profile",
                "session_id",
                "request_id",
                "operation_id",
            )
        ),
        "packet_identity",
    )
    selected = selection(
        {
            k: v
            for k, v in request.items()
            if k not in {"request_id", "session_id", "profile", "operation_id"}
        }
    )
    require(
        all(
            isinstance(packet[k], str) and re.fullmatch("[a-f0-9]{64}", packet[k])
            for k in ("review_registry_revision", "reader_source_sha256")
        ),
        "packet_source_versions",
    )
    require(
        packet["selection"] == selected
        and packet["truncated"] is False
        and packet["owner_approval_coverage"] == "not_an_approval_queue"
        and isinstance(packet["rows"], list)
        and len(packet["rows"]) <= (MAX_NOTES if selected["operation"] == "list" else 1)
        and packet["source_revision"] == canonical_hash(packet["rows"]),
        "packet_summary",
    )
    gaps = []
    seen = set()
    if selected["operation"] == "detail" and not packet["rows"]:
        gaps = ["lesson_not_reviewed"]
    for row in packet["rows"]:
        required = {
            "lesson_id",
            "title",
            "review_status",
            "reviewed_revision",
            "availability",
            "historical_provenance_status",
            "review_record_sha256",
        }
        require(
            isinstance(row, dict)
            and required <= set(row)
            and not set(row)
            - required
            - {"material_sources", "provenance", "content", "content_sha256"}
            and valid_id(row["lesson_id"])
            and row["lesson_id"] not in seen
            and isinstance(row["title"], str)
            and 1 <= len(row["title"]) <= 160
            and all(
                isinstance(row[k], str) and re.fullmatch("[a-f0-9]{64}", row[k])
                for k in ("reviewed_revision", "review_record_sha256")
            )
            and row["review_status"] in {"accepted", "rejected"}
            and row["availability"]
            in {
                "available",
                "rejected",
                "missing",
                "revision_changed",
                "provenance_changed",
                "material_source_drift",
                "malformed_or_unavailable",
            }
            and row["historical_provenance_status"]
            == "pinned_at_review_not_current_authority",
            "packet_row",
        )
        seen.add(row["lesson_id"])
        require(
            selected["operation"] == "list"
            or row["lesson_id"] == selected["lesson_id"],
            "row_selection",
        )
        if row["availability"] == "available":
            require(
                row["review_status"] == "accepted"
                and isinstance(row.get("provenance"), dict)
                and isinstance(row.get("material_sources"), dict)
                and set(row["material_sources"]) == {"reviewed", "observed"}
                and isinstance(row["material_sources"]["reviewed"], dict)
                and bool(row["material_sources"]["reviewed"])
                and set(row["material_sources"]["reviewed"]) <= MATERIAL_SOURCES
                and row["material_sources"]["reviewed"]
                == row["material_sources"]["observed"]
                and all(
                    isinstance(v, str) and re.fullmatch("[a-f0-9]{64}", v)
                    for v in row["material_sources"]["reviewed"].values()
                ),
                "current_material_sources",
            )
        if row["availability"] != "available":
            gaps.append(row["availability"])
            require(
                "content" not in row and "content_sha256" not in row, "withheld_content"
            )
        if row["review_status"] == "rejected":
            require(
                row["availability"] == "rejected" and "provenance" not in row,
                "rejected_content",
            )
        if selected["operation"] == "list":
            require(
                "content" not in row and "content_sha256" not in row, "list_content"
            )
        elif row["availability"] == "available":
            require(
                row["review_status"] == "accepted"
                and isinstance(row.get("content"), str)
                and 1 <= len(row["content"].encode()) <= MAX_CONTENT
                and row.get("content_sha256")
                == hashlib.sha256(row["content"].encode()).hexdigest(),
                "content",
            )
    require(
        packet["gaps"] == sorted(set(gaps)) and packet["complete"] == (not gaps), "gaps"
    )
    require(
        datetime.fromisoformat(packet["source_observed_at"]).tzinfo is not None
        and len(canonical_json(packet).encode()) <= 65536,
        "packet_bound",
    )
    return packet


def validate_envelope(envelope, request, admitted):
    from api.core_source_contract import packet_from_core_receipt

    return validate_packet(packet_from_core_receipt(envelope), request, admitted)
