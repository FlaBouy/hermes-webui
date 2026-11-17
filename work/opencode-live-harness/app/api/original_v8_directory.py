"""Original V8 provider directory. Module loading/read only after retained grant.
No init, private config/token reads, probes, OAuth, install or model use.
"""

from __future__ import annotations
import copy, hashlib, importlib.util, json, threading
from datetime import datetime, timezone
from pathlib import Path

VENDOR_SHA = "d1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6"
DERIVED_SHA = "4bd459481dbc6cd8f43fcd21fb88ca52636faa01bf152793fae7b23c7ee4521d"
LOCK = threading.RLock()


def canonical(v):
    return json.dumps(v, sort_keys=True, ensure_ascii=False, allow_nan=False)


def digest(v):
    return hashlib.sha256(canonical(v).encode()).hexdigest()


def capability(profile, sid):
    return {
        "namespace": "original_armory",
        "profile": profile,
        "session_id": sid,
        "qualified": True,
        "description": "Read the original V8 provider directory; never connect, probe, install or invoke tools",
        "operations": ["directory"],
        "revision_field": "record_revision",
        "provenance_fields": ["vendor_sha256", "source_observed_at"],
        "max_result_bytes": 2097152,
        "execution_supported": False,
        "inventory_scope": "original_v8_provider_directory",
        "owner_approval_coverage": "not_an_approval_queue",
    }


def read_original_tiles(module, *, google_presence, attached_metadata):
    """Actual original _tiles projection with inert scoped presence-only seams."""

    def refuse(*a, **kw):
        raise ValueError("original_directory_forbidden_side_effect")

    with LOCK:
        names = [
            "CTX",
            "STATE",
            "google_creds",
            "cc_mcps",
            "save_state",
            "load_state",
            "http_json",
            "init",
            "_health_check",
        ]
        previous = {k: getattr(module, k) for k in names}
        try:
            module.CTX = {}
            module.STATE = {"custom": [], "conn": {}, "disabled": [], "hidden": []}
            module.google_creds = lambda: (
                ("presence-only", "presence-only")
                if google_presence is True
                else (None, None)
            )
            module.cc_mcps = (
                lambda: []
            )  # No unqualified Claude/Hermes agent payload projection.
            for key in [
                "save_state",
                "load_state",
                "http_json",
                "init",
                "_health_check",
            ]:
                setattr(module, key, refuse)
            result = copy.deepcopy(module._tiles())
            # Empty substituted connection state is NOT evidence of zero real connections.
            result["connection_state_qualified"] = False
            result["google_presence_qualified"] = type(google_presence) is bool
            for row in result["direct"]:
                row["status"] = "unknown"
                row["enabled"] = False
            return result
        finally:
            for k, v in previous.items():
                setattr(module, k, v)


class OriginalRuntimePrerequisiteRefused(ValueError):
    """A loader gate refused before vendor import; not a generic source error."""


def load_original_module(*, profile_home=None):
    # The only import site; caller checks retained reservation BEFORE reaching here.
    if profile_home is None:
        raise OriginalRuntimePrerequisiteRefused("original_module_runtime_unqualified")
    from api.rea_targets import read_bound_file

    review_path = (
        Path(profile_home) / "webui-state" / "original-armory-runtime-review.json"
    )
    if not review_path.is_file() or review_path.is_symlink():
        raise OriginalRuntimePrerequisiteRefused("original_module_runtime_unqualified")
    review = json.loads(
        read_bound_file(review_path, Path(profile_home) / "webui-state", 16384)
    )
    if (
        set(review)
        != {"qualified", "vendor_sha256", "derived_sha256", "review_receipt_sha256"}
        or review["qualified"] is not True
        or review["vendor_sha256"] != VENDOR_SHA
        or review["derived_sha256"] != DERIVED_SHA
        or not isinstance(review["review_receipt_sha256"], str)
        or not __import__("re").fullmatch(
            "[a-f0-9]{64}", review["review_receipt_sha256"]
        )
    ):
        raise OriginalRuntimePrerequisiteRefused("original_module_runtime_unqualified")
    p = Path(__file__).with_name("original_v8_vendor_tools.py")
    if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest() != DERIVED_SHA:
        raise ValueError("original_vendor_pin")
    spec = importlib.util.spec_from_file_location("_biggy_original_v8_armory", p)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class OriginalDirectorySource:
    def __init__(
        self, profile, sid, *, loader=load_original_module, metadata=None, clock=None
    ):
        self.capability = capability(profile, sid)
        self.loader = loader
        self.metadata = metadata
        self.clock = clock or (lambda: datetime.now(timezone.utc).isoformat())

    def read(
        self, request, *, admitted_capabilities, read_reservation, verify_retained
    ):
        if (
            request.get("namespace") != "original_armory"
            or request.get("operation") != "directory"
            or set(request)
            != {
                "namespace",
                "operation",
                "profile",
                "session_id",
                "request_id",
                "operation_id",
            }
        ):
            raise ValueError("original_directory_request")
        if (
            admitted_capabilities != [self.capability]
            or request["profile"] != self.capability["profile"]
            or request["session_id"] != self.capability["session_id"]
            or read_reservation is None
        ):
            raise ValueError("original_directory_binding")
        if (
            verify_retained(request, admitted_capabilities, read_reservation)
            is not True
        ):
            raise ValueError("original_directory_grant")
        metadata = (
            self.metadata()
            if self.metadata
            else {"google_presence": None, "attached": None}
        )
        directory = read_original_tiles(
            self.loader(),
            google_presence=metadata.get("google_presence"),
            attached_metadata=metadata.get("attached"),
        )
        rows = [
            {
                "id": "original-v8-armory",
                "record_revision": digest(directory),
                "directory": directory,
                "vendor_sha256": VENDOR_SHA,
            }
        ]
        packet = {
            "schema": "core.original-armory-directory.v1",
            **{
                k: request[k]
                for k in [
                    "namespace",
                    "profile",
                    "session_id",
                    "request_id",
                    "operation_id",
                ]
            },
            "source_observed_at": self.clock(),
            "source_revision": digest(rows),
            "complete": False,
            "rows": rows,
            "gaps": ["profile_connection_state_unavailable"],
            "vendor_sha256": VENDOR_SHA,
            "inventory_scope": "original_v8_provider_directory",
            "execution_supported": False,
            "owner_approval_coverage": "not_an_approval_queue",
        }
        if (
            len(canonical(packet).encode()) > 2097152
            or verify_retained(request, admitted_capabilities, read_reservation)
            is not True
        ):
            raise ValueError("original_directory_return_unqualified")
        return validate_packet(packet, request, admitted_capabilities)


