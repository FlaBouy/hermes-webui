"""Fixture-only WAV validation and durable request identity.

Caller supplies an ALREADY authorized owner/device/conversation binding. This
module does not authenticate devices and must not be mounted as an endpoint.
It has no dispatch implementation. A marked dispatch intent cannot be replayed.
"""
from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import struct
import uuid
import wave
from datetime import datetime, timezone, timedelta
from pathlib import Path

MAX_WAV_BYTES = 1_100_000
MAX_FUTURE_SKEW = timedelta(milliseconds=250)
ACTIVE = ("accepted", "dispatch_intent", "uncertain", "cancel_requested")


class Rejected(ValueError):
    def __init__(self, code):
        super().__init__(code)
        self.code = code


def utc(value):
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
            raise ValueError()
        return parsed
    except (AttributeError, TypeError, ValueError):
        raise Rejected("invalid_utc") from None


def validate(manifest, audio, now):
    """Strict initial 16-kHz PCM16 WAV subset; no decode of unbounded input."""
    if not isinstance(manifest, dict) or not isinstance(audio, bytes):
        raise Rejected("invalid_input")
    try:
        encoded = json.dumps(manifest, allow_nan=False).encode()
    except (TypeError, ValueError):
        raise Rejected("invalid_manifest") from None
    if len(encoded) > 16 * 1024:
        raise Rejected("manifest_too_large")
    try:
        if str(uuid.UUID(manifest["request_id"])) != manifest["request_id"]:
            raise ValueError()
    except (KeyError, TypeError, ValueError, AttributeError):
        raise Rejected("invalid_request_id") from None
    expected = {"protocol_version": 1, "content_type": "audio/wav",
                "codec": "pcm_s16le", "sample_rate_hz": 16000, "channels": 1}
    if any(type(manifest.get(k)) is not type(v) or manifest[k] != v for k, v in expected.items()):
        raise Rejected("unsupported_format")
    for field in ("byte_length", "duration_ms"):
        if type(manifest.get(field)) is not int:
            raise Rejected("invalid_length")
    if not 44 <= len(audio) <= MAX_WAV_BYTES or manifest["byte_length"] != len(audio):
        raise Rejected("invalid_length")
    if hashlib.sha256(audio).hexdigest() != manifest.get("sha256"):
        raise Rejected("hash_mismatch")
    if audio[:4] != b"RIFF" or audio[8:12] != b"WAVE" or struct.unpack_from("<I", audio, 4)[0] + 8 != len(audio):
        raise Rejected("invalid_wav")
    # Check chunk boundaries before wave's header parser. Reject truncation,
    # duplicate audio/format chunks and noncanonical format chunks.
    offset, chunks = 12, {}
    while offset < len(audio):
        if offset + 8 > len(audio):
            raise Rejected("invalid_wav")
        tag, length = struct.unpack_from("<4sI", audio, offset)
        offset += 8
        end = offset + length
        if end + (length % 2) > len(audio) or tag in chunks:
            raise Rejected("invalid_wav")
        chunks[tag] = audio[offset:end]
        offset = end + (length % 2)
    if set(chunks) != {b"fmt ", b"data"} or len(chunks[b"fmt "]) != 16:
        raise Rejected("unsupported_wav_chunks")
    if struct.unpack("<HHIIHH", chunks[b"fmt "]) != (1, 1, 16000, 32000, 2, 16):
        raise Rejected("unsupported_format")
    try:
        with wave.open(io.BytesIO(audio), "rb") as wav:
            frames = wav.getnframes()
            if len(wav.readframes(frames)) != frames * 2 or len(chunks[b"data"]) % 2:
                raise Rejected("invalid_wav")
    except (wave.Error, EOFError):
        raise Rejected("invalid_wav") from None
    if not 4000 <= frames <= 480000 or manifest["duration_ms"] * 16 != frames:
        raise Rejected("invalid_duration")
    created, expires = utc(manifest.get("created_at_utc")), utc(manifest.get("expires_at_utc"))
    if created > now + MAX_FUTURE_SKEW or not created < expires or (expires - created).total_seconds() > 120:
        raise Rejected("invalid_freshness")
    return min(expires, now + timedelta(seconds=120))


