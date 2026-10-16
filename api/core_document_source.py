"""Existing library source connector; no new authority, local writes or model calls."""

from __future__ import annotations

import copy
import hashlib
import json
import re
from pathlib import PurePosixPath

DOCUMENT_NAMESPACE = "library_document"
DOCUMENT_TEXT_LIMIT = 120_000
DOCUMENT_FILE_LIMIT = 32 * 1024 * 1024
DOCUMENT_PACKET_LIMIT = 2 * 1024 * 1024
DOCUMENT_CATALOG_ENTRY_LIMIT = 10_000
DOCUMENT_CATALOG_SECONDS = 5
DOCUMENT_GAPS = frozenset(
    {
        "source_selection_unavailable",
        "source_selection_changed",
        "content_revision_conflict",
        "prior_revision_unqualified",
        "source_missing",
        "source_outside_library",
        "source_unreadable",
        "file_byte_limit",
        "file_changed_during_read",
        "unsupported_document_format",
        "extractor_unavailable",
        "extraction_failed",
        "pdf_text_coverage_unverified",
        "empty_extraction",
        "text_char_limit",
        "row_limit",
        "packet_byte_limit",
        "preview_revision_unverified",
        "retrieval_unavailable",
        "no_verified_documents",
        "named_document_not_found",
        "named_document_ambiguous",
        "named_document_catalog_incomplete",
    }
)
DOCUMENT_READ_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "properties": {
        "operation": {"type": "string", "enum": ["search", "detail"]},
        "source": {"type": "string"},
        "selection_hash": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        "limit": {"type": "integer", "minimum": 1, "maximum": 5},
        "target_title": {"type": ["string", "null"], "minLength": 1, "maxLength": 256},
    },
    "required": ["operation"],
}
SELECTION_KEYS = frozenset(
    {
        "schema",
        "namespace",
        "profile",
        "session_id",
        "source",
        "document_revision",
        "content_sha256",
        "provenance",
        "selection_hash",
    }
)
ROW_KEYS = frozenset(
    {
        "source",
        "id",
        "content_sha256",
        "document_revision",
        "provenance",
        "evidence_text",
        "evidence_text_revision_bound",
        "source_observed_at",
    }
)
PROVENANCE_KEYS = frozenset(
    {"title", "url", "selection_store", "file_size", "file_modified_at", "extraction"}
)
EXTRACTION_KEYS = frozenset(
    {"method", "input_content_sha256", "evidence_text_sha256", "complete"}
)
CAPABILITY_KEYS = frozenset(
    {
        "namespace",
        "profile",
        "session_id",
        "qualified",
        "description",
        "operations",
        "revision_field",
        "provenance_fields",
        "owner_approval_coverage",
        "selected_document",
    }
)


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


def _hash(value):
    return hashlib.sha256(_canonical(value).encode()).hexdigest()


def _require(ok, reason):
    if not ok:
        raise ValueError("document_" + reason)


def _digest(value):
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _identity(profile, session_id):
    _require(
        isinstance(profile, str)
        and re.fullmatch(r"[-A-Za-z0-9_]{1,64}", profile)
        and isinstance(session_id, str)
        and 0 < len(session_id) <= 200,
        "identity_invalid",
    )


def _source(value):
    _require(
        isinstance(value, str)
        and 0 < len(value) <= 2048
        and value == value.strip()
        and "\\" not in value
        and not any(c in value for c in "%?#")
        and not any(ord(c) < 32 for c in value)
        and not value.startswith("/")
        and "://" not in value
        and PurePosixPath(value).as_posix() == value
        and all(part not in {"", ".", ".."} for part in value.split("/")),
        "source_invalid",
    )
    _require(
        PurePosixPath(value).suffix.lower() in {".pdf", ".docx", ".doc"},
        "format_unsupported",
    )
    from api.smedley_document_route import library_relpath_from_source

    _require(library_relpath_from_source(value) == value, "source_noncanonical")
    return value


def _revision(value):
    _require(
        value is None
        or (
            isinstance(value, str)
            and 0 < len(value) <= 200
            and not any(ord(c) < 32 for c in value)
        ),
        "native_revision_invalid",
    )
    return value


def _preview_url(source):
    from api.smedley_document_route import sidecar_preview_path

    return sidecar_preview_path(source)


