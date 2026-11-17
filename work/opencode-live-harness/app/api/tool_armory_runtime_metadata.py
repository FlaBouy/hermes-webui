"""Passive profile-bound metadata snapshot for the existing reserved Core read.

Caller must invoke only after retained SOURCE_REQUESTED and durable reservation.
No config/credential reads, registry probes, server starts, imports of tool code,
HTTP, profile switching, execution or source-authority construction occur here.
Unassociated global MCP status is deliberately unavailable, not empty success.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from api.tool_armory import CatalogBinding, describe_capability, snapshot_from_existing_metadata, trusted_core_projection


@dataclass(frozen=True)
class PassiveMetadataReaders:
    profile_home_for: Callable
    active_profile_home: Callable
    installed_extensions: Callable | None = None
    profile_mcp_inventory: Callable | None = None
    clock: Callable = lambda: datetime.now(timezone.utc)


def _existing_readers():
    # Imports only existing passive status/profile functions; never change profile.
    from api.profiles import get_hermes_home_for_profile, get_active_hermes_home
    from api.extensions import get_extension_status
    return PassiveMetadataReaders(get_hermes_home_for_profile, get_active_hermes_home,
                                  installed_extensions=get_extension_status)


def snapshot_existing_catalog_metadata(*, profile, session_id, admitted_core_capabilities,
                                       profile_home=None, readers=None):
    """Return source V2 snapshot, never a Core grant or a connected-tool claim.

    ``readers`` is server-owned dependency injection, never a request field.
    A supplied MCP reader must return an exact profile+profile_home association
    alongside already-known servers/tools payloads. Global get_mcp_status() does
    not provide that proof, so the default never calls it. Installed extensions
    describe global installed applications, not per-profile tool connections.
    """
    describe_capability(CatalogBinding(profile, session_id, True))
    admitted = copy.deepcopy(admitted_core_capabilities)
    trusted_core_projection(admitted, profile=profile, session_id=session_id)
    readers = readers or _existing_readers()
    if not isinstance(readers, PassiveMetadataReaders):
        raise ValueError('armory_metadata_readers_invalid')
    expected = Path(readers.profile_home_for(profile))
    bound = expected if profile_home is None else Path(profile_home)
    if not expected.is_absolute() or not bound.is_absolute() or bound.resolve() != expected.resolve():
        raise ValueError('armory_metadata_profile_home_mismatch')

    def guard():
        actual = Path(readers.active_profile_home())
        resolved = Path(readers.profile_home_for(profile))
        if (not actual.is_absolute() or actual.resolve() != expected.resolve()
                or resolved.resolve() != expected.resolve()):
            raise ValueError('armory_metadata_active_profile_mismatch')

    guard()
    servers = tools = extensions = None
    if readers.profile_mcp_inventory is not None:
        try:
            envelope = readers.profile_mcp_inventory(profile=profile, profile_home=bound)
        except (OSError, TimeoutError):
            envelope = None
        guard()
        if envelope is not None:
            if (not isinstance(envelope, dict)
                    or set(envelope) != {'profile', 'profile_home', 'servers_payload', 'tools_payload'}
                    or envelope['profile'] != profile
                    or not isinstance(envelope['profile_home'], (str, Path))
                    or not Path(envelope['profile_home']).is_absolute()
                    or Path(envelope['profile_home']).resolve() != expected.resolve()):
                raise ValueError('armory_metadata_runtime_association_mismatch')
            servers, tools = copy.deepcopy((envelope['servers_payload'], envelope['tools_payload']))
    if readers.installed_extensions is not None:
        try:
            extensions = readers.installed_extensions()
        except (OSError, TimeoutError):
            extensions = None
        guard()
    observed = readers.clock()
    if not isinstance(observed, datetime) or observed.utcoffset() is None:
        raise ValueError('armory_metadata_clock_unqualified')
    guard()
    return snapshot_from_existing_metadata(profile=profile, session_id=session_id,
        observed_at=observed.astimezone(timezone.utc).isoformat(), servers_payload=servers,
        tools_payload=tools, extensions_payload=extensions, core_capabilities=admitted)