class Ledger:
    """Explicit local-file SQLite fixture ledger. Tombstones are never purged.

    Store metadata only; raw audio/transcripts/replies are absent. Recover only
    in an offline exclusive-open context; concurrent live recovery is not built.
    """
    def __init__(self, path):
        self.path = Path(path).resolve()
        if not self.path.is_relative_to(Path(__file__).resolve().parents[1]):
            raise Rejected("fixture_database_must_stay_in_project")
        self.db = sqlite3.connect(self.path, timeout=2, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA synchronous=FULL")
        self.db.execute("""CREATE TABLE IF NOT EXISTS requests(
          owner TEXT, rid TEXT, device TEXT, conversation TEXT, fingerprint TEXT,
          state TEXT, sequence INTEGER, PRIMARY KEY(owner,rid))""")

    def close(self):
        self.db.close()

    def status(self, owner, rid):
        row = self.db.execute("SELECT * FROM requests WHERE owner=? AND rid=?", (owner, rid)).fetchone()
        return dict(row) if row else None

    def admit(self, owner, device, conversation, manifest, audio, now):
        if any(not isinstance(v, str) or not v or len(v) > 128 for v in (owner, device, conversation)):
            raise Rejected("invalid_authorized_binding")
        expires = validate(manifest, audio, now)
        rid = manifest["request_id"]
        fingerprint = hashlib.sha256(json.dumps({"device": device, "conversation": conversation,
            "manifest": manifest}, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row = self.status(owner, rid)
            if row:
                if row["state"] == "cancelled" and row["fingerprint"] == "cancel-before-admission":
                    self.db.execute("COMMIT")
                    return row
                if row["fingerprint"] != fingerprint:
                    raise Rejected("idempotency_conflict")
                # Known original identity is reconciled even after freshness expiry.
                self.db.execute("COMMIT")
                return row
            if now >= expires:
                raise Rejected("expired")
            if self.db.execute("SELECT 1 FROM requests WHERE owner=? AND state IN (?,?,?,?)", (owner, *ACTIVE)).fetchone():
                raise Rejected("busy")
            self.db.execute("INSERT INTO requests VALUES(?,?,?,?,?,'accepted',1)",
                            (owner, rid, device, conversation, fingerprint))
            self.db.execute("COMMIT")
            return self.status(owner, rid)
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def mark_dispatch_intent(self, owner, rid):
        """Fixture boundary only: does NOT invoke ASR/Biggy/TTS."""
        changed = self.db.execute("UPDATE requests SET state='dispatch_intent', sequence=sequence+1 WHERE owner=? AND rid=? AND state='accepted'", (owner, rid)).rowcount
        if not changed:
            raise Rejected("dispatch_not_admissible")

    def cancel(self, owner, rid):
        if not isinstance(owner,str) or not owner or len(owner)>128:
            raise Rejected("invalid_authorized_binding")
        try:
            if str(uuid.UUID(rid)) != rid:
                raise ValueError()
        except (ValueError,TypeError,AttributeError):
            raise Rejected("invalid_request_id") from None
        self.db.execute("BEGIN IMMEDIATE")
        try:
            row=self.status(owner,rid)
            if row is None:
                # A delayed finalized upload cannot resurrect a cancelled UUID.
                self.db.execute("INSERT INTO requests VALUES(?,?,?, ?,?,'cancelled',1)",
                    (owner,rid,"","","cancel-before-admission"))
            else:
                self.db.execute("""UPDATE requests SET state=CASE WHEN state='accepted'
                  THEN 'cancelled' ELSE 'cancel_requested' END, sequence=sequence+1
                  WHERE owner=? AND rid=? AND state IN ('accepted','dispatch_intent','uncertain')""", (owner, rid))
            self.db.execute("COMMIT")
            return self.status(owner,rid)
        except Exception:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def recover_exclusive(self):
        """An interrupted intent remains uncertain; no redispatch method exists."""
        self.db.execute("UPDATE requests SET state='uncertain', sequence=sequence+1 WHERE state='dispatch_intent'")