def _validate_selection(value):
    _require(
        isinstance(value, dict)
        and set(value) == SELECTION_KEYS
        and value.get("schema") == "core.document-selection.v1"
        and value.get("namespace") == DOCUMENT_NAMESPACE,
        "selection_shape",
    )
    _identity(value["profile"], value["session_id"])
    _source(value["source"])
    _revision(value["document_revision"])
    _require(
        value["content_sha256"] is None or _digest(value["content_sha256"]),
        "selection_content_hash",
    )
    p = value["provenance"]
    _require(
        isinstance(p, dict)
        and set(p) == {"title", "url", "selection_store"}
        and (
            p["title"] is None or isinstance(p["title"], str) and len(p["title"]) <= 512
        )
        and p["url"] == _preview_url(value["source"])
        and p["selection_store"] == "session.active_document",
        "selection_provenance",
    )
    _require(
        value["selection_hash"]
        == _hash({k: v for k, v in value.items() if k != "selection_hash"}),
        "selection_hash",
    )
    return copy.deepcopy(value)


def capture_document_selection(session):
    """Metadata only. content_sha256 is a prior verified Core hash or null; no file read."""
    profile = str(getattr(session, "profile", None) or "default").strip().lower()
    sid = getattr(session, "session_id", None)
    _identity(profile, sid)
    active = getattr(session, "active_document", None)
    if active is None:
        return None
    _require(isinstance(active, dict), "selection_shape")
    source = _source(active.get("source"))
    revision = _revision(active.get("revision"))
    content_hash = active.get("content_sha256")
    _require(content_hash is None or _digest(content_hash), "selection_content_hash")
    title = active.get("title")
    _require(
        title is None or isinstance(title, str) and len(title) <= 512, "selection_title"
    )
    descriptor = {
        "schema": "core.document-selection.v1",
        "namespace": DOCUMENT_NAMESPACE,
        "profile": profile,
        "session_id": sid,
        "source": source,
        "document_revision": revision,
        "content_sha256": content_hash,
        "provenance": {
            "title": title,
            "url": _preview_url(source),
            "selection_store": "session.active_document",
        },
    }
    descriptor["selection_hash"] = _hash(descriptor)
    return descriptor


def describe_document_source(profile, session_id, selected):
    _identity(profile, session_id)
    if selected is not None:
        selected = _validate_selection(selected)
        _require(
            selected["profile"] == profile and selected["session_id"] == session_id,
            "selection_identity",
        )
    return {
        "namespace": DOCUMENT_NAMESPACE,
        "profile": profile,
        "session_id": session_id,
        "qualified": True,
        "description": "Existing root-confined library documents via existing Core retrieval and local same-byte extraction",
        "operations": ["search", "detail"],
        "revision_field": "content_sha256",
        "provenance_fields": ["source", "document_revision", "source_observed_at"],
        "owner_approval_coverage": "not_an_approval_queue",
        "selected_document": copy.deepcopy(selected),
    }


def validate_document_capability(cap):
    _require(
        isinstance(cap, dict)
        and set(cap) == CAPABILITY_KEYS
        and cap.get("namespace") == DOCUMENT_NAMESPACE
        and cap.get("qualified") is True,
        "capability_shape",
    )
    expected = describe_document_source(
        cap["profile"], cap["session_id"], cap["selected_document"]
    )
    _require(cap == expected, "capability_contract")
    return copy.deepcopy(cap)


def validate_document_read(raw):
    _require(
        isinstance(raw, dict)
        and not set(raw)
        - {"operation", "source", "selection_hash", "limit", "target_title"}
        and raw.get("operation") in {"search", "detail"},
        "read_shape",
    )
    limit = raw.get("limit", 3)
    _require(type(limit) is int and 1 <= limit <= 5, "read_limit")
    target = raw.get("target_title")
    _require(
        target is None
        or isinstance(target, str)
        and 0 < len(target) <= 256
        and target == target.strip()
        and target not in {".", ".."}
        and not any(c in target for c in "/\\%?#:")
        and not any(ord(c) < 32 or ord(c) == 127 for c in target),
        "read_target_title",
    )
    if raw["operation"] == "detail":
        _require(target is None, "detail_target_title")
        source = _source(raw.get("source"))
        selection_hash = raw.get("selection_hash")
        _require(_digest(selection_hash), "read_selection_hash")
    else:
        _require(
            raw.get("selection_hash") is None
            and (raw.get("source") is None or target is None),
            "search_retarget",
        )
        source = _source(raw["source"]) if raw.get("source") is not None else None
        selection_hash = None
    return {
        "operation": raw["operation"],
        "source": source,
        "selection_hash": selection_hash,
        "limit": limit,
        "target_title": target,
    }


