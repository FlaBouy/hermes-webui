"""Deferred ORIGINAL registry search and exact retained selection. No top-level IO.

All callbacks are server-owned dependencies, never HTTP request fields. Existing
native journal owns durable record_source_read reservation before this source.
"""

from __future__ import annotations
import copy
from datetime import datetime, timezone
import json
from pathlib import Path
import threading
import urllib.error
import urllib.parse
import urllib.request
from api import original_v8_registry_contract as wire

LOCK = threading.RLock()


class RegistryUnavailable(ValueError):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def build_public_opener():
    # No ambient proxies, cookies, auth handlers or alternate-origin redirect.
    return urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())


class PublicRegistryTransport:
    def __init__(self, *, opener_factory=build_public_opener):
        self.opener_factory = opener_factory
        self.used = False

    def get(self, query, limit, *, verify_before_open):
        wire.selection(
            {
                "namespace": wire.NAMESPACE,
                "operation": "search",
                "query": query,
                "limit": limit,
            }
        )
        if self.used:
            raise RegistryUnavailable("registry_transport_already_attempted")
        self.used = True
        url = (
            wire.REGISTRY_ENDPOINT
            + "?"
            + urllib.parse.urlencode({"search": query, "limit": limit})
        )
        request = urllib.request.Request(
            url,
            headers={
                "accept": "application/json",
                "user-agent": "jarvis-brain-studio/1.0",
            },
            method="GET",
        )
        try:
            opener = self.opener_factory()
            if not callable(verify_before_open) or verify_before_open() is not True:
                raise RegistryUnavailable("registry_retained_grant_unavailable")
            with opener.open(request, timeout=10) as response:
                if response.status != 200 or response.geturl() != url:
                    raise RegistryUnavailable("registry_query_failed")
                raw = response.read(262145)
                if len(raw) > 262144:
                    raise RegistryUnavailable("registry_response_limit")
        except RegistryUnavailable:
            raise
        except Exception:
            raise RegistryUnavailable("registry_query_failed") from None
        try:
            value = json.loads(raw)
            if type(value) is not dict or type(value.get("servers")) is not list:
                raise ValueError()
            if len(value["servers"]) > 8:
                raise RegistryUnavailable("registry_response_limit")
            for row in value["servers"]:
                if type(row) is not dict:
                    raise ValueError()
                server = row.get("server") if type(row.get("server")) is dict else row
                if (
                    type(server.get("name")) is not str
                    or type(server.get("description", "")) is not str
                ):
                    raise ValueError()
                for key in ("remotes", "packages"):
                    if type(server.get(key, [])) is not list or any(
                        type(item) is not dict for item in server.get(key, [])
                    ):
                        raise ValueError()
            return value
        except RegistryUnavailable:
            raise
        except Exception:
            raise RegistryUnavailable("registry_response_invalid") from None


def invoke_original_search(module, query, *, transport, verify_before_open):
    """Same original search_registry function, isolated LAST_SEARCH; no handle/init."""
    with LOCK:
        previous = {k: getattr(module, k) for k in ("http_json", "LAST_SEARCH")}
        expected = (
            wire.REGISTRY_ENDPOINT
            + "?"
            + urllib.parse.urlencode({"search": query, "limit": 8})
        )

        def http(url, data=None, headers=None, method=None, timeout=20):
            if (
                url != expected
                or data is not None
                or headers is not None
                or method not in (None, "GET")
            ):
                raise RegistryUnavailable("registry_transport_contract")
            return (
                200,
                transport.get(query, 8, verify_before_open=verify_before_open),
                {},
            )

        try:
            module.http_json = http
            module.LAST_SEARCH = []
            values, error = module.search_registry(query, limit=8)
            if error or type(values) is not list or len(values) > 8:
                raise RegistryUnavailable("registry_response_invalid")
            for value in values:
                wire.candidate(value)
            if module.LAST_SEARCH != values:
                raise RegistryUnavailable("registry_original_projection_changed")
            return copy.deepcopy(values)
        except RegistryUnavailable:
            raise
        except Exception:
            raise RegistryUnavailable("registry_response_invalid") from None
        finally:
            for name, value in previous.items():
                setattr(module, name, value)


def default_loader(profile_home):
    from api.original_v8_directory import load_original_module

    return load_original_module(profile_home=profile_home)


def default_profile_guard(profile, profile_home):
    from api.profiles import get_active_hermes_home, get_hermes_home_for_profile

    expected = Path(profile_home)
    if (
        not expected.is_absolute()
        or expected.resolve(strict=True) != expected
        or Path(get_active_hermes_home()).resolve(strict=True) != expected
        or Path(get_hermes_home_for_profile(profile)).resolve(strict=True) != expected
    ):
        raise RegistryUnavailable("registry_profile_binding_changed")


