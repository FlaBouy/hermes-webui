"""Supported finite backend read bindings, staged apart from broker activation.

This adapter does not declare those services NATS listeners. Their owners must
qualify an existing subject/ACL and attach the backend bridge before activation.
Session-dependent tools deliberately have no generic read shortcut.
"""
import asyncio
import hashlib
import time

from .journal import canonical

READ_PATHS = {
    'fleet': '/api/biggy/fleet/status',
    'agent_operations': '/api/biggy/agent-operations/snapshot',
    'armory': '/api/biggy/coordinator-armory/overview',
    'smedley_review': '/api/biggy/projects/reviews',
    'media': '/biggy-media/api/snapshot',
}


class ExistingBackendReads:
    def __init__(self, authenticated_get, *, principal, enabled_roles=()):
        if not callable(authenticated_get) or not principal or set(enabled_roles)-READ_PATHS.keys():
            raise ValueError('existing_authenticated_backend_required')
        self.get, self.principal = authenticated_get, principal
        self.enabled_roles = frozenset(enabled_roles)

    async def observe(self, role, *, principal, timeout=8):
        if role not in self.enabled_roles or principal != self.principal:
            raise PermissionError('service_read_not_qualified')
        if type(timeout) not in (int,float) or not 0.1 <= timeout <= 30:
            raise ValueError('bounded_timeout_required')
        start = time.perf_counter_ns()
        async with asyncio.timeout(timeout):
            value = await self.get(READ_PATHS[role])
        # HTTP status alone is not role identity or dispatch qualification.
        return dict(role=role, source=READ_PATHS[role], observed_at=time.time(),
                    elapsed_ms=(time.perf_counter_ns()-start)/1e6,
                    source_sha256=hashlib.sha256(canonical(value)).hexdigest(),
                    value=value, authority='existing_backend_read_only',
                    nats_listener_qualified=False, dispatch=False)