def validate_document_source_request(request, caps, plan, binding, operation_id):
    keys = {
        "request_id",
        "session_id",
        "profile",
        "namespace",
        "operation_id",
        "document_read",
        "query",
    }
    _require(
        isinstance(request, dict)
        and set(request) == keys
        and request["namespace"] == DOCUMENT_NAMESPACE,
        "request_shape",
    )
    _require(
        isinstance(caps, list) and isinstance(plan, dict) and isinstance(binding, dict),
        "request_binding",
    )
    qualified = [
        validate_document_capability(c)
        for c in caps
        if isinstance(c, dict) and c.get("namespace") == DOCUMENT_NAMESPACE
    ]
    _require(len(qualified) == 1, "capability_missing")
    cap = qualified[0]
    _require(
        request["request_id"] == binding.get("request_id")
        and request["session_id"] == binding.get("session_id") == cap["session_id"]
        and request["profile"] == cap["profile"]
        and request["operation_id"] == operation_id,
        "request_binding",
    )
    if "conversation_scope_hash" in binding:
        _require(
            binding["conversation_scope_hash"]
            == hashlib.sha256(
                (request["profile"] + ":" + request["session_id"]).encode()
            ).hexdigest(),
            "request_scope",
        )
    query = plan.get("read_objective")
    _require(
        isinstance(query, str)
        and 0 < len(query.strip()) <= 4000
        and query == query.strip()
        and request["query"] == query,
        "query_binding",
    )
    selected = validate_document_read(plan.get("document_read"))
    _require(
        validate_document_read(request["document_read"]) == selected, "read_binding"
    )
    if selected["operation"] == "detail":
        descriptor = cap["selected_document"]
        _require(
            descriptor is not None
            and selected["source"] == descriptor["source"]
            and selected["selection_hash"] == descriptor["selection_hash"],
            "detail_selection_mismatch",
        )
    return copy.deepcopy(request)


def _pdf_snapshot_page_count(snapshot):
    """Qualify the actual same-byte PDF using an already installed local reader."""
    import subprocess
    import shutil

    try:
        from pypdf import PdfReader
    except ImportError:
        PdfReader = None
    try:
        if PdfReader is not None:
            reader = PdfReader(str(snapshot), strict=True)
            _require(not reader.is_encrypted, "pdf_text_coverage_unverified")
            count = len(reader.pages)
            # Force page-tree entries to be read, not merely a declared count.
            for page in reader.pages:
                _require(page.get("/Type") == "/Page", "pdf_text_coverage_unverified")
        else:
            binary = shutil.which("pdfinfo")
            _require(binary is not None, "pdf_text_coverage_unverified")
            result = subprocess.run(
                [binary, str(snapshot)],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
            _require(result.returncode == 0, "pdf_text_coverage_unverified")
            match = re.search(r"^Pages:\s+(\d+)\s*$", result.stdout, re.MULTILINE)
            _require(match is not None, "pdf_text_coverage_unverified")
            _require(
                re.search(r"^Encrypted:\s+no\s*$", result.stdout, re.MULTILINE)
                is not None,
                "pdf_text_coverage_unverified",
            )
            count = int(match.group(1))
        _require(0 < count <= 10000, "pdf_text_coverage_unverified")
        return count
    except Exception as exc:
        raise ValueError("document_pdf_text_coverage_unverified") from exc


def _extract_same_bytes(raw, source):
    """Existing local extractors read only private snapshots of the observed bytes."""
    import subprocess
    import tempfile
    from pathlib import Path

    suffix = PurePosixPath(source).suffix.lower()
    if suffix == ".docx":
        from api.office_documents import preview_office_document

        preview = preview_office_document(source, raw)
        return {
            "text": preview["content"],
            "complete": preview.get("truncated") is not True,
            "gaps": ["text_char_limit"] if preview.get("truncated") is True else [],
            "method": "existing_office_preview_same_bytes",
        }
    with tempfile.TemporaryDirectory(prefix="core-document-") as folder:
        snapshot = Path(folder) / ("source" + suffix)
        snapshot.write_bytes(raw)
        if suffix == ".pdf":
            from api.smedley_document_route import _pdf_page_texts

            count = _pdf_snapshot_page_count(snapshot)
            try:
                pages = _pdf_page_texts(str(snapshot))
            except Exception as exc:
                raise ValueError("document_pdf_text_coverage_unverified") from exc
            _require(
                isinstance(pages, list) and all(isinstance(p, str) for p in pages),
                "pdf_text_coverage_unverified",
            )
            complete = len(pages) == count and all(p.strip() for p in pages)
            text = "\n".join(pages)
            return {
                "text": text,
                "complete": complete,
                "gaps": [] if complete else ["pdf_text_coverage_unverified"],
                "method": "existing_pdf_page_texts_same_bytes",
            }
        if suffix == ".doc":
            # macOS's existing document conversion tool; missing tool is a gap,
            # not a new installation, service or plaintext/source substitution.
            try:
                result = subprocess.run(
                    ["textutil", "-convert", "txt", "-stdout", str(snapshot)],
                    capture_output=True,
                    timeout=30,
                    check=False,
                )
            except FileNotFoundError as exc:
                raise ImportError("existing textutil unavailable") from exc
            _require(result.returncode == 0, "extraction_failed")
            return {
                "text": result.stdout.decode("utf-8", errors="strict"),
                "complete": True,
                "method": "existing_textutil_same_bytes",
            }
    raise ValueError("document_format_unsupported")


def _file_bytes(source, root, *, fileopener=None, max_file_bytes=DOCUMENT_FILE_LIMIT):
    import os
    import stat
    from pathlib import Path

    root_path = Path(root).resolve(strict=True)
    target = (root_path / source).resolve(strict=True)
    _require(
        target != root_path and target.is_relative_to(root_path),
        "source_outside_library",
    )

    def anchored_open(path):
        flags = os.O_RDONLY | os.O_NOFOLLOW
        fd = os.open(root_path, flags | os.O_DIRECTORY)
        try:
            relative = path.relative_to(root_path)
            for component in relative.parts[:-1]:
                next_fd = os.open(component, flags | os.O_DIRECTORY, dir_fd=fd)
                os.close(fd)
                fd = next_fd
            file_fd = os.open(relative.parts[-1], flags, dir_fd=fd)
        finally:
            os.close(fd)
        return os.fdopen(file_fd, "rb")

    opener = fileopener or anchored_open
    with opener(target) as file:
        before = os.fstat(file.fileno())
        _require(stat.S_ISREG(before.st_mode), "source_unreadable")
        _require(0 < before.st_size <= max_file_bytes, "file_byte_limit")
        raw = file.read(max_file_bytes + 1)
        after = os.fstat(file.fileno())
        current = target.stat()

    def fingerprint(s):
        return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)

    _require(
        len(raw) == before.st_size and len(raw) <= max_file_bytes, "file_byte_limit"
    )
    _require(
        fingerprint(before) == fingerprint(after) == fingerprint(current),
        "file_changed_during_read",
    )
    _require(
        (root_path / source).resolve(strict=True) == target
        and target.is_relative_to(root_path),
        "file_changed_during_read",
    )
    return raw, after


