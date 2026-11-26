"""ARGUS RAG 2 overlay for the RAG pane's status (2026-11-26).

Project files are now taken in by ARGUS RAG 2 (/Users/rick/Projects/argus-rag2). The old project-review
registry still marks many of them NEEDS_REVIEW, which the pane showed as problem files. This removes from
the pane's problem rows every project file RAG 2 has accounted for (in, a print of a DWG sheet, a duplicate,
or ignored by rule) and recomputes the counts. Library rows are untouched. Any fault returns the status unchanged.
Off switch (same as the retrieval bridge): touch ~/.argus_rag2/bridge.off
"""
import json
import os
import sqlite3
import time

STATE = os.path.expanduser("~/.argus_rag2")
PREFIX = "Projects/Projects - 2026/"
ACCOUNTED = {"in", "view-copy", "duplicate", "ignored"}
_cache = {"at": 0.0, "map": None}
LIB_ROOTS = ("/Users/rick/Mounts/RAG_Pool/Library", "/Users/rick/Mounts/ArgusProjectReview/Library")
_gone = {"at": 0.0, "map": {}}
_graph = {"at": 0.0, "nodes": None}


def _file_is_gone(source):
    """True only when the Library share is reachable and the file is not there under either mount.
    A dropped share proves nothing, so then nothing is treated as gone."""
    now = time.time()
    if now - _gone["at"] > 120:
        _gone.update(at=now, map={})
    if source in _gone["map"]:
        return _gone["map"][source]
    gone = False
    try:
        roots = [r for r in LIB_ROOTS if os.path.isdir(r) and len(os.listdir(r)) > 3]
        if roots and ".." not in source.split("/"):
            gone = not any(os.path.exists(os.path.join(r, source)) for r in roots)
    except OSError:
        gone = False
    _gone["map"][source] = gone
    return gone


def _states():
    if _cache["map"] is not None and time.time() - _cache["at"] < 30:
        return _cache["map"]
    found = {}
    catalog = os.path.join(STATE, "catalog.sqlite3")
    if os.path.exists(catalog) and not os.path.exists(os.path.join(STATE, "bridge.off")):
        con = sqlite3.connect(catalog, timeout=2)
        try:
            con.execute("PRAGMA query_only=ON")
            for project, rel, state in con.execute("SELECT project, rel, state FROM files"):
                # "LIBRARY" holds Library files the old ingest gave up on; their paths are already Library-relative
                found[rel if project == "LIBRARY" else PREFIX + project + "/" + rel] = state
        finally:
            con.close()
    _cache.update(at=time.time(), map=found)
    return found


# the old system's own acceptance-test fixtures (one is an empty PDF on purpose): never a real problem file
FIXTURE_PREFIX = PREFIX + "ARGUS Production Acceptance/"


def graph_documents():
    """(Library-relative path, row) for every document RAG 2 holds, for the galaxy and the Filter tree.
    A print of a DWG sheet and a duplicate are answerable through their original, so they are listed too."""
    out = []
    for source, state in _states().items():
        if state in ("in", "view-copy", "duplicate") and ".." not in source.split("/"):
            out.append((source, {"source": source, "phase": "indexed" if state == "in" else state, "engine": "argus_rag2"}))
    return out


def apply_watcher(body):
    """Same rule for the old Library watcher's own list (/ingest-status queue), which the pane checks row by row:
    a parked or failed file that RAG 2 has read, or that is no longer in the Library, is dropped from the list.
    Takes and returns the JSON body as bytes. Any fault returns it unchanged."""
    try:
        status = json.loads(body)
        queue = status.get("queue") if isinstance(status, dict) else None
        states = _states()
        if not isinstance(queue, list) or not states:
            return body
        def source_of(row):
            s = str(row.get("source") or row.get("path") or "").replace("\\", "/")
            return s.split("/Library/", 1)[1] if "/Library/" in s else s
        kept, read_by_rag2, gone = [], 0, 0
        for row in queue:
            if isinstance(row, dict) and str(row.get("phase") or "").lower() in ("failed", "quarantined", "needs_review"):
                src = source_of(row)
                if states.get(src) in ACCOUNTED:
                    read_by_rag2 += 1
                    continue
                if _file_is_gone(src):
                    gone += 1
                    continue
            kept.append(row)
        if not (read_by_rag2 or gone):
            return body
        status["queue"] = kept
        status["rag2"] = {"engine": "argus_rag2", "rows_read_by_rag2": read_by_rag2, "rows_file_no_longer_exists": gone}
        return (json.dumps(status, ensure_ascii=False) + "\n").encode("utf-8")
    except Exception:
        return body


