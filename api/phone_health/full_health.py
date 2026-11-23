"""Owner-scoped full Health page and asynchronous upstream work."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
import threading
import time
from urllib.parse import parse_qs
import uuid

from . import ecg_intake, health_v2_bridge, health_v2_model, vitals_refresh
from .local_monitor import _private_file
from .store import Identity, Refused, fields, reject

_POLICY="full-health-owner-v1.json"
_LOCK=threading.Lock()
_POOL=ThreadPoolExecutor(max_workers=4,thread_name_prefix="full-health")
_JOBS={}
_CACHE={}


def now():
    return datetime.now(timezone.utc)


def policy(root, owner):
    from . import _decode
    try:
        data=_decode(_private_file(root/_POLICY,4096))
    except FileNotFoundError:
        return None
    fields(data,{"schema","owner","oura_bridge","local_ecg_inbox","paired_ecg_inbox","phone_vitals"})
    if (data["schema"]!="biggy.full-health-owner.v1" or
            any(type(data[name]) is not bool for name in ("oura_bridge","local_ecg_inbox","paired_ecg_inbox","phone_vitals"))):
        reject("full_health_policy_rejected",403)
    Identity(data["owner"],None).require()
    return data if data["owner"]==owner else None


def _store_snapshot(key,value):
    snapshot=health_v2_model.canonical_snapshot(value,now())
    with _LOCK:
        prior=_CACHE.get(key)
        if prior and health_v2_model.time_key(prior["published_at"])>health_v2_model.time_key(snapshot["published_at"]):
            return
        _CACHE[key]=snapshot


def _set(key,job,name,state):
    with _LOCK:
        if _JOBS.get(key) is job:
            job["states"][name]=state


def _collect_oura(key,job):
    try:
        old=health_v2_bridge.fetch(trigger=True)
        if old:
            _store_snapshot(key,old)
        _set(key,job,"oura","pending")
        # Existing collector works asynchronously. Read only its private normalized snapshot.
        observed=old["published_at"] if old else None
        updated=False
        previous_seen=observed
        for delay in (5,10,15,20,25):
            time.sleep(delay)
            if not policy(*key):
                return
            data=health_v2_bridge.fetch()
            if data and data.get("published_at")!=observed:
                _store_snapshot(key,data)
                updated=True
            # The collector publishes per-lane. Wait through one stable read so
            # a refreshed first lane cannot hide later progress in the same run.
            if updated and data and data.get("published_at")==previous_seen and len(data.get("collections",{}))==19:
                _set(key,job,"oura","observed")
                return
            if data:
                previous_seen=data.get("published_at")
        _set(key,job,"oura","observed" if updated else "deferred")
    except Exception:
        _set(key,job,"oura","unavailable")


def _collect_phone(key,job):
    root,owner=key
    from .local_monitor import current_admission
    from .monitor_refresh import coordinator
    # Let the already-qualified BP reader use its lane first.
    time.sleep(1)
    for _ in range(24):
        bp=current_admission(root,owner,now())
        if not bp or coordinator.status(root,bp)["state"]!="local_pending":
            break
        time.sleep(2)
    for lane in ("hc","cuff"):
        try:
            enabled=policy(root,owner)
            state=vitals_refresh.read(root,owner,lane) if enabled and enabled["phone_vitals"] else "source_not_admitted"
        except Exception:
            state="unavailable"
        _set(key,job,lane,state)


def _collect_ecg(key,job,config):
    try:
        state=ecg_intake.reconcile(*key,local_enabled=config["local_ecg_inbox"],phone_enabled=config["paired_ecg_inbox"])["state"]
    except Exception:
        state="unavailable"
    _set(key,job,"ecg",state)


def start(root,owner,config):
    from .selected_phone import allows
    selected = not allows(root, owner, None)
    ready = {"hc": True, "cuff": True}
    phone_states = {"hc": "pending", "cuff": "pending"}
    if selected and config["phone_vitals"]:
        for lane in ("hc", "cuff"):
            try:
                ready[lane] = vitals_refresh.verify_scope(root, owner, lane) is not None
                if not ready[lane]:
                    phone_states[lane] = "selected_phone_enrollment_pending"
            except Exception:
                ready[lane] = False
                phone_states[lane] = "unavailable"
    key=(root,owner)
    tick=time.monotonic()
    with _LOCK:
        existing=_JOBS.get(key)
        if existing and tick-existing["tick"]<120:
            return {"request_id":existing["id"],"coalesced":True,"states":dict(existing["states"])}
        if len(_JOBS)>=32 and key not in _JOBS:
            reject("full_health_capacity",429)
        job={"id":str(uuid.uuid4()),"tick":tick,"states":{
            "oura":"pending" if config["oura_bridge"] else "source_not_configured",
            "hc":phone_states["hc"] if config["phone_vitals"] else "phone_update_pending",
            "cuff":phone_states["cuff"] if config["phone_vitals"] else "phone_update_pending",
            "ecg":"pending" if config["local_ecg_inbox"] or config["paired_ecg_inbox"] else "export_required"}}
        _JOBS[key]=job
    if config["oura_bridge"]:
        _POOL.submit(_collect_oura,key,job)
    if config["phone_vitals"] and any(ready.values()):
        _POOL.submit(_collect_phone,key,job)
    if config["local_ecg_inbox"] or config["paired_ecg_inbox"]:
        _POOL.submit(_collect_ecg,key,job,config)
    return {"request_id":job["id"],"coalesced":False,"states":dict(job["states"])}


def _actor(handler,identify):
    from . import _approved_display_alias, identity
    from api.auth import get_session_info
    from api.fleet_nats.http import auth_context
    authenticate=identify or identity
    actor=authenticate(handler,device_required=False)
    actor.require()
    if actor.device is None:
        principal,profile,cookie=auth_context(handler)
        session=get_session_info(cookie) if principal and profile=="biggy" and cookie else None
        if not isinstance(session,dict) or _approved_display_alias(session)!=actor.owner:
            reject("full_health_owner_required",403)
    return actor


def handle(handler,parsed,method,base,reply,identify):
    from api import routes
    from . import _rate, _read_body
    try:
        if not routes._check_same_origin_browser_request(handler,require_provenance=True) or not routes._check_csrf(handler):
            reject("existing_origin_csrf_required",403)
        actor=_actor(handler,identify)
        config=policy(base,actor.owner)
        if config is None:
            return reply({"error_code":"full_health_unavailable"},404)
        if method=="POST":
            _rate(actor)
            if (parsed.query or handler.headers.get_all("Content-Length")!=["2"] or
                    handler.headers.get("Content-Type","").split(";",1)[0].strip().lower()!="application/json" or
                    handler.headers.get("Transfer-Encoding") or handler.headers.get("Content-Encoding") or _read_body(handler,2)!=b"{}"):
                reject("bounded_refresh_body_required",415)
            return reply(start(base,actor.owner,config),202)
        if method!="GET":
            reject("route_rejected",404)
        q=parse_qs(parsed.query,keep_blank_values=True)
        if set(q)-{"day","days","profile"} or any(len(v)!=1 for v in q.values()):
            reject("full_health_query_rejected")
        days=q.get("days",["7"])[0]
        profile=q.get("profile",["0"])[0]
        if days not in {"7","30","90"} or profile not in {"0","1"}:
            reject("full_health_query_rejected")
        if profile=="1" and actor.device is None:
            reject("full_health_profile_scope_required",403)
        key=(base,actor.owner)
        with _LOCK:
            snapshot=_CACHE.get(key) if config["oura_bridge"] else None
            job=_JOBS.get(key)
            states=dict(job["states"]) if job else {}
        for lane in ("hc","cuff"):
            if states.get(lane)=="companion_pending":
                states[lane]=vitals_refresh.fallback_state(base,actor.owner,lane) or "deferred"
        result=health_v2_model.project(snapshot,now(),q.get("day",[None])[0],int(days),profile=profile=="1")
        result["refresh"]={"request_id":job["id"] if job else None,"states":states}
        # S26 daily series for every tab (2026-11-22). Isolated: a phone failure never hides Oura.
        try:
            from . import phone_v2
            from datetime import date as _date
            result["phone"]=phone_v2.collect(base,actor.owner,_date.fromisoformat(result["date"]),int(days))
        except Exception:
            result["phone"]={"state":"unavailable","series":{},"sources":[]}
        return reply(result)
    except Refused as error:
        return reply({"error_code":error.code},error.status)
    except (ValueError,TypeError):
        return reply({"error_code":"full_health_query_rejected"},400)
    except Exception:
        return reply({"error_code":"full_health_unavailable"},503)