def _row_from_file(
    source,
    metadata,
    root,
    *,
    fileopener=None,
    extractor=None,
    clock=None,
    max_file_bytes=DOCUMENT_FILE_LIMIT,
):
    from datetime import datetime, timezone

    raw, info = _file_bytes(
        source, root, fileopener=fileopener, max_file_bytes=max_file_bytes
    )
    digest = hashlib.sha256(raw).hexdigest()
    prior = metadata.get("content_sha256")
    _require(prior is None or prior == digest, "content_revision_conflict")
    observed = (clock or (lambda: datetime.now(timezone.utc)))()
    _require(
        isinstance(observed, datetime)
        and observed.tzinfo is not None
        and observed.utcoffset() is not None,
        "observation_clock",
    )
    extracted = (extractor or _extract_same_bytes)(raw, source)
    _require(
        isinstance(extracted, dict)
        and isinstance(extracted.get("text"), str)
        and type(extracted.get("complete")) is bool
        and isinstance(extracted.get("method"), str)
        and extracted["method"]
        in {
            "existing_pdf_page_texts_same_bytes",
            "existing_office_preview_same_bytes",
            "existing_textutil_same_bytes",
            "injected_same_bytes_extractor",
        },
        "extraction_failed",
    )
    from pathlib import Path

    current_target = (Path(root).resolve(strict=True) / source).resolve(strict=True)
    _require(
        current_target.is_relative_to(Path(root).resolve(strict=True)),
        "source_outside_library",
    )
    current_info = current_target.stat()

    def fingerprint(value):
        return (
            value.st_dev,
            value.st_ino,
            value.st_size,
            value.st_mtime_ns,
            value.st_ctime_ns,
        )

    _require(fingerprint(info) == fingerprint(current_info), "file_changed_during_read")
    text = extracted["text"]
    if not text.strip() and "pdf_text_coverage_unverified" in extracted.get("gaps", []):
        raise ValueError("document_pdf_text_coverage_unverified")
    _require(bool(text.strip()), "empty_extraction")
    complete = extracted["complete"] and len(text) <= DOCUMENT_TEXT_LIMIT
    text = text[:DOCUMENT_TEXT_LIMIT]
    _require(bool(text.strip()), "empty_extraction")
    row = {
        "source": source,
        "id": source,
        "content_sha256": digest,
        "document_revision": metadata.get("document_revision"),
        "provenance": {
            "title": metadata.get("title"),
            "url": _preview_url(source),
            "selection_store": metadata["selection_store"],
            "file_size": len(raw),
            "file_modified_at": datetime.fromtimestamp(
                info.st_mtime, timezone.utc
            ).isoformat(),
            "extraction": {
                "method": extracted["method"],
                "input_content_sha256": digest,
                "evidence_text_sha256": hashlib.sha256(text.encode()).hexdigest(),
                "complete": complete,
            },
        },
        "evidence_text": text,
        "evidence_text_revision_bound": True,
        "source_observed_at": observed.astimezone(timezone.utc).isoformat(),
    }
    gaps = []
    if not extracted["complete"]:
        gaps.extend(extracted.get("gaps") or ["extraction_failed"])
    if len(extracted["text"]) > DOCUMENT_TEXT_LIMIT:
        gaps.append("text_char_limit")
    _require(all(gap in DOCUMENT_GAPS for gap in gaps), "extraction_failed")
    return row, gaps