# Closed pure validation shared by native plan/journal/final-result arms.
from dataclasses import dataclass
import re


@dataclass(frozen=True)
class Binding:
    profile: str
    session_id: str
    qualified: bool


SELECTION = {"namespace": "original_armory", "operation": "directory"}
SELECTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["namespace", "operation"],
    "properties": {
        "namespace": {"const": "original_armory"},
        "operation": {"const": "directory"},
    },
}


def describe_capability(binding):
    return capability(binding.profile, binding.session_id)


def validate_selection(value):
    if type(value) is not dict or value != SELECTION or set(value) != set(SELECTION):
        raise ValueError("original_selection")
    return copy.deepcopy(SELECTION)


def validate_request(request, admitted):
    if type(request) is not dict or set(request) != {
        "namespace",
        "operation",
        "profile",
        "session_id",
        "request_id",
        "operation_id",
    }:
        raise ValueError("original_request_fields")
    validate_selection({k: request[k] for k in SELECTION})
    if request["profile"] != "biggy" or not re.fullmatch(
        r"[A-Za-z0-9_-]{1,128}", request["session_id"]
    ):
        raise ValueError("original_request_scope")
    if any(
        not isinstance(request[k], str)
        or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", request[k])
        for k in ["request_id", "operation_id"]
    ):
        raise ValueError("original_request_identity")
    expected = capability(request["profile"], request["session_id"])
    if canonical(admitted) != canonical([expected]):
        raise ValueError("original_admitted_capability")
    return expected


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
        "vendor_sha256",
        "inventory_scope",
        "execution_supported",
        "owner_approval_coverage",
    }
    if (
        type(packet) is not dict
        or set(packet) != keys
        or len(canonical(packet).encode()) > 2097152
    ):
        raise ValueError("original_packet_shape")
    if any(
        packet[k] != request[k]
        for k in ["namespace", "profile", "session_id", "request_id", "operation_id"]
    ):
        raise ValueError("original_packet_binding")
    if (
        packet["schema"] != "core.original-armory-directory.v1"
        or packet["vendor_sha256"] != VENDOR_SHA
        or packet["inventory_scope"] != "original_v8_provider_directory"
        or packet["complete"] is not False
        or packet["execution_supported"] is not False
        or packet["owner_approval_coverage"] != "not_an_approval_queue"
        or packet["gaps"] != ["profile_connection_state_unavailable"]
    ):
        raise ValueError("original_packet_authority")
    stamp = packet["source_observed_at"]
    if not isinstance(stamp, str) or not re.fullmatch(
        r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})", stamp
    ):
        raise ValueError("original_packet_clock")
    datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    rows = packet["rows"]
    if (
        type(rows) is not list
        or len(rows) != 1
        or type(rows[0]) is not dict
        or set(rows[0]) != {"id", "record_revision", "directory", "vendor_sha256"}
    ):
        raise ValueError("original_rows")
    row = rows[0]
    directory = row["directory"]
    if (
        row["id"] != "original-v8-armory"
        or row["vendor_sha256"] != VENDOR_SHA
        or row["record_revision"] != digest(directory)
        or packet["source_revision"] != digest(rows)
    ):
        raise ValueError("original_revision")
    if (
        type(directory) is not dict
        or set(directory)
        != {
            "direct",
            "agent",
            "hidden",
            "connected",
            "connection_state_qualified",
            "google_presence_qualified",
        }
        or type(directory["hidden"]) is not int
        or directory["hidden"] != 0
        or type(directory["connected"]) is not int
        or directory["connected"] != 0
        or type(directory["google_presence_qualified"]) is not bool
        or directory.get("agent") != []
        or directory.get("connection_state_qualified") is not False
    ):
        raise ValueError("original_directory_qualification")
    if (
        type(directory.get("direct")) is not list
        or len(directory["direct"]) != 25
        or any(
            r.get("status") != "unknown" or r.get("enabled") is not False
            for r in directory["direct"]
        )
    ):
        raise ValueError("original_directory_cards")
    stable = []
    for tile in directory["direct"]:
        if (
            type(tile) is not dict
            or set(tile)
            != {
                "id",
                "name",
                "slug",
                "auth",
                "blurb",
                "hint",
                "status",
                "host",
                "enabled",
                "custom",
            }
            or tile["custom"] is not False
            or not isinstance(tile["host"], str)
            or len(tile["host"]) > 512
            or re.search(r"[\x00-\x20\x7f/@?#]", tile["host"])
        ):
            raise ValueError("original_card_fields")
        stable.append(
            {k: v for k, v in tile.items() if k not in {"host", "status", "enabled"}}
        )
    if (
        digest(stable)
        != "3047ac1827405ab94a6f357d578b3459775a572d6efdd6af2a0929c834944695"
    ):
        raise ValueError("original_card_projection")
    return packet
