"""Existing Health Connect admission, paired capture and authenticated fallback."""
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
import re
import sqlite3
import stat
import threading
import time
import uuid

from .local_monitor import LocalUnavailable, _private_dir, _private_file, exchange
from .store import Identity, fields, reject, stamp, uid

LANES = {"hc": ("health.sqlite3", "com.sec.android.app.shealth", ("current_hr", "oxygen_saturation")),
         "cuff": ("cuff-source-v1/health.sqlite3", "com.quhwa.health", ("blood_pressure",))}
_BINDINGS = "full-health-phone-v1.json"
_PENDING = {}
_LOCK = threading.Lock()


def utc():
    return datetime.now(timezone.utc)


def read_bindings(root):
    from . import _decode
    try:
        out = _decode(_private_file(root / _BINDINGS, 4096))
    except FileNotFoundError:
        return None
    fields(out, {"schema", "owner", "scopes"})
    if (out["schema"] != "biggy.full-health-phone.v1" or not isinstance(out["scopes"], dict)
            or set(out["scopes"]) - LANES.keys()):
        reject("automatic_health_binding_rejected", 403)
    Identity(out["owner"], None).require()
    return out


def verify_scope(root, owner, lane):
    from . import _decode
    binding = read_bindings(root)
    if not binding or binding["owner"] != owner or lane not in binding["scopes"]:
        return None
    item = binding["scopes"][lane]
    fields(item, {"device", "epoch", "days", "paired_bound"})
    from .selected_phone import allows
    if not allows(root, owner, item["device"]):
        return None
    who = Identity(owner, item["device"])
    who.require(True)
    uid(item["epoch"])
    if item["days"] not in (7, 30) or type(item["paired_bound"]) is not bool:
        reject("automatic_health_binding_rejected", 403)
    relative, origin, metrics = LANES[lane]
    path = root / relative
    if not path.is_file():
        return None
    _private_dir(path.parent)
    if not stat.S_ISREG(path.lstat().st_mode):
        reject("automatic_health_binding_rejected", 403)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=2)) as conn:
        admission = conn.execute("SELECT epoch,origin,metrics,active,expires FROM admission WHERE owner=? AND device=?",
                                 (owner, who.device)).fetchone()
        windows = conn.execute("SELECT metric,days FROM coverage WHERE owner=? AND device=? AND origin=?",
                               (owner, who.device, origin)).fetchall()
    if not admission:
        return None
    epoch, actual_origin, actual_metrics, active, expires = admission
    if (not active or actual_origin != origin or not set(metrics) <= set(_decode(actual_metrics)) or
            epoch != item["epoch"] or expires is not None and expires <= utc().timestamp() or
            any(metric in metrics and days != item["days"] for metric, days in windows)):
        return None
    return who, item


def paired_configuration(root, who, item):
    from . import _decode
    paired = _decode(_private_file(root / "paired-monitor-v1.json", 4096))
    if paired.get("schema") != "biggy.paired-monitor.v1" or paired["owner"] != who.owner or paired["device"] != who.device:
        reject("automatic_health_binding_rejected", 403)
    return {**paired, "epoch": item["epoch"], "days": item["days"]}


def pending(root, who, lane, item):
    from .selected_phone import allows
    if not allows(root, who.owner, who.device):
        reject("selected_phone_enrollment_pending", 409)
    key = root, who.owner, lane
    with _LOCK:
        existing = _PENDING.get(key)
        if existing and time.monotonic() - existing["tick"] < 240 and existing["epoch"] == item["epoch"]:
            return existing
        if len(_PENDING) >= 64:
            for stale in [k for k,v in _PENDING.items() if time.monotonic()-v["tick"] >= 240]:
                _PENDING.pop(stale)
        if len(_PENDING) >= 64 and key not in _PENDING:
            reject("automatic_health_capacity", 429)
        command = {"request_id": str(uuid.uuid4()), "tick": time.monotonic(), "epoch": item["epoch"],
                   "device": who.device, "accepted": [], "batch_ids": {m: str(uuid.uuid4()) for m in LANES[lane][2]}}
        _PENDING[key] = command
        return command


