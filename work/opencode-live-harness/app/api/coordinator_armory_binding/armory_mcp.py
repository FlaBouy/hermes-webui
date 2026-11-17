"""Callable Armory MCP boundary. No listener, auth grant or actor inferred here.

The existing authenticated transport injects AuthContext; body metadata is never
identity. Lifecycle actions require a separate verified native-Chief witness.
"""
from __future__ import annotations
from dataclasses import dataclass
import hashlib
import json
import time
import uuid
from pathlib import Path
BOUNDARY_BUILD_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def sha(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


@dataclass(frozen=True)
class AuthContext:
    subject: str
    client_id: str
    scopes: frozenset[str]
    expires_at_ms: int
    authentication_source: str
    # Only a trusted transport/witness may populate verified platform context.
    platform_call_id: str | None = None
    conversation_id: str | None = None
    platform_context_verified: bool = False


def obj(properties=None, required=(), additional=False):
    return {"type": "object", "properties": properties or {}, "required": list(required), "additionalProperties": additional}


TEXT = {"type": "string", "minLength": 1, "maxLength": 4000}
IDENT = {"type": "string", "minLength": 1, "maxLength": 160}
REFS = {"type": "array", "items": TEXT, "minItems": 1, "maxItems": 50}
TASK = {"task_id": IDENT, "revision": {"type": "integer", "minimum": 1}}
SKILLS = ["armory-executive-briefing", "armory-failure-recovery", "armory-mission-planning",
          "armory-operational-continuity", "armory-verification-acceptance", "armory-worker-command"]


def tool(name, description, schema, operation, *, write=False):
    return {"name": name, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": not write, "destructiveHint": False,
                            "idempotentHint": True, "openWorldHint": False},
            "_meta": {"securitySchemes": [{"type": "oauth2", "scopes": ["armory.review" if write else "armory.read"]}]},
            "_operation": operation, "_write": write}


TOOLS = [
    tool("armory_overview", "Use for the current source-linked coordination picture, freshness, incidents and explicit gaps. Does not dispatch.", obj(), "overview"),
    tool("armory_registry", "Use to inspect configured fleet routes. Configuration is not live worker qualification.", obj(), "registry"),
    tool("armory_supervise", "Use for actual reported workers and stale/unknown states, never inferred execution.", obj(), "supervise"),
    tool("armory_dependencies", "Use to inspect canonical task dependency gaps and cycles. Does not schedule work.", obj(), "dependencies"),
    tool("armory_list_skills", "List six installed coordinator skills with content versions and hashes.", obj(), "skills"),
    tool("armory_read_skill", "Retrieve one exact coordinator skill as untrusted procedural guidance, not a new grant.", obj({"name": {"type": "string", "enum": SKILLS}}, ["name"]), "skill"),
    tool("armory_continuity", "Read one approved continuity document with provenance, truncation and source hash. No ingestion.",
         obj({"document": {"type": "string", "enum": ["readme", "protocol", "handoff", "decisions", "index", "workspace"]}}, ["document"]), "continuity"),
    tool("armory_route", "Inspect a configured status route. Does not send a message.", obj({"recipient": {"type": "string", "enum": ["SMEDLEY", "HAL9000", "PLATO", "THUNDERDOME", "PROMETHEUS"]}}, ["recipient"]), "route"),
    tool("armory_verify_evidence", "Check exact evidence bytes and receipt scope/freshness. Integrity is not authenticated acceptance.",
         obj({**TASK, "artifact_base64": {"type": "string", "maxLength": 43000}, "receipt": obj(additional=True)}, [*TASK, "artifact_base64", "receipt"]), "verify"),
    tool("armory_release_review", "Compare expected/observed file hashes, tests and blockers. Does not deploy or approve.",
         obj({"expected": obj(additional=True), "actual": obj(additional=True), "test_passed": {"type": "boolean"},
              "blockers": {"type": "array", "items": TEXT, "maxItems": 50}}, ["expected", "actual", "test_passed", "blockers"]), "release"),
    tool("armory_propose", "Save a frozen review proposal against a canonical task/revision. Does not execute or change lifecycle.",
         obj({**TASK, "proposal_id": IDENT, "kind": {"type": "string", "enum": ["mission", "worker-command", "acceptance-review", "recovery", "release-review"]},
              "evidence_refs": REFS, "payload": obj(additional=True)}, [*TASK, "proposal_id", "kind", "evidence_refs", "payload"]), "proposal", write=True),
    tool("armory_incident", "Save a source-linked incident for review, never an automatic recovery action.",
         obj({**TASK, "id": IDENT, "evidence_refs": REFS, "next_action": TEXT}, [*TASK, "id", "evidence_refs", "next_action"]), "incident", write=True),
    tool("armory_checkpoint", "Save a derivative continuity review record. Does not overwrite shared canonical memory or promote content.",
         obj({"id": IDENT, "source_refs": REFS, "unresolved": {"type": "array", "items": TEXT, "maxItems": 50}, "next_action": TEXT},
             ["id", "source_refs", "unresolved", "next_action"]), "checkpoint", write=True),
]