def _packet(request, rows, gaps, clock=None):
    from datetime import datetime, timezone

    observed = (clock or (lambda: datetime.now(timezone.utc)))()
    _require(
        isinstance(observed, datetime)
        and observed.tzinfo is not None
        and observed.utcoffset() is not None,
        "observation_clock",
    )
    packet = {
        "schema": "core.document-read.v1",
        "namespace": DOCUMENT_NAMESPACE,
        "profile": request["profile"],
        "session_id": request["session_id"],
        "request_id": request["request_id"],
        "operation_id": request["operation_id"],
        "source_observed_at": observed.astimezone(timezone.utc).isoformat(),
        "complete": not gaps,
        "rows": copy.deepcopy(rows),
        "gaps": sorted(set(gaps)),
        "owner_approval_coverage": "not_an_approval_queue",
        "source_revision": _hash(rows),
        "selection_hash": request["document_read"]["selection_hash"],
    }
    if len(_canonical(packet).encode()) > DOCUMENT_PACKET_LIMIT:
        packet.update(
            rows=[],
            gaps=sorted(set(gaps) | {"packet_byte_limit"}),
            complete=False,
            source_revision=_hash([]),
        )
    return packet


def _named_document_candidates(root, target_title):
    """Bounded metadata-only traversal of the existing root; no semantic fallback."""
    import os
    import time
    from pathlib import Path

    root = Path(root).resolve(strict=True)
    pending = [root]
    matches = []
    entries = 0
    deadline = time.monotonic() + DOCUMENT_CATALOG_SECONDS
    incomplete = False
    try:
        while pending:
            directory = pending.pop()
            _require(
                directory.resolve(strict=True).is_relative_to(root),
                "source_outside_library",
            )
            with os.scandir(directory) as listing:
                for entry in listing:
                    entries += 1
                    if (
                        entries > DOCUMENT_CATALOG_ENTRY_LIMIT
                        or time.monotonic() > deadline
                    ):
                        return [], ["named_document_catalog_incomplete"]
                    if entry.is_symlink():
                        incomplete = True
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        pending.append(Path(entry.path))
                        continue
                    path = Path(entry.path)
                    if not entry.is_file(
                        follow_symlinks=False
                    ) or path.suffix.lower() not in {".pdf", ".doc", ".docx"}:
                        continue
                    if target_title not in {path.name, path.stem}:
                        continue
                    source = _source(path.relative_to(root).as_posix())
                    matches.append(
                        {
                            "source": source,
                            "document_revision": None,
                            "content_sha256": None,
                            "title": path.name,
                            "selection_store": "core.library_filename_metadata",
                        }
                    )
    except (OSError, ValueError):
        return [], ["named_document_catalog_incomplete"]
    if incomplete:
        return [], ["named_document_catalog_incomplete"]
    if len(matches) > 1:
        return [], ["named_document_ambiguous"]
    if not matches:
        return [], ["named_document_not_found"]
    return matches, []


