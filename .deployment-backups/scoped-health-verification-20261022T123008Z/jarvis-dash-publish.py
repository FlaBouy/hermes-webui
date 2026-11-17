#!/usr/bin/env python3
# jarvis-dash-publish.py — Smedley dashboard feed publisher
# Writes feed to ~/.jarvis_rag_status/smedley_feeds.json (local only).
# smedley-feed-serve.py (LaunchAgent com.flabo.smedley.feed-serve, port 8788)
# serves it over HTTP on the LAN. HAL fetches http://192.168.0.15:8788/smedley_feeds.json
# directly — no SMB write required or attempted.
#
# SMB write history: abandoned after repeated EPERM from launchd Aqua context.
# macOS launchd StartInterval agents do not inherit the GUI session's SMB write
# credentials even when loaded in the Aqua domain. Local write is always clean.
#
# v2 (2026-06-22): rag() now aggregates BOTH watcher heartbeat files
# (library.json + project.json) using exact MK.2 ingest_state() logic.
# STALE_SEC aligned to 90s (3x 30s poll interval) to match MK.2.
# quarantined is the sum of both watcher quarantine counts.

import json, os, re, time, datetime, urllib.request

LOCAL_OUT       = os.path.expanduser("~/.jarvis_rag_status/smedley_feeds.json")
RAG_STATUS_DIR  = os.path.expanduser("~/.jarvis_rag_status")
CONFIG          = os.path.expanduser("~/.hermes/config.yaml")
STALE_SEC       = 90    # 3x the 30s watcher poll — matches MK.2 HEARTBEAT_STALE_S
WATCHER_NAMES   = ("library", "project")


def _read_watcher(name):
    """Return parsed watcher status dict, or None if unreadable."""
    path = os.path.join(RAG_STATUS_DIR, name + ".json")
    try:
        with open(path) as f:
            return json.load(f)
    except Exception:
        return None


def rag():
    """Aggregate both watcher heartbeats into a single feed state.
    Logic mirrors MK.2 ingest_state() exactly:
      ACTIVE  — either watcher has status=='active' AND heartbeat age < STALE_SEC
      ALARM   — either watcher stale (age >= STALE_SEC) OR status=='error'
                OR watcher file unreadable
      INACTIVE — both watchers idle, fresh, no error
    quarantined = sum of quarantine counts from all readable watcher files.
    """
    now       = time.time()
    overall   = "INACTIVE"
    any_active = False
    total_quarantined = 0
    last_file  = None
    last_error = None
    watcher_details = {}

    for name in WATCHER_NAMES:
        d = _read_watcher(name)
        if d is None:
            # Unreadable / missing watcher file — ALARM
            overall = "ALARM"
            watcher_details[name] = {"ok": False, "status": "NO FILE", "stale": True}
            continue

        hb    = d.get("heartbeat", 0) or 0
        age   = int(now - hb) if hb else None
        stale = (age is None) or (age >= STALE_SEC)
        raw   = d.get("status", "unknown")
        phase = str(d.get("current_phase") or "")
        if phase in {"detected", "queued", "extracting", "indexing"}:
            raw = "active"
        ok    = (not stale) and (raw != "error")

        total_quarantined += d.get("quarantined", 0) or 0

        # Track last_file and last_error across both watchers
        if name == "library" and d.get("last_file"):
            last_file = d["last_file"]
        elif last_file is None and d.get("last_file"):
            last_file = d["last_file"]
        if d.get("last_error"):
            last_error = d["last_error"]

        watcher_details[name] = {
            "ok": ok, "status": raw,
            "stale": stale, "heartbeat_age_sec": age,
        }

        if not ok:
            overall = "ALARM"
        elif raw == "active":
            any_active = True

    # Escalate from INACTIVE to ACTIVE if any watcher is active and no alarm
    if overall != "ALARM" and any_active:
        overall = "ACTIVE"
    color = {"INACTIVE": "green", "ACTIVE": "red", "ALARM": "red"}.get(overall, "red")

    last_phase = None
    identity = None
    try:
        import jarvis_rag_ingest_events as ingest_events
        live = ingest_events.build_ingest_status()
        last_file = live.get("last_file") or last_file
        last_error = live.get("last_error") if live.get("last_error") is not None else last_error
        last_phase = live.get("current_phase")
        identity = live.get("last_file")
        if live.get("indicator") == "red":
            color = "red"
            if str(live.get("status")) == "active" or str(live.get("current_phase") or "") in ingest_events.PROCESSING:
                overall = "ACTIVE"
            elif str(live.get("status")) == "error":
                overall = "ALARM"
        elif live.get("indicator") == "green" and overall != "ALARM":
            color = "green"
    except Exception:
        live = {}
        for name in WATCHER_NAMES:
            d = _read_watcher(name) or {}
            if d.get("current_phase"):
                last_phase = d.get("current_phase")
            if d.get("last_file"):
                last_file = d.get("last_file")

    return {
        "state":            overall,
        "color":            color,
        "quarantined":      total_quarantined,
        "last_file":        last_file,
        "last_error":       last_error,
        "current_phase":    last_phase,
        "identity":         identity or last_file,
        "indicator":        color,
        "queue_head":       (live.get("queue") or [None])[0] if isinstance(live, dict) else None,
        "watcher_details":  watcher_details,
        "updated_epoch":    int(now),
    }


def hermes_model():
    try:
        txt = open(CONFIG).read()
        m = re.search(r"^model:\s*\n\s*default:\s*(\S+)\s*\n\s*provider:\s*(\S+)", txt, re.M)
        if m:
            return m.group(1), m.group(2)
    except Exception:
        pass
    return None, None


def webui():
    info = {"port": 8787, "up": False}
    try:
        with urllib.request.urlopen("http://127.0.0.1:8787/health", timeout=2) as r:
            info["up"] = (r.status == 200)
            try:
                h = json.loads(r.read().decode())
                info["active_runs"] = h.get("active_runs")
                info["sessions"]    = h.get("sessions")
            except Exception:
                pass
    except Exception:
        pass
    return info


def main():
    model, provider = hermes_model()
    out = {
        "machine":      "Smedley",
        "updated":      datetime.datetime.now().isoformat(timespec="seconds"),
        "updated_epoch": int(time.time()),
        "rag_jarvis_kb": rag(),
        "hermes": {
            "model":    model,
            "provider": provider,
            "base_url": "http://127.0.0.1:1234/v1",
            **webui(),
        },
    }
    try:
        os.makedirs(os.path.dirname(LOCAL_OUT), exist_ok=True)
        tmp = LOCAL_OUT + ".tmp"
        with open(tmp, "w") as f:
            json.dump(out, f, indent=1)
        os.replace(tmp, LOCAL_OUT)
        print("published", LOCAL_OUT)
    except Exception as e:
        print("publish FAILED:", str(e)[:160])


if __name__ == "__main__":
    main()
