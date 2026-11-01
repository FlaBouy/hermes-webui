"""Offline control/channel fixtures. Peer enrollment is supplied, never inferred."""
import hashlib
import json
import tempfile
import uuid
from pathlib import Path

from .admission import MAX_WAV_BYTES, Rejected, utc, validate

ROOT = Path(__file__).resolve().parents[1]
CONTROL_FIELDS = {"protocol_version", "request_id", "event_id", "peer_session_id",
                  "sequence", "type", "created_at_utc", "expires_at_utc", "payload"}
CONTROL_TYPES = {"hello", "offer", "received", "state", "cancel"}


def canonical_uuid(value):
    try:
        if not isinstance(value, str) or str(uuid.UUID(value)) != value:
            raise ValueError()
    except (ValueError, AttributeError, TypeError):
        raise Rejected("invalid_identity") from None


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise Rejected("duplicate_json_key")
        result[key] = value
    return result


class PeerSession:
    """Fixture receiver with bounded in-memory replay state; restart needs a new nonce.

    node and nonce are an already-enrolled test binding, not a discovery or auth
    protocol. Caller must not derive them from an untrusted incoming envelope.
    """
    def __init__(self, enrolled_node, nonce, max_events=256):
        canonical_uuid(nonce)
        if not enrolled_node or not 1 <= max_events <= 256:
            raise Rejected("invalid_binding")
        self.node, self.nonce = enrolled_node, nonce
        self.events, self.last = {}, {}
        self.max_events = max_events

    def receive(self, node, path, raw, now):
        if node != self.node:
            raise Rejected("wrong_peer")
        if not isinstance(raw, bytes) or not 1 <= len(raw) <= 16 * 1024:
            raise Rejected("invalid_control_size")
        try:
            env = json.loads(raw, object_pairs_hook=no_duplicate_keys,
                             parse_constant=lambda _: (_ for _ in ()).throw(Rejected("invalid_json")))
        except Rejected:
            raise
        except (ValueError, UnicodeError, RecursionError):
            raise Rejected("invalid_json") from None
        if not isinstance(env, dict) or set(env) != CONTROL_FIELDS:
            raise Rejected("invalid_envelope")
        for field in ("request_id", "event_id", "peer_session_id"):
            canonical_uuid(env[field])
        if env["peer_session_id"] != self.nonce:
            raise Rejected("wrong_session")
        if type(env["protocol_version"]) is not int or env["protocol_version"] != 1:
            raise Rejected("unsupported_version")
        if not isinstance(env["type"], str) or env["type"] not in CONTROL_TYPES:
            raise Rejected("unsupported_control_type")
        if path != "/biggy/ptt/v1/" + env["type"]:
            raise Rejected("path_mismatch")
        if type(env["sequence"]) is not int or not 1 <= env["sequence"] < 2**31:
            raise Rejected("invalid_sequence")
        if not isinstance(env["payload"], dict):
            raise Rejected("invalid_payload")
        if env["type"] == "offer":
            manifest = env["payload"].get("manifest")
            if (set(env["payload"]) != {"manifest"} or not isinstance(manifest, dict)
                    or manifest.get("request_id") != env["request_id"]):
                raise Rejected("offer_identity_mismatch")
        created, expiry = utc(env["created_at_utc"]), utc(env["expires_at_utc"])
        if not created <= now < expiry or not 0 < (expiry-created).total_seconds() <= 120:
            raise Rejected("expired_control")
        digest = hashlib.sha256(json.dumps(env,sort_keys=True,separators=(",", ":")).encode()).hexdigest()
        old = self.events.get(env["event_id"])
        if old:
            if old != digest:
                raise Rejected("event_identity_conflict")
            return {"duplicate": True, "envelope": env}
        if len(self.events) >= self.max_events:
            raise Rejected("session_capacity")
        if env["sequence"] != self.last.get(env["request_id"], 0) + 1:
            raise Rejected("out_of_order")
        self.events[env["event_id"]] = digest
        self.last[env["request_id"]] = env["sequence"]
        return {"duplicate": False, "envelope": env}


def receive_audio(path, manifest, chunks, *, now, monotonic, offer_accepted_at):
    """Bounded fixture iterable. Real transport must time out blocking reads.

    Checks supplied monotonic clock at every boundary; this pure fixture cannot
    interrupt an iterable which itself blocks indefinitely. No production IO.
    """
    canonical_uuid(manifest.get("request_id"))
    if path != "/biggy/ptt/v1/audio/" + manifest["request_id"]:
        raise Rejected("path_mismatch")
    length = manifest.get("byte_length")
    if type(length) is not int or not 44 <= length <= MAX_WAV_BYTES:
        raise Rejected("invalid_length")
    deadline = offer_accepted_at + 10
    def check_time():
        elapsed = monotonic()
        if elapsed < offer_accepted_at or elapsed >= deadline:
            raise Rejected("transfer_deadline")
    check_time()
    count, digest = 0, hashlib.sha256()
    with tempfile.TemporaryFile(dir=ROOT) as temporary:
        for chunk in chunks:
            check_time()
            if not isinstance(chunk, bytes) or not 1 <= len(chunk) <= 64 * 1024:
                raise Rejected("invalid_chunk")
            count += len(chunk)
            if count > length:
                raise Rejected("length_overrun")
            digest.update(chunk)
            temporary.write(chunk)
        check_time()
        if count != length:
            raise Rejected("partial_transfer")
        if digest.hexdigest() != manifest.get("sha256"):
            raise Rejected("hash_mismatch")
        temporary.seek(0)
        audio = temporary.read(MAX_WAV_BYTES + 1)
        expiry = validate(manifest, audio, now)
        if now >= expiry:
            raise Rejected("expired")
    return {"request_id": manifest["request_id"], "state": "phone_received",
            "byte_length": count, "sha256": digest.hexdigest(),
            "backend_accepted": False}