def read_document(
    request,
    *,
    verify_disposition,
    capture_current_selection,
    library_root=None,
    retrieve_fn=None,
    extractor=None,
    fileopener=None,
    clock=None,
    max_file_bytes=DOCUMENT_FILE_LIMIT,
    fetchpreview=None,
):
    """All retrieval/file/extraction I/O occurs after the retained Core verifier.

    fetchpreview is deliberately not used: an existing text-only HTTP preview is
    not an attestation that those characters came from the observed file bytes.
    """
    from pathlib import Path
    from api.smedley_document_route import (
        library_root as existing_root,
        retrieve_documents,
    )

    _require(
        isinstance(request, dict)
        and set(request)
        == {
            "request_id",
            "session_id",
            "profile",
            "namespace",
            "operation_id",
            "document_read",
            "query",
        }
        and request.get("namespace") == DOCUMENT_NAMESPACE,
        "request_shape",
    )
    _identity(request.get("profile"), request.get("session_id"))
    _require(
        isinstance(request.get("request_id"), str)
        and bool(request["request_id"])
        and isinstance(request.get("operation_id"), str)
        and bool(request["operation_id"]),
        "request_identity",
    )
    selected = validate_document_read(request["document_read"])
    _require(
        selected == {"target_title": None, **request["document_read"]},
        "read_not_normalized",
    )
    _require(
        isinstance(request["query"], str)
        and 0 < len(request["query"].strip()) <= 4000
        and request["query"] == request["query"].strip(),
        "query_binding",
    )
    _require(
        type(max_file_bytes) is int and 1 <= max_file_bytes <= 64 * 1024 * 1024,
        "file_limit",
    )
    _require(
        callable(verify_disposition)
        and verify_disposition(copy.deepcopy(request)) is True,
        "disposition_unverified",
    )
    _require(callable(capture_current_selection), "selection_capture_missing")
    root = (
        (library_root or existing_root)()
        if callable(library_root) or library_root is None
        else library_root
    )
    _require(
        isinstance(root, (str, Path))
        and bool(str(root))
        and Path(root).is_absolute()
        and Path(root).is_dir(),
        "library_unavailable",
    )
    frozen = None
    candidate_gaps = []
    if selected["operation"] == "detail":
        frozen = _validate_selection(capture_current_selection())
        _require(
            frozen["source"] == selected["source"]
            and frozen["selection_hash"] == selected["selection_hash"]
            and frozen["profile"] == request["profile"]
            and frozen["session_id"] == request["session_id"],
            "source_selection_changed",
        )
        if frozen["document_revision"] is None and frozen["content_sha256"] is None:
            candidate_gaps.append("prior_revision_unqualified")
        candidates = [
            {
                "source": frozen["source"],
                "document_revision": frozen["document_revision"],
                "content_sha256": frozen["content_sha256"],
                "title": frozen["provenance"]["title"],
                "selection_store": "session.active_document",
            }
        ]
    elif selected["source"] is not None:
        candidates = [
            {
                "source": selected["source"],
                "document_revision": None,
                "content_sha256": None,
                "title": PurePosixPath(selected["source"]).name,
                "selection_store": "core.library_filename_metadata",
            }
        ]
    elif selected["target_title"] is not None:
        candidates, candidate_gaps = _named_document_candidates(
            root, selected["target_title"]
        )
    else:
        payload = (retrieve_fn or retrieve_documents)(
            request["query"], topk=selected["limit"]
        )
        _require(
            isinstance(payload, dict) and isinstance(payload.get("matches"), list),
            "retrieval_unavailable",
        )
        candidates = []
        for match in payload["matches"][: selected["limit"] + 1]:
            if not isinstance(match, dict):
                continue
            try:
                source = _source(match.get("source"))
            except ValueError:
                candidate_gaps.append("unsupported_document_format")
                continue
            title = match.get("title")
            identity = match.get("document_identity")
            if title is None and isinstance(identity, dict):
                title = identity.get("title")
            _require(
                title is None or isinstance(title, str) and len(title) <= 512,
                "selection_title",
            )
            candidates.append(
                {
                    "source": source,
                    "document_revision": _revision(match.get("revision")),
                    "content_sha256": None,
                    "title": title,
                    "selection_store": "core.retrieve_documents",
                }
            )
    rows = []
    gaps = list(candidate_gaps)
    seen = set()
    if len(candidates) > selected["limit"]:
        gaps.append("row_limit")
    for candidate in candidates[: selected["limit"]]:
        if candidate["source"] in seen:
            continue
        seen.add(candidate["source"])
        try:
            row, partial = _row_from_file(
                candidate["source"],
                candidate,
                root,
                fileopener=fileopener,
                extractor=extractor,
                clock=clock,
                max_file_bytes=max_file_bytes,
            )
            rows.append(row)
            gaps.extend(partial)
        except FileNotFoundError:
            gaps.append("source_missing")
        except PermissionError:
            gaps.append("source_unreadable")
        except ImportError:
            gaps.append("extractor_unavailable")
        except (ValueError, RuntimeError, OSError) as exc:
            reason = str(exc).removeprefix("document_")
            gaps.append(reason if reason in DOCUMENT_GAPS else "extraction_failed")
    if frozen is not None:
        current = _validate_selection(capture_current_selection())
        _require(current == frozen, "source_selection_changed")
    if not rows and not gaps:
        gaps.append("no_verified_documents")
    packet = _packet(request, rows, gaps, clock)
    validate_document_packet(packet, request, selected_document=frozen)
    return packet


