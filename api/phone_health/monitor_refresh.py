"""Coalesce authenticated Health-open requests for the one admitted Monitor source."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import threading
import time
import uuid

from .local_monitor import (
    Admission, LocalUnavailable, _private_file, current_admission, digest, dispatch,
)
from .store import Identity, Refused, fields, reject
from .samsung_store import MONITOR_BP_ORIGIN

_WAIT_SECONDS = 240
_COALESCE_SECONDS = 120
_RETIRE_SECONDS = 600
_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="health-monitor-refresh")


@dataclass
class Receipt:
    admission: Admission
    request_id: str
    at: str
    tick: float
    state: str = "local_pending"
    transport: str | None = None
    completed_at: str | None = None

    def summary(self):
        return {"request_id": self.request_id, "requested_at": self.at, "state": self.state,
                "transport": self.transport, "completed_at": self.completed_at}


class Coordinator:
    def __init__(self):
        self.lock = threading.Lock()
        self.active = {}

    def _find(self, key, tick):
        receipt = self.active.get(key)
        if receipt and tick - receipt.tick >= _WAIT_SECONDS and receipt.state in ("local_pending", "companion_pending"):
            receipt.state = "deferred"
        return receipt

    def _prune(self, tick):
        for key, item in list(self.active.items()):
            if tick - item.tick >= _RETIRE_SECONDS:
                del self.active[key]

    def request(self, root, admission, now):
        from .selected_phone import allows
        if not allows(root, admission.who.owner, admission.who.device):
            reject("selected_phone_enrollment_pending", 409)
        key = (root, admission.who.owner)
        tick = time.monotonic()
        with self.lock:
            self._prune(tick)
            previous = self._find(key, tick)
            if (previous and previous.admission == admission and
                    (tick - previous.tick < _COALESCE_SECONDS or
                     previous.state in ("local_pending", "companion_pending"))):
                return {**previous.summary(), "coalesced": True}
            if previous and previous.state == "local_pending":
                reject("monitor_refresh_in_progress", 409)
            if len(self.active) >= 64 and key not in self.active:
                reject("monitor_refresh_capacity", 429)
            receipt = Receipt(admission, str(uuid.uuid4()), now.isoformat(), tick)
            self.active[key] = receipt
            _POOL.submit(self._run, root, key, receipt)
            return {**receipt.summary(), "coalesced": False}

    def _run(self, root, key, receipt):
        with self.lock:
            if self._find(key, time.monotonic()) is not receipt or receipt.state != "local_pending":
                return
        transport = None
        try:
            outcome = dispatch(root, receipt.admission, receipt.request_id)
            state, transport = outcome["state"], outcome["transport"]
        except LocalUnavailable:
            # Recheck before exposing a command through the existing admitted phone status.
            try:
                current = current_admission(root, key[1], datetime.now(timezone.utc))
                state = "companion_pending" if current == receipt.admission else "unavailable"
                if state == "companion_pending":
                    transport = "tailscale_companion"
                    # Wake the companion now through Phantom (2026-11-22) instead of waiting for its next background run.
                    try:
                        from api.phantom_watch import _link
                        _link("POST", "/health/sync", {}, timeout=8)
                    except Exception:
                        pass  # the companion's own background run still answers the request
            except Exception:
                state = "unavailable"
        except Exception:
            state = "unavailable"
        with self.lock:
            if self._find(key, time.monotonic()) is receipt and receipt.state == "local_pending":
                receipt.state, receipt.transport = state, transport
                if state == "accepted":
                    receipt.completed_at = datetime.now(timezone.utc).isoformat()

    def status(self, root, admission):
        with self.lock:
            receipt = self._find((root, admission.who.owner), time.monotonic())
            return receipt.summary() if receipt and receipt.admission == admission else {"state": "idle"}

    def command(self, root, who, epoch, days):
        from .selected_phone import allows
        if not allows(root, who.owner, who.device):
            return None
        with self.lock:
            receipt = self._find((root, who.owner), time.monotonic())
            if (receipt and receipt.state == "companion_pending" and
                    receipt.admission == Admission(who, epoch, days)):
                return receipt.request_id
        return None

    def confirm(self, root, who, body, result, now):
        export = body.get("export", {})
        if not (result.get("accepted") and export.get("origin_package") == MONITOR_BP_ORIGIN and
                export.get("metric") == "blood_pressure" and export.get("complete") is True and
                body.get("retain_unseen") is True):
            return
        with self.lock:
            receipt = self._find((root, who.owner), time.monotonic())
            if (receipt and receipt.state in ("companion_pending", "deferred")
                    and receipt.transport == "tailscale_companion"
                    and body.get("batch_id") == receipt.request_id
                    and receipt.admission == Admission(who, body.get("admission_epoch"), export.get("window_days"))):
                receipt.state = "accepted"
                receipt.completed_at = now.isoformat()


coordinator = Coordinator()


def authorize(handler, base, checked, *, identify=None):
    """A narrow purpose policy can add a refresh trigger to a named display session."""
    from . import _approved_display_alias, _decode, identity
    authenticate = identify or identity
    try:
        actor = authenticate(handler, device_required=True)
        actor.require(True)
    except Refused:
        actor = authenticate(handler, device_required=False)
        actor.require()
        if actor.device is not None:
            reject("monitor_refresh_owner_required", 403)
        from api.auth import get_session_info
        from api.fleet_nats.http import auth_context
        principal, profile, cookie = auth_context(handler)
        session = get_session_info(cookie) if cookie and principal and profile == "biggy" else None
        if not isinstance(session, dict) or _approved_display_alias(session) != actor.owner:
            reject("monitor_refresh_owner_required", 403)
        try:
            policy = _decode(_private_file(base / "monitor-refresh-owner-v1.json", 4096))
        except FileNotFoundError:
            reject("monitor_refresh_owner_required", 403)
        fields(policy, {"schema", "purpose", "owner", "username_sha256", "device", "epoch", "days"})
        if (policy["schema"] != "biggy.monitor-refresh-owner.v1" or
                policy["purpose"] != "existing_monitor_read_only_trigger" or
                policy["owner"] != actor.owner or
                policy["username_sha256"] != digest(session["username"].strip().lower())):
            reject("monitor_refresh_owner_required", 403)
        admission = current_admission(base, actor.owner, checked)
        if (not admission or policy["device"] != admission.who.device or
                policy["epoch"] != admission.epoch or policy["days"] != admission.days):
            from .selected_phone import allows
            if not admission and not allows(base, actor.owner, None):
                reject("selected_phone_enrollment_pending", 409)
            reject("monitor_refresh_admission_unavailable", 403)
        return actor, admission
    admission = current_admission(base, actor.owner, checked)
    if not admission:
        from .selected_phone import allows
        if not allows(base, actor.owner, None):
            reject("selected_phone_enrollment_pending", 409)
        reject("monitor_refresh_admission_unavailable", 403)
    return actor, admission
