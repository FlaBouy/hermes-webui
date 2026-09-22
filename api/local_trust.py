"""Trusted local access for this machine's GUI, voice pedal, and office LAN.

Trust comes from the kernel socket peer plus an explicit network list.
Forwarded, X-Forwarded-For, X-Real-IP, and Host are never identity.
A forwarding header on a loopback connection means a reverse proxy (Tailscale
Serve) or a spoof, so the request stays on the external auth path.
"""

from __future__ import annotations

import ipaddress
import os

LOCAL_ACTOR = "local-socket"
PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP")
LOCAL_TRUST_ATTRS = ("_local_trust_actor", "_local_trust_peer", "_local_trust_reason")
# Smedley en0/en1. Not RFC1918-wide, and not Tailscale CGNAT 100.64.0.0/10.
DEFAULT_LAN_CIDRS = ("192.168.0.0/24",)
OWNED_INTERFACE_ADDRS = ("192.168.0.15", "192.168.0.190")
# DNS-rebinding constraint. Host never grants trust; it only limits anonymous local use.
LOCAL_HOST_ALLOWLIST = frozenset({"localhost", "127.0.0.1", "::1", *OWNED_INTERFACE_ADDRS})
REFUSED_BINDS = frozenset({"0.0.0.0", "::", "*"})
LOOPBACK_NETS = (
    ipaddress.ip_network("127.0.0.0/8"),
    ipaddress.ip_network("::1/128"),
)
DIRECT_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})


def configured_lan_networks(raw: str | None = None) -> tuple:
    text = os.environ.get("HERMES_WEBUI_LOCAL_TRUST_CIDRS", "") if raw is None else raw
    tokens = [token.strip() for token in str(text or "").replace(";", ",").split(",")]
    tokens = [token for token in tokens if token]
    if not tokens:
        tokens = list(DEFAULT_LAN_CIDRS)
    networks = []
    for token in tokens:
        try:
            networks.append(ipaddress.ip_network(token, strict=False))
        except ValueError:
            continue
    return tuple(networks)


def _peer_address(handler) -> str:
    address = getattr(handler, "client_address", None)
    if not address:
        return ""
    try:
        return str(address[0] or "").strip()
    except Exception:
        return ""


def _header_present(handler, name: str) -> bool:
    """True when the header exists, including an empty value. Names are case-insensitive."""
    headers = getattr(handler, "headers", None)
    if headers is None:
        return False
    target = name.lower()
    try:
        keys = headers.keys() if hasattr(headers, "keys") else headers
        return any(str(key).strip().lower() == target for key in keys)
    except Exception:
        return False


def proxy_provenance_present(handler) -> bool:
    return any(_header_present(handler, name) for name in PROXY_HEADERS)


def _unwrap(addr: ipaddress._BaseAddress) -> ipaddress._BaseAddress:
    mapped = getattr(addr, "ipv4_mapped", None)
    return mapped if mapped is not None else addr


def _in_any(addr, networks) -> bool:
    for network in networks:
        try:
            if addr in network:
                return True
        except TypeError:
            continue
    return False


def classify_local_trust(handler, *, lan_cidrs: str | None = None) -> dict:
    """Decide local trust. Header values are not read."""
    raw = _peer_address(handler)
    decision = {
        "trusted": False,
        "actor": None,
        "peer": raw,
        "reason": "no-peer",
    }
    if not raw:
        return decision
    try:
        addr = _unwrap(ipaddress.ip_address(raw))
    except ValueError:
        decision["reason"] = "malformed-peer"
        return decision
    decision["peer"] = str(addr)
    if proxy_provenance_present(handler):
        decision["reason"] = "proxy-or-spoofed-forwarding"
        return decision
    if addr.is_loopback or _in_any(addr, LOOPBACK_NETS):
        decision.update(trusted=True, actor=LOCAL_ACTOR, reason="loopback")
        return decision
    if _in_any(addr, configured_lan_networks(lan_cidrs)):
        decision.update(trusted=True, actor=LOCAL_ACTOR, reason="configured-lan")
        return decision
    decision["reason"] = "peer-outside-trust"
    return decision


def reset_local_trust_request_state(handler) -> None:
    """Drop actor attributes. Handlers are reused across keep-alive requests."""
    for name in LOCAL_TRUST_ATTRS:
        try:
            delattr(handler, name)
        except AttributeError:
            pass


def split_host_port(value: str) -> str:
    text = str(value or "").strip().lower()
    if not text:
        return ""
    if text.startswith("["):
        end = text.find("]")
        return text[1:end] if end != -1 else ""
    if text.count(":") == 1:
        host, port = text.rsplit(":", 1)
        if port.isdigit():
            return host
    return text


def host_allowed_for_anonymous_local(host_header: str) -> bool:
    return split_host_port(host_header) in LOCAL_HOST_ALLOWLIST


def anonymous_local_browser_allowed(handler) -> bool:
    """Socket is trusted and Host is on the rebinding allowlist. Call after origin checks."""
    decision = classify_local_trust(handler)
    if not decision["trusted"]:
        return False
    if not _header_present(handler, "Host"):
        return False
    return host_allowed_for_anonymous_local(
        _header_value(handler, "Host")
    )


def _header_value(handler, name: str) -> str:
    headers = getattr(handler, "headers", None)
    if headers is None or not hasattr(headers, "get"):
        return ""
    try:
        return str(headers.get(name, "") or "")
    except Exception:
        return ""


def admit_trusted_local(handler, *, lan_cidrs: str | None = None) -> bool:
    reset_local_trust_request_state(handler)
    decision = classify_local_trust(handler, lan_cidrs=lan_cidrs)
    if not decision["trusted"]:
        return False
    if _header_present(handler, "Host") and not host_allowed_for_anonymous_local(
        _header_value(handler, "Host")
    ):
        return False
    handler._local_trust_actor = decision["actor"]
    handler._local_trust_peer = decision["peer"]
    handler._local_trust_reason = decision["reason"]
    return True


def local_access_view(handler) -> dict:
    """Status fields for this request. A proxied or rebound host is not logged in."""
    decision = classify_local_trust(handler)
    host_ok = _header_present(handler, "Host") and host_allowed_for_anonymous_local(
        _header_value(handler, "Host")
    )
    if not decision["trusted"] or not host_ok:
        return {"local_access": False}
    return {
        "local_access": True,
        "auth_type": LOCAL_ACTOR,
        "user": LOCAL_ACTOR,
        "trust_peer": decision["peer"],
        "trust_reason": decision["reason"],
    }


def configured_bind_addresses(default_host: str, raw: str | None = None) -> tuple[str, ...]:
    """Explicit sockets only. 0.0.0.0 and :: are refused. Unset keeps the current host."""
    text = os.environ.get("HERMES_WEBUI_BIND_ADDRS", "") if raw is None else raw
    if not str(text or "").strip():
        return (default_host,)
    found = []
    for token in str(text).replace(";", ",").split(","):
        token = token.strip()
        if not token or token in REFUSED_BINDS:
            continue
        found.append(token)
    if not found:
        return (default_host,)
    return tuple(dict.fromkeys(found))


def direct_loopback_webui(url: str) -> bool:
    from urllib.parse import urlparse

    host = (urlparse(str(url or "")).hostname or "").lower()
    return host in DIRECT_LOOPBACK_HOSTS