def validate_document_packet(packet, request, *, selected_document=None):
    from datetime import datetime

    keys = {
        "schema",
        "namespace",
        "profile",
        "session_id",
        "request_id",
        "operation_id",
        "source_observed_at",
        "complete",
        "rows",
        "gaps",
        "owner_approval_coverage",
        "source_revision",
        "selection_hash",
    }
    _require(
        isinstance(packet, dict)
        and set(packet) == keys
        and packet["schema"] == "core.document-read.v1",
        "packet_shape",
    )
    for key in ("namespace", "profile", "session_id", "request_id", "operation_id"):
        _require(packet[key] == request.get(key), "packet_binding")
    selected = validate_document_read(request["document_read"])
    _require(
        packet["selection_hash"] == selected["selection_hash"], "packet_selection_hash"
    )
    if selected["operation"] == "search" and selected["source"] is not None:
        _require(
            isinstance(packet["rows"], list) and len(packet["rows"]) <= 1,
            "exact_source_binding",
        )
        for row in packet["rows"]:
            _require(
                isinstance(row, dict)
                and row.get("source") == selected["source"]
                and row.get("document_revision") is None
                and isinstance(row.get("provenance"), dict)
                and row["provenance"].get("title")
                == PurePosixPath(selected["source"]).name
                and row["provenance"].get("selection_store")
                == "core.library_filename_metadata",
                "exact_source_binding",
            )
    if selected["target_title"] is not None:
        _require(
            isinstance(packet["rows"], list) and len(packet["rows"]) <= 1,
            "named_document_binding",
        )
        for row in packet["rows"]:
            _require(isinstance(row, dict), "named_document_binding")
            source = PurePosixPath(_source(row.get("source")))
            provenance = row.get("provenance")
            _require(
                selected["target_title"] in {source.name, source.stem}
                and isinstance(provenance, dict)
                and provenance.get("title") == source.name
                and provenance.get("selection_store")
                == "core.library_filename_metadata",
                "named_document_binding",
            )
    if selected["operation"] == "detail" and selected_document is not None:
        admitted = _validate_selection(selected_document)
        _require(
            admitted["source"] == selected["source"]
            and admitted["selection_hash"] == selected["selection_hash"]
            and admitted["profile"] == request["profile"]
            and admitted["session_id"] == request["session_id"],
            "detail_selection_mismatch",
        )
        if admitted["document_revision"] is None and admitted["content_sha256"] is None:
            _require(
                isinstance(packet["gaps"], list)
                and "prior_revision_unqualified" in packet["gaps"],
                "prior_revision_unqualified",
            )
    _require(
        type(packet["complete"]) is bool
        and isinstance(packet["rows"], list)
        and len(packet["rows"]) <= selected["limit"]
        and isinstance(packet["gaps"], list)
        and len(packet["gaps"]) <= len(DOCUMENT_GAPS)
        and all(g in DOCUMENT_GAPS for g in packet["gaps"])
        and packet["gaps"] == sorted(set(packet["gaps"]))
        and packet["complete"] == (not packet["gaps"])
        and packet["owner_approval_coverage"] == "not_an_approval_queue"
        and packet["source_revision"] == _hash(packet["rows"])
        and len(_canonical(packet).encode()) <= DOCUMENT_PACKET_LIMIT,
        "packet_coverage",
    )
    _require(
        isinstance(packet["source_observed_at"], str)
        and len(packet["source_observed_at"]) <= 80,
        "packet_clock",
    )
    try:
        observed = datetime.fromisoformat(
            packet["source_observed_at"].replace("Z", "+00:00")
        )
    except ValueError as exc:
        raise ValueError("document_packet_clock") from exc
    _require(
        observed.tzinfo is not None and observed.utcoffset() is not None, "packet_clock"
    )
    seen = set()
    for row in packet["rows"]:
        _require(isinstance(row, dict) and set(row) == ROW_KEYS, "row_shape")
        source = _source(row["source"])
        _revision(row["document_revision"])
        _require(
            row["id"] == source
            and source not in seen
            and _digest(row["content_sha256"]),
            "row_identity",
        )
        if selected["operation"] == "detail":
            _require(source == selected["source"], "detail_retarget")
        _require(
            row["evidence_text_revision_bound"] is True
            and isinstance(row["evidence_text"], str)
            and 0 < len(row["evidence_text"]) <= DOCUMENT_TEXT_LIMIT
            and bool(row["evidence_text"].strip()),
            "row_evidence",
        )
        p = row["provenance"]
        _require(
            isinstance(p, dict)
            and set(p) == PROVENANCE_KEYS
            and (
                p["title"] is None
                or isinstance(p["title"], str)
                and len(p["title"]) <= 512
            )
            and p["url"] == _preview_url(source)
            and p["selection_store"]
            in {
                "session.active_document",
                "core.retrieve_documents",
                "core.library_filename_metadata",
            }
            and type(p["file_size"]) is int
            and 0 < p["file_size"] <= 64 * 1024 * 1024,
            "row_provenance",
        )
        x = p["extraction"]
        _require(
            isinstance(x, dict)
            and set(x) == EXTRACTION_KEYS
            and x["method"]
            in {
                "existing_pdf_page_texts_same_bytes",
                "existing_office_preview_same_bytes",
                "existing_textutil_same_bytes",
                "injected_same_bytes_extractor",
            }
            and x["input_content_sha256"] == row["content_sha256"]
            and x["evidence_text_sha256"]
            == hashlib.sha256(row["evidence_text"].encode()).hexdigest()
            and type(x["complete"]) is bool
            and (not packet["complete"] or x["complete"] is True),
            "row_extraction",
        )
        for stamp in (
            p["file_modified_at"],
            row["source_observed_at"],
            packet["source_observed_at"],
        ):
            _require(isinstance(stamp, str) and len(stamp) <= 80, "row_clock")
            try:
                parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError as exc:
                raise ValueError("document_row_clock") from exc
            _require(
                parsed.tzinfo is not None and parsed.utcoffset() is not None,
                "row_clock",
            )
        seen.add(source)
    _require(bool(packet["rows"]) or packet["complete"] is False, "empty_complete")
    return copy.deepcopy(packet)