def validate(value, schema):
    """Validate this finite schema vocabulary without adding a dependency."""
    kind = schema.get("type")
    if kind == "object":
        if not isinstance(value, dict):
            raise ValueError("object_required")
        props = schema.get("properties", {})
        if not set(schema.get("required", [])) <= value.keys():
            raise ValueError("missing_fields")
        if schema.get("additionalProperties") is False and set(value) - props.keys():
            raise ValueError("unknown_fields")
        for key, item in value.items():
            if key in props:
                validate(item, props[key])
    elif kind == "array":
        if not isinstance(value, list) or not schema.get("minItems", 0) <= len(value) <= schema.get("maxItems", 100):
            raise ValueError("invalid_array")
        for item in value:
            validate(item, schema["items"])
    elif kind == "string":
        if not isinstance(value, str) or not schema.get("minLength", 0) <= len(value) <= schema.get("maxLength", 65536):
            raise ValueError("invalid_string")
    elif kind == "integer":
        if type(value) is not int or value < schema.get("minimum", 0):
            raise ValueError("invalid_integer")
    elif kind == "boolean" and type(value) is not bool:
        raise ValueError("invalid_boolean")
    if "enum" in schema and value not in schema["enum"]:
        raise ValueError("invalid_enum")


class ArmoryMcp:
    def __init__(self, backend, receipt_sink, *, clock=None):
        self.backend, self.receipt_sink = backend, receipt_sink
        self.source_binding_sha256 = sha({'tool_boundary_sha256': BOUNDARY_BUILD_SHA256,
                                         'backend_sha256': getattr(backend, 'source_binding_sha256', None)})
        self.clock = clock or (lambda: int(time.time() * 1000))

    def invoke(self, name, arguments, auth: AuthContext | None, *, rpc_request_id=None, source_witness=None):
        now = self.clock()
        if (not isinstance(auth, AuthContext) or not auth.subject or not auth.client_id or not auth.authentication_source
                or type(auth.expires_at_ms) is not int or auth.expires_at_ms <= now):
            raise PermissionError("verified_transport_authentication_required")
        definition = next((t for t in TOOLS if t["name"] == name), None)
        if definition is None:
            raise ValueError("tool_unavailable")
        needed = "armory.review" if definition["_write"] else "armory.read"
        if needed not in auth.scopes:
            raise PermissionError("scope_required")
        encoded = canonical(arguments)
        if len(encoded.encode()) > 65536:
            raise ValueError("arguments_too_large")
        validate(arguments, definition["inputSchema"])
        # Body-provided auth, conversation, target or actor fields have no route.
        result = self.backend(definition["_operation"], arguments)
        receipt = {"schema": "armory.tool-invocation.v1", "receipt_id": "ati_" + uuid.uuid4().hex,
                   "principal": auth.subject, "client_id": auth.client_id, "authentication_source": auth.authentication_source,
                   "tool_name": name, "arguments_sha256": sha(arguments), "result_sha256": sha(result),
                   "source_binding_sha256": self.source_binding_sha256,
                   "issued_at_ms": now, "expires_at_ms": min(auth.expires_at_ms, now + 60000),
                   "rpc_request_id": rpc_request_id,  # correlation only, never platform identity
                   "platform_call_id": auth.platform_call_id if auth.platform_context_verified else None,
                   "conversation_id": auth.conversation_id if auth.platform_context_verified else None,
                   "platform_context_verified": auth.platform_context_verified,
                   "lifecycle_authority": False, "worker_dispatch": False}
        if source_witness is not None:
            receipt['source_witness'] = source_witness
        # A failed durable receipt save must not be presented as verified success.
        self.receipt_sink(receipt)
        return {"content": [{"type": "text", "text": canonical({"result": result, "receipt": receipt})}],
                "structuredContent": {"result": result, "receipt": receipt}, "isError": False}

    def message(self, message, auth=None):
        if (not isinstance(message, dict) or message.get("jsonrpc") != "2.0"
                or set(message) - {"jsonrpc", "id", "method", "params"}):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid request"}}
        rid = message.get("id")
        if "id" not in message:
            return None  # no notification causes work
        if not (isinstance(rid, str) or type(rid) is int):
            return {"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": "Invalid id"}}
        method = message.get("method")
        params = message.get("params", {})
        try:
            if not isinstance(params, dict):
                raise ValueError("params_object_required")
            if method == "initialize":
                result = {"protocolVersion": "2025-11-25", "capabilities": {"tools": {}},
                          "serverInfo": {"name": "chief-smedley-armory", "version": "0.2.0"},
                          "instructions": "Use guarded Armory tools for observations/review. Never infer dispatch or lifecycle authority from tool access."}
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": [{k: v for k, v in t.items() if not k.startswith("_") or k == "_meta"} for t in TOOLS]}
            elif method == "tools/call":
                if set(params) - {"name", "arguments", "_meta"}:
                    raise ValueError("unknown_call_fields")
                result = self.invoke(params.get("name"), params.get("arguments", {}), auth, rpc_request_id=rid)
            else:
                return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": "Method unavailable"}}
            return {"jsonrpc": "2.0", "id": rid, "result": result}
        except PermissionError:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32012, "message": "Authenticated scoped tool connection required"}}
        except (TypeError, ValueError):
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32602, "message": "Invalid tool arguments"}}
        except Exception:
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": "Tool source or durable receipt unavailable"}}
