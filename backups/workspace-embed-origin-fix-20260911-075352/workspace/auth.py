"""Local development credential checks — no hardcoded accepted secret."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import os
import re
import secrets
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


class AuthConfigError(RuntimeError):
    pass


_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_TRUTHY_OPT_IN = frozenset({"1", "true", "yes", "on"})
_LOCAL_RUNTIME_ALIASES = frozenset({"", "local", "development", "dev"})
_PACKAGED_RUNTIME_ALIASES = frozenset({"packaged", "deployment", "deploy", "production", "prod"})
_LOCAL_DEFAULT_RELEASE_ID = "local-dev"
_RELEASE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._+-]{2,127}$")
_PLACEHOLDER_RELEASE_IDS = frozenset(
    {
        "local-dev",
        "replace-with-release-id",
        "changeme",
        "latest",
        "todo",
        "dev",
        "development",
        "test",
        "example",
    }
)
_CREDENTIAL_PLACEHOLDERS = frozenset(
    {"replace-with-a-long-random-secret", "changeme", "secret", "password"}
)
SESSION_COOKIE_NAME = "biggy_owner_session"
_DEFAULT_SESSION_TTL_SECONDS = 12 * 60 * 60
_MAX_SESSION_TTL_SECONDS = 7 * 24 * 60 * 60
_SCRYPT_N = 2**14
_SCRYPT_R = 8
_SCRYPT_P = 1
_SCRYPT_DKLEN = 32
# Exact contract networks only. Do not use IPv4Address.is_private — on CPython it
# also treats documentation/reserved ranges (e.g. 192.0.2.0/24, 240.0.0.0/4) as private.
_ALLOWED_PRIVATE_BIND_NETWORKS = (
    ipaddress.ip_network("10.0.0.0/8"),
    ipaddress.ip_network("172.16.0.0/12"),
    ipaddress.ip_network("192.168.0.0/16"),
    ipaddress.ip_network("100.64.0.0/10"),  # Tailscale CGNAT
)


def _validate_credential_value(value: str) -> str:
    if not value:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_DEV_CREDENTIAL must be set to a non-empty local development secret"
        )
    if value in _CREDENTIAL_PLACEHOLDERS:
        raise AuthConfigError("BIGGY_WORKSPACE_DEV_CREDENTIAL must not use the example placeholder")
    if len(value) < 16:
        raise AuthConfigError("BIGGY_WORKSPACE_DEV_CREDENTIAL must be at least 16 characters")
    return value


def load_credential(environ: dict[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    file_path = str(env.get("BIGGY_WORKSPACE_DEV_CREDENTIAL_FILE", "")).strip()
    if file_path:
        path = Path(file_path)
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise AuthConfigError(
                "BIGGY_WORKSPACE_DEV_CREDENTIAL_FILE could not be read"
            ) from exc
        return _validate_credential_value(value)
    value = env.get("BIGGY_WORKSPACE_DEV_CREDENTIAL", "").strip()
    return _validate_credential_value(value)


def validate_owner_password_value(value: str) -> str:
    if not value or not isinstance(value, str):
        raise AuthConfigError("owner password must be a non-empty secret")
    if value in _CREDENTIAL_PLACEHOLDERS:
        raise AuthConfigError("owner password must not use the example placeholder")
    if len(value) < 16:
        raise AuthConfigError("owner password must be at least 16 characters")
    return value


def load_owner_credential(environ: dict[str, str] | None = None) -> str | None:
    env = environ if environ is not None else os.environ
    file_path = str(env.get("BIGGY_WORKSPACE_OWNER_CREDENTIAL_FILE", "")).strip()
    if file_path:
        path = Path(file_path)
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise AuthConfigError(
                "BIGGY_WORKSPACE_OWNER_CREDENTIAL_FILE could not be read"
            ) from exc
        return validate_owner_password_value(value)
    raw = str(env.get("BIGGY_WORKSPACE_OWNER_CREDENTIAL", "")).strip()
    if not raw:
        return None
    return validate_owner_password_value(raw)


def load_session_ttl_seconds(environ: dict[str, str] | None = None) -> int:
    env = environ if environ is not None else os.environ
    raw = str(env.get("BIGGY_WORKSPACE_SESSION_TTL_SECONDS", "")).strip()
    if not raw:
        return _DEFAULT_SESSION_TTL_SECONDS
    try:
        ttl = int(raw)
    except ValueError as exc:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_SESSION_TTL_SECONDS must be an integer"
        ) from exc
    if ttl < 1 or ttl > _MAX_SESSION_TTL_SECONDS:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_SESSION_TTL_SECONDS must be between 1 and 604800"
        )
    return ttl


def hash_owner_password(password: str) -> dict[str, Any]:
    validated = validate_owner_password_value(password)
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        validated.encode("utf-8"),
        salt=salt,
        n=_SCRYPT_N,
        r=_SCRYPT_R,
        p=_SCRYPT_P,
        dklen=_SCRYPT_DKLEN,
    )
    return {
        "kdf": "scrypt",
        "n": _SCRYPT_N,
        "r": _SCRYPT_R,
        "p": _SCRYPT_P,
        "salt": salt.hex(),
        "hash": digest.hex(),
    }


def verify_owner_password(password: str, record: dict[str, Any]) -> bool:
    if not password or not isinstance(password, str) or not isinstance(record, dict):
        return False
    try:
        salt = bytes.fromhex(str(record["salt"]))
        expected = bytes.fromhex(str(record["hash"]))
        n = int(record.get("n", _SCRYPT_N))
        r = int(record.get("r", _SCRYPT_R))
        p = int(record.get("p", _SCRYPT_P))
    except (KeyError, TypeError, ValueError):
        return False
    if n < 2 or r < 1 or p < 1 or not expected:
        return False
    digest = hashlib.scrypt(
        password.encode("utf-8"),
        salt=salt,
        n=n,
        r=r,
        p=p,
        dklen=len(expected),
    )
    return hmac.compare_digest(digest, expected)


def hash_session_token(token: str) -> str:
    return hashlib.sha256(token.encode("ascii")).hexdigest()


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def extract_session_token(headers: Any) -> str | None:
    raw = headers.get("Cookie") if hasattr(headers, "get") else None
    if not raw or not isinstance(raw, str):
        return None
    jar = SimpleCookie()
    try:
        jar.load(raw)
    except (TypeError, ValueError):
        return None
    morsel = jar.get(SESSION_COOKIE_NAME)
    if morsel is None:
        return None
    token = str(morsel.value or "").strip()
    return token or None


def format_session_cookie(
    token: str | None,
    *,
    max_age: int,
    secure: bool,
    clear: bool = False,
) -> str:
    if clear or not token:
        parts = [f"{SESSION_COOKIE_NAME}=", "Path=/", "Max-Age=0", "HttpOnly", "SameSite=Strict"]
    else:
        parts = [
            f"{SESSION_COOKIE_NAME}={token}",
            "Path=/",
            f"Max-Age={int(max_age)}",
            "HttpOnly",
            "SameSite=Strict",
        ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def load_runtime_mode(environ: dict[str, str] | None = None) -> str:
    env = environ if environ is not None else os.environ
    raw = str(env.get("BIGGY_WORKSPACE_RUNTIME_MODE", "local")).strip().lower()
    if raw in _LOCAL_RUNTIME_ALIASES:
        return "local"
    if raw in _PACKAGED_RUNTIME_ALIASES:
        return "packaged"
    raise AuthConfigError(
        "BIGGY_WORKSPACE_RUNTIME_MODE must be local or packaged/deployment"
    )


# Workspace display identity is separate from per-record provenance (synthetic /
# mobile_capture). Packaged/private POC is not a global DEMO/synthetic claim.
_WORKSPACE_IDENTITIES: dict[str, dict[str, str]] = {
    "local_development": {
        "mode": "local_development",
        "label": "LOCAL DEVELOPMENT · SYNTHETIC DATA",
    },
    "private_poc": {
        "mode": "private_poc",
        "label": "PRIVATE POC · PLATO · OWNER WORKSPACE",
    },
}
_WORKSPACE_IDENTITY_ALIASES = {
    "local": "local_development",
    "local_dev": "local_development",
    "local_development": "local_development",
    "private": "private_poc",
    "private_poc": "private_poc",
    "poc": "private_poc",
}


def load_workspace_identity(
    environ: dict[str, str] | None = None,
    *,
    runtime_mode: str | None = None,
) -> dict[str, str]:
    """Resolve stable workspace mode/label for planner, today, and health.

    Defaults: local runtime → local_development; packaged/deployment → private_poc.
    Optional BIGGY_WORKSPACE_IDENTITY may select an allowlisted profile only.
    """
    env = environ if environ is not None else os.environ
    runtime = runtime_mode if runtime_mode is not None else load_runtime_mode(env)
    raw = str(env.get("BIGGY_WORKSPACE_IDENTITY", "")).strip().lower()
    if raw:
        key = _WORKSPACE_IDENTITY_ALIASES.get(raw)
        if key is None:
            raise AuthConfigError(
                "BIGGY_WORKSPACE_IDENTITY must be local_development or private_poc"
            )
        return dict(_WORKSPACE_IDENTITIES[key])
    if runtime == "packaged":
        return dict(_WORKSPACE_IDENTITIES["private_poc"])
    return dict(_WORKSPACE_IDENTITIES["local_development"])


def load_release_identity(
    environ: dict[str, str] | None = None,
    *,
    mode: str | None = None,
) -> str:
    env = environ if environ is not None else os.environ
    runtime = mode if mode is not None else load_runtime_mode(env)
    raw = str(env.get("BIGGY_WORKSPACE_RELEASE_ID", "")).strip()
    if runtime == "local":
        if not raw:
            return _LOCAL_DEFAULT_RELEASE_ID
        if not _RELEASE_ID_RE.fullmatch(raw):
            raise AuthConfigError(
                "BIGGY_WORKSPACE_RELEASE_ID must be 3–128 chars of "
                "[A-Za-z0-9._+-] starting with alphanumeric"
            )
        return raw
    if not raw:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_RELEASE_ID must be set in packaged/deployment mode"
        )
    if raw.lower() in _PLACEHOLDER_RELEASE_IDS:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_RELEASE_ID must not use a placeholder or local-dev default "
            "in packaged/deployment mode"
        )
    if not _RELEASE_ID_RE.fullmatch(raw):
        raise AuthConfigError(
            "BIGGY_WORKSPACE_RELEASE_ID must be 3–128 chars of "
            "[A-Za-z0-9._+-] starting with alphanumeric"
        )
    return raw


def credential_matches(provided: str | None, expected: str) -> bool:
    if not provided or not isinstance(provided, str):
        return False
    return hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8"))


def extract_bearer(headers: Any) -> str | None:
    auth = headers.get("Authorization") if hasattr(headers, "get") else None
    if not auth or not isinstance(auth, str):
        return None
    parts = auth.split(" ", 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def private_bind_opt_in_enabled(environ: dict[str, str] | None = None) -> bool:
    env = environ if environ is not None else os.environ
    raw = str(env.get("BIGGY_WORKSPACE_ALLOW_PRIVATE_BIND", "")).strip().lower()
    return raw in _TRUTHY_OPT_IN


def is_loopback_bind_host(host: str) -> bool:
    return host in _LOOPBACK_HOSTS


def is_allowed_private_bind_host(host: str) -> bool:
    """True for a single address in RFC1918 or Tailscale CGNAT (100.64.0.0/10)."""
    if not host or host in {"*", "0.0.0.0", "::"}:
        return False
    try:
        addr = ipaddress.ip_address(host)
    except ValueError:
        return False
    if not isinstance(addr, ipaddress.IPv4Address):
        return False
    return any(addr in network for network in _ALLOWED_PRIVATE_BIND_NETWORKS)


def validate_external_origin(value: str) -> str:
    """Accept one exact https://host[:port] origin (no path/query/fragment/userinfo)."""
    raw = value.strip()
    parsed = urlparse(raw)
    if parsed.scheme != "https":
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must be an https:// origin "
            "(exact host[:port], no path/query/fragment/userinfo)"
        )
    if parsed.username is not None or parsed.password is not None:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must not include userinfo"
        )
    if parsed.path not in {"",}:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must not include a path "
            "(use https://host or https://host:port only)"
        )
    if parsed.params or parsed.query or parsed.fragment:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must not include query or fragment"
        )
    if not parsed.hostname or not parsed.netloc:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must include a non-empty host"
        )
    canonical = f"https://{parsed.netloc}"
    if raw != canonical:
        raise AuthConfigError(
            "BIGGY_WORKSPACE_EXTERNAL_ORIGIN must be an exact https://host[:port] origin"
        )
    return canonical


