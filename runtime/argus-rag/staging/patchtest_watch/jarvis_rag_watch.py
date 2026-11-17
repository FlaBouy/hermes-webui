#!/usr/bin/env python3
"""
jarvis_rag_watch.py  —  Folder watcher / auto-ingest (Smedley, docling-default runtime)
================================================================================
v2 (2026-06-16) — hardened after the docling-wedge incident.

What changed vs v1 (and WHY):
  - PER-FILE TIMEOUT via ISOLATED SUBPROCESS. Each file is ingested by spawning
    `jarvis_rag_poc.py ingest-file <path>` as a child and enforcing a hard
    FILE_TIMEOUT, killing the child if it overruns. docling will NOT yield to an
    in-process signal, so a single bad PDF can no longer peg cores forever or block
    the whole watcher (the v1 failure: sw11601 Process Operations Manual.pdf hung
    docling for 12+ min and wedged the line).
  - QUARANTINE. A file that times out (terminal, 1 strike) or errors MAX_STRIKES
    times is parked in a quarantine sidecar and skipped until its mtime changes
    (a genuine edit earns one fresh attempt) or Rick clears it. Kills the v1
    poison-loop where a failing file re-ingested every 30s forever because state
    was never advanced.
  - DEDUPE by content sha256. Identical content is ingested once; later copies in
    other folders are recorded + skipped (no duplicate vectors, no repeat grind).
    Content that TIMED OUT is remembered (bad_hashes) so identical copies are
    quarantined immediately instead of each eating a full timeout.
  - HEARTBEAT stays fresh DURING a long ingest (ticked every HEARTBEAT_TICK s while
    the child runs), so the MK.2 panel won't false-flag a legitimately slow file as
    a hung watcher.
  - STATE ADVANCES on every terminal outcome (success / dup-skip / quarantine);
    only an under-limit retry leaves state stale on purpose.

Usage:
  python3 jarvis_rag_watch.py seed     # record current files WITHOUT ingesting
  python3 jarvis_rag_watch.py          # watch loop (auto-ingest changes)

Files:
  State : /Users/rick/.jarvis_rag_watch_state.json   {abspath: mtime}
  Meta  : /Users/rick/.jarvis_rag_watch_meta.json    {quarantine, hashes, bad_hashes, strikes}
  Status: ~/.jarvis_rag_status/library.json          (MK.2 panel reads this)

Env overrides: RAG_WATCH_INTERVAL (30), RAG_WATCH_FILE_TIMEOUT (600),
               RAG_WATCH_MAX_STRIKES (3), RAG_WATCH_HEARTBEAT_TICK (20)
Run with `python3 -u` under launchd for live logs.
"""
import sys, os, json, time, glob, hashlib, subprocess, tempfile, re
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, "/Users/rick/bin")
sys.path.insert(0, "/Users/rick/hermes-webui/api")
from jarvis_rag_poc import DEFAULT_FOLDERS
try:
    import jarvis_rag_ingest_events as ingest_events
except Exception:
    ingest_events = None

HERE         = os.path.dirname(os.path.abspath(__file__))
POC          = os.path.join(HERE, "jarvis_rag_poc.py")
PYEXE        = sys.executable                      # the docling venv interpreter we run under

STATE        = "/Users/rick/.jarvis_rag_watch_state.json"
META         = "/Users/rick/.jarvis_rag_watch_meta.json"
INTERVAL     = int(os.environ.get("RAG_WATCH_INTERVAL", "30"))
FILE_TIMEOUT = int(os.environ.get("RAG_WATCH_FILE_TIMEOUT", "600"))   # hard cap per file (10 min)
MAX_STRIKES  = int(os.environ.get("RAG_WATCH_MAX_STRIKES", "3"))      # non-timeout errors before quarantine
HEARTBEAT_TICK = int(os.environ.get("RAG_WATCH_HEARTBEAT_TICK", "20"))
SUPPORTED    = {".doc", ".docx", ".rtf", ".html", ".htm", ".txt", ".md", ".log", ".csv", ".pdf", ".xlsx", ".dxf"}

# ── heartbeat / status for the MK.2 panel ───────────────────────
STATUS_DIR  = os.path.expanduser("~/.jarvis_rag_status")
STATUS_FILE = os.path.join(STATUS_DIR, "library.json")
_status = {"name": "library", "status": "idle", "last_file": None, "last_error": None,
           "quarantined": 0, "heartbeat": 0}
try:
    with open(STATUS_FILE) as f:
        prev = json.load(f)
    if isinstance(prev, dict):
        for k, v in prev.items():
            if v is not None:
                _status[k] = v
