"""Owner-authenticated Coordinator Armory, using existing Workspace bridge.

No task transitions, outbound messages, dispatch, grant creation or ingestion.
"""
from __future__ import annotations
import base64
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import threading
import uuid
import sqlite3
from urllib.parse import quote
from urllib.parse import parse_qs
from urllib.request import Request

from api.coordinator_armory_pkg.core import Armory, ReviewStore, MockAdapter, Denied, Conflict, digest, fresh, span
from api.coordinator_armory_pkg.tools import TOOLS, call

LOCK = threading.RLock()
RELEASE = "coordinator-armory-20261025-v1"
BUILD_SHA256 = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
MEMORY = Path("/Users/rick/Mounts/Z/DATA/Memory Stores")
REGISTRY = Path("/Users/rick/Mounts/Z/DATA/n8n_share/fleet-coordination/registry")
DOCUMENTS = {"readme": "README.md", "protocol": "WORKER_PROTOCOL.md", "handoff": "CURRENT_HANDOFF.md",
             "decisions": "DECISIONS.md", "index": "INDEX.md", "workspace": "projects/workspace-rag/STATUS.md"}
GRANTS = Armory.READS | {"propose", "incident", "checkpoint"}


def memory_projection(home):
    """Bounded read-only integration: no schema creation, traces or promotion."""
    root = Path(__file__).resolve().parent / "coordinator_armory_skills"
    skills = [{"name": p.parent.name, "source": str(p), "sha256": hashlib.sha256(p.read_bytes()).hexdigest(),
               "version": RELEASE, "installed": True, "status": "PROPOSED", "owner_accepted": False}
              for p in sorted(root.glob("*/SKILL.md"))]
    path = home / "webui" / "coordinator-armory" / "review.sqlite"
    result = {"schema": "armory.memory-projection.v1", "skills": skills, "records": [],
              "available": path.is_file(), "source": str(path), "read_only": True, "promotion_available": False}
    if not path.is_file():
        return result
    conn = sqlite3.connect("file:" + quote(str(path)) + "?mode=ro", uri=True, timeout=3)
    try:
        for kind, ident, hashed, encoded in conn.execute(
                "SELECT kind,id,hash,body FROM records WHERE kind IN ('incident','checkpoint') ORDER BY rowid DESC LIMIT 50"):
            record = json.loads(encoded)
            if digest(record) != hashed:
                raise Conflict("Review projection integrity failure")
            result["records"].append({"kind": kind, "id": ident, "sha256": hashed, "record": record,
                                      "status": "PROPOSED", "authority": "owner review record; not promoted memory"})
        result["truncated"] = len(result["records"]) == 50
    finally:
        conn.close()
    return result


def upstream(path):
    # Reuse the installed owner-session bridge; never accept a caller's target/token.
    from api.biggy_workspace_embed import load_upstream_origin, _owner_session_token, _upstream_opener
    if path not in {"/api/v1/chief-coordination/snapshot", "/api/v1/tasks"}:
        raise Denied("Workspace read route not allowed")
    origin = load_upstream_origin()
    if not origin:
        raise Denied("Existing Workspace bridge is unavailable")
    request = Request(origin + path, headers={"Cookie": "biggy_owner_session=" + _owner_session_token(), "Accept": "application/json"})
    with _upstream_opener().open(request, timeout=10) as response:
        raw = response.read(2_000_001)
        if response.status != 200 or len(raw) > 2_000_000:
            raise Denied("Workspace read failed or exceeded limit")
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError("Invalid Workspace response")
    return result


def fleet():
    raw = json.loads((REGISTRY / "machines.json").read_text(encoding="utf-8"))
    nodes = {}
    for machine in raw["machines"]:
        key = machine["id"]
        if key not in {"SMEDLEY", "HAL9000", "THUNDERDOME", "PROMETHEUS", "PLATO"}:
            continue
        nodes[key] = {"roles": machine.get("role", []), "purposes": ["status"],
                      "route_ref": "existing FleetComms NATS status route" if key != "PLATO" else "storage/service observation",
                      "qualification": "configured; read reports do not qualify live dispatch"}
    return nodes


def observations(now):
    result = []
    for node in fleet():
        item = {"node": node, "observation": "unknown", "source": str(REGISTRY / (node + "-worker-status.json"))}
        try:
            raw = json.loads((REGISTRY / (node + "-worker-status.json")).read_text(encoding="utf-8"))
            recent = fresh(raw["updated_at"], now, 180)
            item.update(observation="worker-reported" if recent else "stale", reported_state=raw.get("state"),
                        observed_at=raw["updated_at"], worker=raw.get("worker"), job_id=raw.get("job_id"),
                        source_sha256=digest(raw), live_dispatch_qualified=False)
        except (OSError, ValueError, KeyError, TypeError):
            pass
        result.append(item)
    return result


def selected_task(a, body):
    tid = body.get("task_id")
    rev = body.get("revision")
    if not isinstance(tid, str) or type(rev) is not int:
        raise ValueError("Select a current coordination task")
    if not any(t["task_id"] == tid and t["revision"] == rev for t in a.snapshot()["tasks"]):
        raise Conflict("Task changed; refresh before saving")
    return tid, rev


