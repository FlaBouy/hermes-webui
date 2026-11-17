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
TAILSCALE_SERVE_ACTOR = "tailscale-serve"
PROXY_HEADERS = ("X-Forwarded-For", "Forwarded", "X-Real-IP")
LOCAL_TRUST_ATTRS = (
    "_local_trust_actor",
    "_local_trust_peer",
    "_local_trust_reason",
    "_local_trust_user",
)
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
    if classify_tailscale_serve(handler)["trusted"]:
        return True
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


def _single_header_value(handler, name: str) -> str:
    """Return one non-empty header value; reject duplicates and comma lists."""
    headers = getattr(handler, "headers", None)
    if headers is None:
        return ""
    try:
        values = headers.get_all(name) if hasattr(headers, "get_all") else None
        if values is None:
            value = headers.get(name, "") if hasattr(headers, "get") else ""
            values = [value] if _header_present(handler, name) else []
        if len(values) != 1:
            return ""
        value = str(values[0] or "").strip()
        if not value or "," in value:
            return ""
        return value
    except Exception:
        return ""


def _configured_values(name: str) -> frozenset[str]:
    return frozenset(
        token.strip().lower()
        for token in os.environ.get(name, "").replace(";", ",").split(",")
        if token.strip()
    )


def classify_tailscale_serve(handler) -> dict:
    """Trust identity headers only on the explicitly configured Serve boundary."""
    decision = {
        "trusted": False,
        "actor": None,
        "peer": _peer_address(handler),
        "user": None,
        "reason": "tailscale-serve-disabled",
    }
    if os.environ.get("HERMES_WEBUI_TRUST_TAILSCALE_SERVE", "").strip() != "1":
        return decision
    try:
        socket_peer = _unwrap(ipaddress.ip_address(decision["peer"]))
    except ValueError:
        decision["reason"] = "tailscale-serve-invalid-socket-peer"
        return decision
    if not socket_peer.is_loopback:
        decision["reason"] = "tailscale-serve-nonloopback-backend"
        return decision
    if _header_present(handler, "Forwarded") or _header_present(handler, "X-Real-IP"):
        decision["reason"] = "tailscale-serve-ambiguous-proxy"
        return decision
    host = split_host_port(_single_header_value(handler, "Host"))
    allowed_hosts = _configured_values("HERMES_WEBUI_TAILSCALE_SERVE_HOSTS")
    if not host or host not in allowed_hosts:
        decision["reason"] = "tailscale-serve-host-rejected"
        return decision
    if _single_header_value(handler, "X-Forwarded-Proto").lower() != "https":
        decision["reason"] = "tailscale-serve-not-https"
        return decision
    login = _single_header_value(handler, "Tailscale-User-Login").lower()
    owners = _configured_values("HERMES_WEBUI_TAILSCALE_SERVE_OWNERS")
    if not login or login not in owners:
        decision["reason"] = "tailscale-serve-owner-rejected"
        return decision
    forwarded = _single_header_value(handler, "X-Forwarded-For")
    try:
        client = _unwrap(ipaddress.ip_address(forwarded))
    except ValueError:
        decision["reason"] = "tailscale-serve-client-invalid"
        return decision
    devices = _configured_values("HERMES_WEBUI_TAILSCALE_SERVE_DEVICES")
    if str(client).lower() not in devices:
        decision["reason"] = "tailscale-serve-device-rejected"
        return decision
    decision.update(
        trusted=True,
        actor=TAILSCALE_SERVE_ACTOR,
        peer=str(client),
        user=login,
        reason="tailscale-serve-owner-device",
    )
    return decision


def admit_trusted_local(
    handler,
    *,
    lan_cidrs: str | None = None,
    request_path: str = "",
) -> bool:
    reset_local_trust_request_state(handler)
    serve = classify_tailscale_serve(handler)
    if serve["trusted"]:
        handler._local_trust_actor = serve["actor"]
        handler._local_trust_peer = serve["peer"]
        handler._local_trust_reason = serve["reason"]
        handler._local_trust_user = serve["user"]
        return True
    decision = classify_local_trust(handler, lan_cidrs=lan_cidrs)
    if not decision["trusted"]:
        return False
    if str(request_path or "").startswith("/biggy-workspace") and not _header_present(handler, "Host"):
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
    serve = classify_tailscale_serve(handler)
    if serve["trusted"]:
        return {
            "local_access": True,
            "auth_type": serve["actor"],
            "user": serve["user"],
            "trust_peer": serve["peer"],
            "trust_reason": serve["reason"],
        }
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
    """Return explicit owned sockets. Unset keeps the current single listener."""
    text = os.environ.get("HERMES_WEBUI_BIND_ADDRS", "") if raw is None else raw
    if not str(text or "").strip():
        return (default_host,)
    allowed = frozenset({default_host, *OWNED_INTERFACE_ADDRS})
    found = []
    for token in str(text).replace(";", ",").split(","):
        token = token.strip()
        if not token:
            continue
        if token in REFUSED_BINDS or token not in allowed:
            raise ValueError(f"unsupported WebUI bind address: {token}")
        found.append(token)
    if not found:
        raise ValueError("HERMES_WEBUI_BIND_ADDRS has no usable addresses")
    return tuple(dict.fromkeys(found))


def direct_loopback_webui(url: str) -> bool:
    from urllib.parse import urlparse

    host = (urlparse(str(url or "")).hostname or "").lower()
    return host in DIRECT_LOOPBACK_HOSTS