def load_external_origin(environ: dict[str, str] | None = None) -> str | None:
    env = environ if environ is not None else os.environ
    raw = str(env.get("BIGGY_WORKSPACE_EXTERNAL_ORIGIN", "")).strip()
    if not raw:
        return None
    return validate_external_origin(raw)


def load_hermes_bridge_secret(environ: dict[str, str] | None = None) -> str | None:
    """Optional shared secret for Hermes GUI → Workspace session mint (S2S only).

    Distinct from owner password and from BIGGY_WORKSPACE_DEV_CREDENTIAL so a
    browser or automation bearer cannot mint owner sessions. Unset = bridge off.
    """
    env = environ if environ is not None else os.environ
    file_path = str(env.get("BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET_FILE", "")).strip()
    if file_path:
        path = Path(file_path)
        try:
            value = path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise AuthConfigError(
                "BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET_FILE could not be read"
            ) from exc
        return _validate_credential_value(value)
    raw = str(env.get("BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET", "")).strip()
    if not raw:
        return None
    return _validate_credential_value(raw)


def load_hermes_embed_origins(environ: dict[str, str] | None = None) -> frozenset[str]:
    """Exact https:// Hermes GUI origins allowed for embedded Workspace mutations."""
    env = environ if environ is not None else os.environ
    raw = str(env.get("BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS", "")).strip()
    if not raw:
        return frozenset()
    origins: set[str] = set()
    for part in raw.split(","):
        item = part.strip()
        if not item:
            continue
        origins.add(validate_external_origin(item))
    return frozenset(origins)