def load_verified_registry_search(*, profile, session_id, request_id, state_dir):
    """Concrete read of existing saved Core phases; no HTTP or alternate cache."""
    from api.core_disposition_journal import get_scoped_core_phase
    from api.core_source_contract import packet_from_core_receipt

    scope = profile + ":" + session_id
    phases = {
        phase: get_scoped_core_phase(
            request_id, conversation_scope=scope, phase=phase, state_dir=state_dir
        )
        for phase in ("disposition", "source_result", "final_disposition")
    }
    if any(
        type(v) is not dict or type(v.get("receipt")) is not dict
        for v in phases.values()
    ):
        raise RegistryUnavailable("registry_retained_result_unavailable")
    d = phases["disposition"]["receipt"]
    e = phases["source_result"]["receipt"]
    f = phases["final_disposition"]["receipt"]
    if (
        d.get("status") != "SOURCE_REQUESTED"
        or e.get("status") != "EVIDENCE_READY"
        or f.get("status") != "COMPLETED"
        or f.get("final_answer") is not True
        or f.get("answer_scope") != wire.SCOPE
        or any(
            v.get("request_id") != request_id or v.get("session_id") != session_id
            for v in (d, e, f)
        )
    ):
        raise RegistryUnavailable("registry_retained_result_unavailable")
    request = d.get("source_request")
    caps = d.get("source_capabilities")
    if (
        type(request) is not dict
        or request.get("operation") != "search"
        or request.get("profile") != profile
    ):
        raise RegistryUnavailable("registry_retained_result_unavailable")
    payload = phases["source_result"].get("phase_payload")
    packet = packet_from_core_receipt(payload)
    wire.validate_packet(packet, request, caps)
    if (
        f.get("source_packet_hash") != payload["source_packet_hash"]
        or e.get("source_packet_hash") != payload["source_packet_hash"]
        or any(v.get("operation_id") != d.get("operation_id") for v in (e, f))
    ):
        raise RegistryUnavailable("registry_retained_result_unavailable")
    # Existing get_scoped_core_phase validates real saved admission/native/child/
    # phase identities under its shared lock. No self-consistent browser proof.
    return {"request": request, "packet": packet, "capabilities": caps}


class OriginalRegistrySource:
    def __init__(
        self,
        profile,
        sid,
        *,
        profile_home,
        state_dir,
        loader=default_loader,
        profile_guard=default_profile_guard,
        transport_factory=PublicRegistryTransport,
        retained_loader=load_verified_registry_search,
        clock=None,
    ):
        self.profile = profile
        self.sid = sid
        self.capability = wire.capability(profile, sid)
        self.profile_home = Path(profile_home)
        self.state_dir = Path(state_dir)
        self.loader = loader
        self.profile_guard = profile_guard
        self.transport_factory = transport_factory
        self.retained_loader = retained_loader
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.attempts = set()

    def read(
        self, request, *, admitted_capabilities, read_reservation, verify_retained
    ):
        req = copy.deepcopy(request)
        caps = copy.deepcopy(admitted_capabilities)
        expected_cap = wire.capability(self.profile, self.sid)
        selector = {
            k: v
            for k, v in req.items()
            if k not in ("profile", "session_id", "request_id", "operation_id")
        }
        if (
            wire.canonical(caps) != wire.canonical([expected_cap])
            or req
            != wire.request(
                selector,
                **{
                    k: req[k]
                    for k in ("profile", "session_id", "request_id", "operation_id")
                },
            )
            or req["profile"] != self.profile
            or req["session_id"] != self.sid
            or type(read_reservation) is not dict
            or set(read_reservation) != {"attempt_id", "identity_hash"}
            or not wire.text(read_reservation["attempt_id"], 128)
            or not wire.sha(read_reservation["identity_hash"])
            or not callable(verify_retained)
        ):
            raise ValueError("registry_read_binding")

        def guard():
            if verify_retained(req, caps, read_reservation) is not True:
                raise ValueError("registry_retained_grant_unavailable")
            self.profile_guard(self.profile, self.profile_home)
            return True

        guard()
        # Extra per-instance fence is not a new queue; existing native durable
        # reservation prevents a reconstructed source from repeating an attempt.
        identity = (req["request_id"], req["operation_id"])
        with LOCK:
            if identity in self.attempts:
                raise RegistryUnavailable("registry_read_already_attempted")
            self.attempts.add(identity)
        values = []
        gaps = []
        if selector["operation"] == "search":
            try:
                module = self.loader(self.profile_home)
                guard()  # before factory/HTTP, after potentially slow module loading
                transport = self.transport_factory()
                # Final permission check belongs immediately before original call.
                guard()
                values = invoke_original_search(
                    module,
                    selector["query"],
                    transport=transport,
                    verify_before_open=guard,
                )
            except RegistryUnavailable as exc:
                gaps = [str(exc) if str(exc) in wire.GAPS else "registry_query_failed"]
            except Exception:
                gaps = ["registry_query_failed"]
        else:
            try:
                retained = self.retained_loader(
                    profile=self.profile,
                    session_id=self.sid,
                    request_id=selector["search_request_id"],
                    state_dir=self.state_dir,
                )
                original = retained["packet"]
                stamp = datetime.fromisoformat(original["source_observed_at"])
                age = (self.clock() - stamp).total_seconds()
                if not 0 <= age <= 600:
                    raise RegistryUnavailable("registry_retained_result_unavailable")
                value = wire.selected_candidate(
                    original,
                    selector,
                    retained_search_request=retained["request"],
                    admitted_capabilities=retained["capabilities"],
                    profile=self.profile,
                    session_id=self.sid,
                )
                values = [value]
            except Exception:
                gaps = ["registry_retained_result_unavailable"]
        guard()
        packet = wire.packet(
            req, values, observed_at=self.clock().isoformat(), gaps=gaps
        )
        return wire.validate_packet(packet, req, caps)
