"""Existing auth + deny-by-default server-designated owner; never body identity."""

import copy, json, time
from pathlib import Path


def qualify_owner_info(info, binding):
    if (
        not isinstance(info, dict)
        or not isinstance(binding, dict)
        or set(binding)
        != {"actor_id", "auth_type", "username", "bound_profile", "qualified"}
        or binding["qualified"] is not True
        or binding["auth_type"] != "trusted"
        or binding["bound_profile"] != "biggy"
        or not isinstance(binding["actor_id"], str)
        or not binding["actor_id"]
        or any(
            info.get(k) != binding[k]
            for k in ["auth_type", "username", "bound_profile"]
        )
        or type(info.get("expiry")) not in (int, float)
        or info["expiry"] <= time.time()
    ):
        raise PermissionError("authenticated_designated_owner_unavailable")
    return {
        k: copy.deepcopy(info[k])
        for k in ["auth_type", "username", "bound_profile", "expiry"]
    } | {"_server_owner_binding": copy.deepcopy(binding)}


def authenticated_owner(handler, profile_home):
    from api.auth import (
        ensure_trusted_auth_session,
        trusted_session_allows_active_profile,
    )

    info = ensure_trusted_auth_session(handler)
    if not trusted_session_allows_active_profile(info):
        raise PermissionError("owner_profile_mismatch")
    # Same exact owner-binding schema as existing assignment; no browser override.
    # This registration is deliberately absent/default-unqualified until Root binds
    # an existing server-qualified owner identity. It creates no credentials.
    p = Path(profile_home) / "webui-state" / "owner-binding.json"
    if not p.is_file() or p.is_symlink():
        raise PermissionError("server_owner_binding_missing")
    from api.rea_targets import read_bound_file

    binding = json.loads(read_bound_file(p, Path(profile_home) / "webui-state", 16384))
    return qualify_owner_info(info, binding)