def apply(overview):
    try:
        states = dict(_states())
        for row in overview.get("recent") or []:
            if isinstance(row, dict) and str(row.get("source") or "").startswith(FIXTURE_PREFIX):
                states[row["source"]] = "ignored"
        if not states or not isinstance(overview, dict) or not isinstance(overview.get("recent"), list):
            return overview
        def keep(row):
            return not (isinstance(row, dict) and states.get(str(row.get("source") or "")) in ACCOUNTED)
        recent = [row for row in overview["recent"] if keep(row)]
        removed = len(overview["recent"]) - len(recent)
        # a problem row for a file that is no longer in the Library is not something anyone can act on
        stale = [row for row in recent if isinstance(row, dict) and row.get("state") == "issue" and _file_is_gone(str(row.get("source") or ""))]
        if stale:
            ids = {id(row) for row in stale}
            recent = [row for row in recent if id(row) not in ids]
        out = dict(overview, recent=recent)
        if isinstance(overview.get("attention_count"), int):
            out["attention_count"] = sum(1 for row in recent if isinstance(row, dict) and row.get("state") == "issue")
        if isinstance(overview.get("deferred_count"), int):
            out["deferred_count"] = sum(1 for row in recent if isinstance(row, dict) and row.get("state") == "deferred")
        if isinstance(overview.get("registry_coverage_gaps"), list):
            gaps = [g for g in overview["registry_coverage_gaps"] if keep(g)]
            out["registry_coverage_gaps"] = gaps
            if isinstance(overview.get("registry_coverage_gap_count"), int):
                out["registry_coverage_gap_count"] = len(gaps)
        summary = {"engine": "argus_rag2", "project_rows_cleared": removed,
                   "rows_cleared_file_no_longer_exists": [str(row.get("source")) for row in stale]}
        try:
            with open(os.path.join(STATE, "status.json")) as fh:
                status = json.load(fh)
            summary.update(color=status.get("color"), updated=status.get("updated_text"),
                           projects={name: {"color": p["scoreboard"]["color"], "in": p["scoreboard"]["in"],
                                            "documents": p["scoreboard"]["documents"], "reason": p["scoreboard"]["reason"]}
                                     for name, p in (status.get("projects") or {}).items()})
        except Exception:
            pass
        out["rag2"] = summary
        # "Coverage & freshness details" on the pane: say what the new RAG holds, ahead of the old registry's own line
        try:
            projects = summary.get("projects") or {}
            if projects and isinstance(overview.get("ledger_coverage"), str):
                docs = sum(int(p.get("in") or 0) for name, p in projects.items() if name != "LIBRARY")
                lib = projects.get("LIBRARY") or {}
                line = "ARGUS RAG 2 (%s): %d project folders, %d project documents in; Library %s of %s documents in" % (
                    summary.get("updated") or "time unknown", len([n for n in projects if n != "LIBRARY"]), docs,
                    lib.get("in", "none"), lib.get("documents", "none"))
                out["ledger_coverage"] = line + ". Old registry: " + overview["ledger_coverage"]
        except Exception:
            pass
        # node and link counts: the same graph the Filter tree and the galaxy show (old ledger plus RAG 2 documents)
        try:
            if time.time() - _graph["at"] > 30:
                from api import argus_world as world
                ledger = world.resolve_rag_ingest_ledger()
                _graph.update(at=time.time(), nodes=len(world._build_rag_pool_graph(ledger)["nodes"]) if ledger else None)
                old = world._ledger_sources()
                _graph["extra_stored"] = sum(1 for source, state in _states().items() if state == "in" and source not in old)
            if _graph["nodes"] and isinstance(overview.get("node_count"), int):
                out["node_count"] = _graph["nodes"]
                out["link_count"] = _graph["nodes"] - 1
            if _graph.get("extra_stored") and isinstance(overview.get("store_count"), int):
                out["store_count"] = overview["store_count"] + _graph["extra_stored"]
        except Exception:
            pass
        return out
    except Exception:
        return overview