def document_citations(packet, provided=None):
    refs = [
        {
            "kind": "document",
            "source": row["source"],
            "id": row["id"],
            "content_sha256": row["content_sha256"],
            "document_revision": row["document_revision"],
            "source_observed_at": row["source_observed_at"],
            "title": row["provenance"]["title"],
            "url": row["provenance"]["url"],
        }
        for row in packet["rows"]
    ]
    if provided is None:
        return copy.deepcopy(refs)
    _require(isinstance(provided, list), "citations_shape")
    _require(not packet["rows"] or bool(provided), "citations_missing")
    seen = set()
    for citation in provided:
        _require(
            isinstance(citation, dict)
            and citation in refs
            and citation["source"] not in seen,
            "citation_binding",
        )
        seen.add(citation["source"])
    return copy.deepcopy(provided)


class RuntimeDocumentSource:
    """Root wraps the existing store. Construction observes metadata/root availability only."""

    def __init__(
        self,
        session,
        *,
        root_provider=None,
        retrieve_fn=None,
        extractor=None,
        fileopener=None,
        clock=None,
    ):
        from api.smedley_document_route import library_root
        from pathlib import Path

        self.session = session
        self.root_provider = root_provider or library_root
        self.retrieve_fn = retrieve_fn
        self.extractor = extractor
        self.fileopener = fileopener
        self.clock = clock
        self.unavailable_reason = None
        self.selection_reason = None
        self.capability = None
        try:
            root = self.root_provider()
        except (OSError, ValueError):
            root = ""
        if (
            not isinstance(root, (str, Path))
            or not str(root)
            or not Path(root).is_absolute()
            or not Path(root).is_dir()
        ):
            self.unavailable_reason = "library_root_unavailable"
            return
        self.root = Path(root).resolve()
        profile = str(getattr(session, "profile", None) or "default").strip().lower()
        sid = getattr(session, "session_id", None)
        try:
            selected = capture_document_selection(session)
        except ValueError:
            selected = None
            self.selection_reason = "invalid_document_selection"
        self.capability = describe_document_source(profile, sid, selected)

    def read(self, request, *, verify_disposition):
        _require(self.capability is not None, "library_unavailable")
        _require(
            request.get("profile") == self.capability["profile"]
            and request.get("session_id") == self.capability["session_id"],
            "request_binding",
        )
        selected = validate_document_read(request.get("document_read"))
        if selected["operation"] == "detail":
            admitted = self.capability["selected_document"]
            _require(
                admitted is not None
                and selected["source"] == admitted["source"]
                and selected["selection_hash"] == admitted["selection_hash"],
                "detail_selection_mismatch",
            )
        from pathlib import Path

        current_root = self.root_provider()
        _require(
            current_root and Path(current_root).resolve() == self.root,
            "library_changed",
        )
        packet = read_document(
            request,
            verify_disposition=verify_disposition,
            capture_current_selection=lambda: capture_document_selection(self.session),
            library_root=self.root,
            retrieve_fn=self.retrieve_fn,
            extractor=self.extractor,
            fileopener=self.fileopener,
            clock=self.clock,
        )
        if selected["operation"] == "detail":
            admitted = self.capability["selected_document"]
            for row in packet["rows"]:
                _require(
                    row["document_revision"] == admitted["document_revision"],
                    "native_revision_mismatch",
                )
                _require(
                    admitted["content_sha256"] is None
                    or row["content_sha256"] == admitted["content_sha256"],
                    "content_revision_conflict",
                )
        return packet
