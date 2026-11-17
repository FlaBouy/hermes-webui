#!/usr/bin/env python3
"""
jarvis_rag_projects.py — project-scoped ingest + watcher for the Jarvis RAG.

Drop design files into a per-project subfolder under PROJ_ROOT; this tags each
chunk with payload.project=<ProjectName> in the SAME 'jarvis_kb' collection.

  python3 jarvis_rag_projects.py seed                # record current files, no ingest
  python3 jarvis_rag_projects.py ingest              # one-shot ingest of everything
  python3 jarvis_rag_projects.py ingest-file <path>  # single file
  python3 jarvis_rag_projects.py watch               # watch loop (auto-ingest drops)

State: /Users/rick/.jarvis_rag_projects_state.json   Poll: 30s.

HEARTBEAT (2026-06-15): writes ~/.jarvis_rag_status/project.json every loop +
around each ingest, for the MK.2 panel INGEST tile (idle/active/error + heartbeat).
Run python3 -u under launchd.
"""
import sys, os, json, time, glob
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from jarvis_rag_poc import (extract, chunks_of, embed, qd, pid, delete_source,
                            count, COLLECTION)

PROJ_ROOT = "/Users/rick/Mounts/RAG_Pool/Projects"
STATE     = "/Users/rick/.jarvis_rag_projects_state.json"
INTERVAL  = 30
SUPPORTED = {".doc", ".docx", ".rtf", ".html", ".htm", ".txt", ".md", ".log", ".csv", ".pdf", ".xlsx", ".dxf"}

# ── heartbeat / status for the MK.2 panel ───────────────────────
STATUS_DIR  = os.path.expanduser("~/.jarvis_rag_status")
STATUS_FILE = os.path.join(STATUS_DIR, "project.json")
_status = {"name": "project", "status": "idle", "last_file": None, "last_error": None, "heartbeat": 0}

def write_status(status=None, last_file=None, last_error=None):
    if status is not None:     _status["status"] = status
    if last_file is not None:  _status["last_file"] = last_file
    if last_error is not None: _status["last_error"] = last_error
    _status["heartbeat"] = time.time()
    try:
        os.makedirs(STATUS_DIR, exist_ok=True)
        tmp = STATUS_FILE + ".tmp"
        with open(tmp, "w") as f: json.dump(_status, f)
        os.replace(tmp, STATUS_FILE)
    except Exception:
        pass


def project_of(path):
    rel = os.path.relpath(path, PROJ_ROOT)
    parts = rel.split(os.sep)
    return parts[0] if parts and parts[0] not in (".", "..") else None


def source_of(path):
    return "Projects/" + os.path.relpath(path, PROJ_ROOT)


def ingest_file(path):
    project = project_of(path)
    if not project:
        print("  skip (not under a project subfolder): %s" % path, flush=True)
        return 0
    source = source_of(path)
    delete_source(source)                       # clear old chunks for this file (handles edits)
    cks = chunks_of(extract(path))
    if not cks:
        print("  no text: %s" % source, flush=True)
        return 0
    vecs = embed(cks)
    pts = [{"id": pid(source, i), "vector": vecs[i],
            "payload": {"source": source, "abspath": path, "chunk": i,
                        "text": cks[i], "project": project}}
           for i in range(len(cks))]
    for j in range(0, len(pts), 64):
        qd("/collections/%s/points" % COLLECTION, {"points": pts[j:j+64]}, method="PUT")
    print("  [%s] %s  +%d chunks" % (project, os.path.basename(path), len(pts)), flush=True)
    return len(pts)


def scan():
    files = {}
    if not os.path.isdir(PROJ_ROOT):
        return files
    for p in glob.glob(os.path.join(PROJ_ROOT, "**", "*"), recursive=True):
        if os.path.isfile(p) and "/~" not in p and "/." not in p:
            if os.path.splitext(p)[1].lower() in SUPPORTED:
                try: files[p] = os.path.getmtime(p)
                except OSError: pass
    return files


def load():
    try:
        with open(STATE) as f: return json.load(f)
    except Exception: return {}


def save(s):
    tmp = STATE + ".tmp"
    with open(tmp, "w") as f: json.dump(s, f)
    os.replace(tmp, STATE)


def ingest_all():
    cur = scan()
    print("[projects] ingesting %d file(s) under %s" % (len(cur), PROJ_ROOT), flush=True)
    for p in cur:
        try: ingest_file(p)
        except Exception as e: print("  ERROR %s: %s" % (p, e), flush=True)
    print("[projects] done. collection holds %d vectors." % count(), flush=True)
    save(dict(cur))


def watch():
    state = load(); cur = scan()
    if not state:
        save(dict(cur)); state = dict(cur)
        print("[projects] seeded %d file(s) (no ingest)." % len(cur), flush=True)
    print("[projects] watching %s every %ds. known=%d" % (PROJ_ROOT, INTERVAL, len(state)), flush=True)
    write_status("idle")
    while True:
        try:
            cur = scan()
            for p, m in cur.items():
                if state.get(p) != m:
                    print("[projects] change: %s" % p, flush=True)
                    write_status("active", last_file=os.path.basename(p))
                    try:
                        ingest_file(p); state[p] = m; save(state)
                        write_status("idle")
                    except Exception as e:
                        print("[projects] ERROR %s: %s" % (p, e), flush=True)
                        write_status("error", last_error="%s: %s" % (os.path.basename(p), e))
            for p in list(state.keys()):
                if p not in cur:
                    del state[p]; save(state)   # forget deletions so re-adds re-trigger
            write_status("idle")          # heartbeat refresh (idle) each clean loop
        except Exception as e:
            print("[projects] loop error: %s" % e, flush=True)
            write_status("error", last_error="loop: %s" % e)
        time.sleep(INTERVAL)


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "watch"
    if mode == "seed":
        save(dict(scan())); print("[projects] seeded.", flush=True)
    elif mode == "ingest":
        ingest_all()
    elif mode == "ingest-file":
        ingest_file(sys.argv[2])
    else:
        watch()