except Exception:
    pass

def write_status(status=None, last_file=None, last_error=None, quarantined=None, current_phase=None, clear_error=False):
    if status is not None:      _status["status"] = status
    if last_file is not None:   _status["last_file"] = last_file
    if clear_error:             _status["last_error"] = None
    elif last_error is not None: _status["last_error"] = last_error
    if quarantined is not None: _status["quarantined"] = quarantined
    if current_phase is not None: _status["current_phase"] = current_phase
    _status["heartbeat"] = time.time()
    processing = _status.get("status") == "active" or str(_status.get("current_phase") or "") in {
        "detected", "queued", "extracting", "indexing"
    }
    failed = _status.get("status") == "error" or str(_status.get("current_phase") or "") in {
        "failed", "quarantined"
    }
    _status["indicator"] = "red" if (processing or failed) else "green"
    _status["indicator_state"] = "ACTIVE" if processing else ("ALARM" if failed else "RUNNING")
    try:
        os.makedirs(STATUS_DIR, exist_ok=True)
        tmp = STATUS_FILE + ".tmp"
        with open(tmp, "w") as f: json.dump(_status, f)
        os.replace(tmp, STATUS_FILE)
    except Exception:
        pass  # status reporting must never break ingestion
    if ingest_events is not None and last_file and current_phase:
        try:
            # Heartbeat file is source of truth for Mk.2; ledger is the queue.
            pass
        except Exception:
            pass

# ── json sidecar helpers ────────────────────────────────────────
def _load(path, default):
    try:
        with open(path) as f: return json.load(f)
    except Exception:
        return default

def _save(path, obj):
    tmp = path + ".tmp"
    with open(tmp, "w") as f: json.dump(obj, f)
    os.replace(tmp, path)

def load_state():  return _load(STATE, {})
def save_state(s): _save(STATE, s)

def load_meta():
    m = _load(META, {})
    m.setdefault("quarantine", {})   # {abspath: {mtime, strikes, reason, first_seen, last_seen}}
    m.setdefault("hashes", {})       # {sha256: abspath}  (good content, ingested once)
    m.setdefault("review_hashes", {}) # {sha256: abspath} (indexed but OCR review required)
    m.setdefault("bad_hashes", {})   # {sha256: reason}   (content that timed out)
    m.setdefault("strikes", {})      # {abspath: {count, reason, mtime}}  (transient retry tracking)
    return m
def save_meta(m): _save(META, m)