def status_metadata(root, who, lane):
    active = verify_scope(root, who.owner, lane)
    if not active or active[0] != who:
        return None
    days = active[1]["days"]
    with _LOCK:
        command = _PENDING.get((root, who.owner, lane))
        if (command and command["device"] == who.device and command["epoch"] == active[1]["epoch"]
                and time.monotonic() - command["tick"] < 240 and len(command["accepted"]) < len(command["batch_ids"])):
            return {"days": days, "request_id": command["request_id"], "batch_ids": command["batch_ids"]}
    return {"days": days}


def accepted(root, who, lane, body):
    with _LOCK:
        item = _PENDING.get((root, who.owner, lane))
        metric = body["export"].get("metric")
        if (item and item["device"] == who.device and item["epoch"] == body.get("admission_epoch")
                and item["batch_ids"].get(metric) == body.get("batch_id") and metric not in item["accepted"]):
            item["accepted"].append(metric)


def fallback_state(root, owner, lane):
    with _LOCK:
        item = _PENDING.get((root, owner, lane))
        if not item:
            return None
        if len(item["accepted"]) == len(item["batch_ids"]):
            return "accepted"
        if time.monotonic() - item["tick"] >= 240:
            return "partial" if item["accepted"] else "deferred"
        return "companion_pending"


def read(root, owner, lane):
    active = verify_scope(root, owner, lane)
    if not active:
        from .selected_phone import allows
        return "selected_phone_enrollment_pending" if not allows(root, owner, None) else "source_not_admitted"
    who, item = active
    if not item["paired_bound"]:
        pending(root, who, lane, item)
        try:  # wake the companion now through Phantom (2026-11-22)
            from api.phantom_watch import _link
            _link("POST", "/health/sync", {}, timeout=8)
        except Exception:
            pass
        return "companion_pending"
    try:
        result, _, issued = exchange(root, paired_configuration(root, who, item), str(uuid.uuid4()), "read_" + lane)
    except LocalUnavailable:
        pending(root, who, lane, item)
        return "companion_pending"
    state = result.get("state")
    if state in ("background_permission_required", "health_connect_unavailable", "health_connect_busy", "local_deadline"):
        return state
    fields(result, {"nonce", "state", "export"})
    fields(result["export"], {"snapshots", "gaps"})
    snapshots = result["export"]["snapshots"]
    if state not in ("read_complete", "partial") or not isinstance(snapshots, list) or not 0 < len(snapshots) <= len(LANES[lane][2]):
        reject("automatic_health_response_rejected")
    if verify_scope(root, owner, lane) != active:
        reject("automatic_health_binding_rejected", 403)
    read_at = datetime.fromtimestamp(issued/1000, timezone.utc)
    seen = set()
    for snapshot in snapshots:
        if (not isinstance(snapshot, dict) or snapshot.get("metric") not in LANES[lane][2] or
                snapshot["metric"] in seen or snapshot.get("origin_package") != LANES[lane][1] or
                snapshot.get("window_days") != item["days"] or stamp(snapshot.get("end")) != read_at or
                (lane=="cuff" and snapshot.get("complete") is not True) or
                (not snapshot.get("complete") and not snapshot.get("rows"))):
            reject("automatic_health_response_rejected")
        seen.add(snapshot["metric"])
    if lane == "cuff":
        from .cuff_store import CuffStore
        store = CuffStore(root / "cuff-source-v1")
    else:
        from .store import Store
        store = Store(root)
    count = 0
    try:
        for snapshot in snapshots:
            saved = store.ingest(who, {"batch_id": str(uuid.uuid4()), "admission_epoch": item["epoch"],
                                       "export": snapshot, "retain_unseen": True}, utc())
            count += saved["sample_count"]
    finally:
        store.close()
    return "partial" if state=="partial" or len(seen)<len(LANES[lane][2]) else "accepted" if count else "complete_empty"