def validate_bind_host(host: str, *, allow_private_bind: bool) -> str:
    """Accept loopback by default; private RFC1918/Tailscale only with explicit opt-in."""
    if is_loopback_bind_host(host):
        return host
    if host == "::1":
        raise AuthConfigError(
            "Local foundation may only bind IPv4 loopback (127.0.0.1 / localhost) by default; "
            "::1 is not supported in this prototype"
        )
    if not allow_private_bind:
        raise AuthConfigError(
            "Local foundation defaults to IPv4 loopback (127.0.0.1 / localhost); "
            "set BIGGY_WORKSPACE_ALLOW_PRIVATE_BIND=1 to opt in to a specific private bind address"
        )
    if is_allowed_private_bind_host(host):
        return host
    raise AuthConfigError(
        "Private bind opt-in permits only a specific RFC1918 or Tailscale 100.64.0.0/10 address; "
        "wildcard and public binds remain refused"
    )


def origin_allowed(
    headers: Any,
    *,
    host: str,
    port: int,
    external_origin: str | None = None,
    extra_origins: frozenset[str] | set[str] | None = None,
) -> bool:
    """Require Origin/Referer to match loopback/private HTTP origins and optional exact HTTPS origins.

    Does not read Host or X-Forwarded-* headers.
    """
    allowed = {
        f"http://{host}:{port}",
        f"http://127.0.0.1:{port}",
        f"http://localhost:{port}",
    }
    if external_origin:
        allowed.add(external_origin)
    if extra_origins:
        allowed.update(extra_origins)
    origin = headers.get("Origin") if hasattr(headers, "get") else None
    if origin:
        return origin.rstrip("/") in allowed
    referer = headers.get("Referer") if hasattr(headers, "get") else None
    if not referer or not isinstance(referer, str):
        return False
    for base in allowed:
        if referer == base or referer.startswith(base + "/"):
            return True
    return False