def sha256_of(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for blk in iter(lambda: f.read(1 << 20), b""):
            h.update(blk)
    return h.hexdigest()

# ── scan ────────────────────────────────────────────────────────
def scan():
    files = {}
    for f in DEFAULT_FOLDERS:
        for p in glob.glob(os.path.join(f, "**", "*"), recursive=True):
            if os.path.isfile(p) and "/~" not in p and "/." not in p:
                if os.path.splitext(p)[1].lower() in SUPPORTED:
                    try: files[p] = os.path.getmtime(p)
                    except OSError: pass
    return files

def changed_priority(path):
    """Process explicitly queued uploads before an unmonitored-folder backlog."""
    if ingest_events is not None:
        try:
            ledger = ingest_events.load_ledger()
            entry = (ledger.get("files") or {}).get(os.path.realpath(path)) or {}
            if str(entry.get("phase") or "").lower() in {"queued", "detected"}:
                return (0, str(entry.get("queued_at") or entry.get("detected_at") or ""), path)
        except Exception:
            pass
    return (1, "", path)

# ── isolated, time-boxed ingest of ONE file ─────────────────────
def ingest_subproc(path, tick):
    """Spawn `jarvis_rag_poc.py ingest-file <path>` as a child, enforce FILE_TIMEOUT,
    tick the heartbeat while it runs. Returns (ok: bool, reason: str)."""
    lf = tempfile.NamedTemporaryFile(prefix="ragingest_", suffix=".log", delete=False)
    logpath = lf.name; lf.close()
    rc = None
    with open(logpath, "w") as out:
        proc = subprocess.Popen([PYEXE, POC, "ingest-file", path], stdout=out, stderr=subprocess.STDOUT)
        start = last = time.time()
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            now = time.time()
            if now - start > FILE_TIMEOUT:
                proc.kill()
                try: proc.wait(timeout=10)
                except Exception: pass
                rc = "TIMEOUT"
                break
            if now - last >= HEARTBEAT_TICK:
                try: tick()
                except Exception: pass
                last = now
            time.sleep(1)
    ok = (rc == 0)
    reason = ""
    result = {"chunks": None, "quality_state": "failed", "warnings": []}
    try:
        with open(logpath) as f:
            lines = [l for l in f.read().strip().splitlines() if l.strip()]
        if not ok:
            if rc == "TIMEOUT":
                reason = "timeout"
            else:
                reason = ("rc=%s | %s" % (rc, lines[-1] if lines else "no output"))[:200]
        for line in reversed(lines):
            if line.startswith("INGEST_RESULT_JSON="):
                try:
                    parsed = json.loads(line.split("=", 1)[1])
                    if isinstance(parsed, dict):
                        result.update(parsed)
                except Exception:
                    pass
                continue
            m = re.search(r"upserted\s+(\d+)\s+chunks", line, re.I)
            if m:
                result["chunks"] = int(m.group(1))
                break
    except Exception:
        if not ok:
            reason = "timeout" if rc == "TIMEOUT" else ("rc=%s" % rc)
    try: os.unlink(logpath)
    except Exception: pass
    return ok, reason, result

# ── main ────────────────────────────────────────────────────────
def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "watch"
    state = load_state()
    meta  = load_meta()
    cur = scan()
    if mode == "seed" or not state:
        save_state(dict(cur))
        print("[watch] seeded %d files (no ingest). %d folders, every %ds."
              % (len(cur), len(DEFAULT_FOLDERS), INTERVAL), flush=True)
        state = dict(cur)
        if mode == "seed":
            return
    print("[watch] running. interval=%ds file_timeout=%ds max_strikes=%d known=%d quarantined=%d"
          % (INTERVAL, FILE_TIMEOUT, MAX_STRIKES, len(state), len(meta["quarantine"])), flush=True)
    write_status("idle", quarantined=len(meta["quarantine"]))
    while True:
        try:
            cur = scan()
            changed = sorted(
                (p for p, m in cur.items() if state.get(p) != m),
                key=changed_priority,
            )
            for p in changed:
                base = os.path.basename(p)
                if ingest_events is not None:
                    try: ingest_events.record_file_event(p, "detected")
                    except Exception: pass
                write_status("active", last_file=base, current_phase="detected")

                # 1) terminally quarantined for THIS version -> skip, advance state
                q = meta["quarantine"].get(p)
                if q and q.get("mtime") == cur[p]:
                    state[p] = cur[p]; save_state(state)
                    continue

                # 2) content hash
                try: sha = sha256_of(p)
                except Exception: sha = None

                # 3) known-bad content (timed out elsewhere) -> quarantine immediately
                if sha and sha in meta["bad_hashes"]:
                    meta["quarantine"][p] = {"mtime": cur[p], "strikes": 1,
                        "reason": "dup-of-bad: " + str(meta["bad_hashes"][sha]),
                        "first_seen": time.time(), "last_seen": time.time()}
                    save_meta(meta); state[p] = cur[p]; save_state(state)
                    print("[watch] QUARANTINE (dup-of-bad) %s" % base, flush=True)
                    write_status("error", last_file=base, last_error="%s: dup-of-bad" % base,
                                 quarantined=len(meta["quarantine"]))
                    continue

                # 4) identical good content already ingested -> dup-skip
                if sha and sha in meta["hashes"] and meta["hashes"][sha] != p:
                    state[p] = cur[p]; save_state(state)
                    print("[watch] dup-skip %s (== %s)" % (base, os.path.basename(meta["hashes"][sha])), flush=True)
                    continue

                # 5) ingest (isolated + time-boxed)
                print("[watch] change: %s" % p, flush=True)
                if ingest_events is not None:
                    try: ingest_events.record_file_event(p, "extracting")
                    except Exception: pass
                write_status("active", last_file=base, current_phase="extracting")
                ok, reason, result = ingest_subproc(
                    p,
                    lambda b=base: write_status("active", last_file=b, current_phase="indexing"),
                )

                if ok and result.get("quality_state") == "verified":
                    if sha:
                        meta["hashes"][sha] = p
                        meta["review_hashes"].pop(sha, None)
                    meta["quarantine"].pop(p, None); meta["strikes"].pop(p, None)
                    save_meta(meta)
                    state[p] = cur[p]; save_state(state)
                    if ingest_events is not None:
                        try: ingest_events.record_file_event(
                            p, "indexed", chunks=result.get("chunks"),
                            quality_state=result.get("quality_state"),
                            extraction_mode=result.get("extraction_mode"),
                            ocr_verification_state=result.get("ocr_verification_state"),
                            page_count=result.get("page_count"),
                            ocr_pages=result.get("ocr_pages"),
                            text_pages=result.get("text_pages"),
                            extracted_chars=result.get("extracted_chars"),
                            table_rows=result.get("table_rows"),
                            warnings=result.get("warnings"),
                            manifest_path=result.get("manifest_path"),
                        )
                        except Exception: pass
                    write_status("idle", last_file=base, current_phase="indexed",
                                 quarantined=len(meta["quarantine"]), clear_error=True)
                elif ok:
                    warnings = result.get("warnings") or ["extraction requires operator review"]
                    review_reason = "; ".join(str(value) for value in warnings)
                    if sha:
                        meta["review_hashes"][sha] = p
                        meta["hashes"].pop(sha, None)
                    meta["quarantine"].pop(p, None); meta["strikes"].pop(p, None)
                    save_meta(meta)
                    state[p] = cur[p]; save_state(state)
                    print("[watch] NEEDS REVIEW %s : %s" % (base, review_reason), flush=True)
                    if ingest_events is not None:
                        try: ingest_events.record_file_event(
                            p, "needs_review", reason=review_reason,
                            chunks=result.get("chunks"),
                            quality_state=result.get("quality_state"),
                            extraction_mode=result.get("extraction_mode"),
                            ocr_verification_state=result.get("ocr_verification_state"),
                            page_count=result.get("page_count"),
                            ocr_pages=result.get("ocr_pages"),
                            text_pages=result.get("text_pages"),
                            extracted_chars=result.get("extracted_chars"),
                            table_rows=result.get("table_rows"),
                            warnings=result.get("warnings"),
                            manifest_path=result.get("manifest_path"),
                        )
                        except Exception: pass
                    write_status("error", last_file=base,
                                 last_error="%s: %s" % (base, review_reason),
                                 current_phase="needs_review",
                                 quarantined=len(meta["quarantine"]))
                elif reason == "timeout":
                    meta["quarantine"][p] = {"mtime": cur[p], "strikes": 1,
                        "reason": "timeout>%ds" % FILE_TIMEOUT,
                        "first_seen": time.time(), "last_seen": time.time()}
                    if sha: meta["bad_hashes"][sha] = "timeout"
                    meta["strikes"].pop(p, None)
                    save_meta(meta); state[p] = cur[p]; save_state(state)
                    print("[watch] QUARANTINE (timeout) %s" % base, flush=True)
                    if ingest_events is not None:
                        try: ingest_events.record_file_event(p, "quarantined", reason="timeout>%ds" % FILE_TIMEOUT)
                        except Exception: pass
                    write_status("error", last_file=base, last_error="%s: timeout" % base,
                                 current_phase="quarantined",
                                 quarantined=len(meta["quarantine"]))
                else:
                    rec = meta["strikes"].get(p, {"count": 0})
                    rec["count"] = rec.get("count", 0) + 1
                    rec["reason"] = reason; rec["mtime"] = cur[p]
                    meta["strikes"][p] = rec
                    if rec["count"] >= MAX_STRIKES:
                        meta["quarantine"][p] = {"mtime": cur[p], "strikes": rec["count"],
                            "reason": reason, "first_seen": time.time(), "last_seen": time.time()}
                        meta["strikes"].pop(p, None)
                        save_meta(meta); state[p] = cur[p]; save_state(state)   # stop retrying
                        print("[watch] QUARANTINE (%d strikes) %s : %s" % (MAX_STRIKES, base, reason), flush=True)
                        phase = "quarantined"
                    else:
                        save_meta(meta)   # leave state stale -> bounded retry next loop
                        print("[watch] strike %d/%d %s : %s" % (rec["count"], MAX_STRIKES, base, reason), flush=True)
                        phase = "failed"
                    if ingest_events is not None:
                        try: ingest_events.record_file_event(p, phase, reason=reason)
                        except Exception: pass
                    write_status("error", last_file=base, last_error="%s: %s" % (base, reason),
                                 current_phase=phase,
                                 quarantined=len(meta["quarantine"]))

            # forget deletions so re-adds re-trigger
            for p in list(state.keys()):
                if p not in cur:
                    del state[p]; save_state(state)

            write_status("idle", quarantined=len(meta["quarantine"]),
                         current_phase="idle")
        except Exception as e:
            print("[watch] loop error: %s" % e, flush=True)
            write_status("error", last_error="loop: %s" % e)
        time.sleep(INTERVAL)

if __name__ == "__main__":
    main()