def execute(operation, method, body, values, home):
    now = datetime.now(timezone.utc).isoformat()
    if values and (operation != "continuity" or set(values) != {"document"}):
        raise ValueError("Unknown query")
    if method == "GET" and operation == "skills":
        root = Path(__file__).resolve().parent / "coordinator_armory_skills"
        return {"skills": [{"name": p.parent.name, "text": p.read_text(encoding="utf-8"),
                            "sha256": hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(root.glob("*/SKILL.md"))]}
    state = home / "webui" / "coordinator-armory"
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    store = ReviewStore(state / "review.sqlite")
    try:
        a = Armory(store, grants=GRANTS, registry=fleet(), roots={"memory": MEMORY})
        if operation in {"overview", "proposal", "incident", "verify", "tools-call"}:
            try:
                snap = upstream("/api/v1/chief-coordination/snapshot")
                a.adapter = MockAdapter(snap)
            except Exception:
                if operation != "overview":
                    raise Denied("Coordination source unavailable; no action recorded")
                snap = None
        if method == "GET" and operation == "overview":
            source_error = None
            try:
                workspace = upstream("/api/v1/tasks")["tasks"]
            except Exception:
                workspace = None
                source_error = "Workspace tasks unavailable"
            view = None if snap is None else a.brief(now)
            tasks = [] if snap is None else [{"task_id": t["task_id"], "revision": t["revision"],
                "state": t["state"], "uncertain_request_ids": t["uncertain_request_ids"],
                "transport_dispositions": t.get("transport_dispositions",{})} for t in snap["tasks"]]
            records = [{"kind": k, "id": ident, "record": store.get(k, ident)} for k, ident in store.db.execute(
                "SELECT kind,id FROM records WHERE kind IN ('proposal','incident','checkpoint') ORDER BY rowid DESC LIMIT 50")]
            result = {"release": RELEASE, "build_sha256": BUILD_SHA256, "observed_at": now, "registry": a.fleet(), "workers": observations(now),
                "brief": view, "coordination_available": snap is not None, "coordination_tasks": tasks,
                "dependencies": None if snap is None else a.dependencies(now),
                "workspace_tasks": None if workspace is None else [{k: t.get(k) for k in ("id", "title", "status", "revision")} for t in workspace],
                "source_error": source_error, "review_records": records, "receipt_head": store.verify_receipts(),
                "send_available": False, "dispatch_available": False, "continuity_documents": DOCUMENTS,
                "limitations": ["Source reports are not physical glass or worker identity proof.",
                    "Proposals do not approve or dispatch work.", "Evidence integrity does not establish owner acceptance."]}
        elif method == "GET" and operation == "continuity":
            key = values["document"][0]
            if key not in DOCUMENTS:
                raise Denied("Document not allowed")
            result = a.read_continuity("memory", DOCUMENTS[key], 16000)
        elif method == "GET" and operation == "tools":
            result = {"tools": TOOLS, "transport": "existing authenticated owner HTTP; no new MCP server"}
        elif method == "POST" and operation == "tools-call":
            result = call(a, body.get("name"), body.get("arguments", {}))
        elif method == "POST" and operation == "route":
            result = a.route(body.get("recipient"), body.get("purpose"))
        elif method == "POST" and operation == "proposal":
            tid, rev = selected_task(a, body)
            result = a.propose(body["proposal_id"], tid, rev, body["kind"], body["evidence_refs"], body["payload"])
        elif method == "POST" and operation == "incident":
            tid, _ = selected_task(a, body)
            result = a.incident(body["id"], task_id=tid, evidence_refs=body["evidence_refs"], next_action=body["next_action"])
        elif method == "POST" and operation == "checkpoint":
            result = a.checkpoint(body["id"], source_refs=body["source_refs"], unresolved=body["unresolved"], next_action=body["next_action"])
        elif method == "POST" and operation == "verify":
            tid, rev = selected_task(a, body)
            artifact = base64.b64decode(body["artifact_base64"], validate=True)
            if len(artifact) > 32000:
                raise ValueError("Evidence text exceeds limit")
            result = a.verify_evidence(body["receipt"], artifact, task_id=tid, revision=rev, now=now)
        elif method == "POST" and operation == "release":
            result = a.release(body["expected"], body["actual"], test_passed=body["test_passed"], blockers=body["blockers"])
        else:
            raise Denied("Operation unavailable")
        # Hash-only trace persisted locally. No private payload or raw source text.
        trace = span(operation, task_id="owner-armory", input_hash=digest({"body": body, "query": values}), now=now)
        store.record("trace", trace["span_id"], trace)
        return result
    finally:
        store.close()


def handle(handler, parsed, method, body, respond):
    from api.auth import is_auth_enabled, check_auth
    from api.profiles import get_active_profile_name, get_active_hermes_home
    if not is_auth_enabled() or get_active_profile_name() != "biggy":
        return respond(handler, {"error": "Authenticated Biggy owner profile required"}, status=403)
    if not check_auth(handler, parsed):
        return True
    try:
        if body is not None and (not isinstance(body, dict) or len(json.dumps(body)) > 65536):
            raise ValueError("Invalid or oversized input")
        values = parse_qs(parsed.query, keep_blank_values=True)
        if any(len(v) != 1 for v in values.values()):
            raise ValueError("Duplicate query")
        with LOCK:
            result = execute(parsed.path.removeprefix("/api/biggy/coordinator-armory/"), method, body or {}, values,
                             get_active_hermes_home())
        return respond(handler, result)
    except Conflict:
        return respond(handler, {"error": "Record/revision conflict; refresh and preserve the existing request ID"}, status=409)
    except Denied:
        return respond(handler, {"error": "Operation unavailable under the current source or scope"}, status=403)
    except (ValueError, TypeError, KeyError):
        return respond(handler, {"error": "Invalid request; no success recorded"}, status=400)
    except Exception:
        return respond(handler, {"error": "Armory source/storage unavailable; preserve IDs before retrying"}, status=503)
