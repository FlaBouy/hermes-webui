"""Finite sanitized projection for an existing authenticated backend WS/SSE sink.

No listener, HTTP route, session mutation, or browser NATS connection is created.
The existing backend owns authentication/scope and passes its verified principal.
"""
import hashlib
import math

from .catalog import ROLES
from .journal import canonical
from .adapter import ID


class ObservationBridge:
    def __init__(self, emit, *, principal, profile, enabled=False):
        if not callable(emit) or not principal or profile != 'biggy':
            raise ValueError('authenticated_backend_binding_required')
        self.emit, self.principal, self.profile, self.enabled = emit, principal, profile, enabled

    def project(self, observation, *, principal):
        if not self.enabled or principal != self.principal:
            raise PermissionError('backend_observation_binding_unqualified')
        role = observation.get('role')
        if role not in ROLES or observation.get('authority') != 'transport_observation_only':
            raise ValueError('observation_contract_invalid')
        state = observation.get('state')
        if state not in {'completed', 'failed', 'unknown', 'consumed_trace_only'}:
            raise ValueError('observation_state_invalid')
        if not isinstance(observation.get('correlation_id'),str) or not ID.fullmatch(observation['correlation_id']):
            raise ValueError('observation_correlation_invalid')
        elapsed = observation.get('elapsed_ms')
        if elapsed is not None and (type(elapsed) not in (int,float) or not math.isfinite(elapsed) or elapsed<0):
            raise ValueError('observation_timing_invalid')
        event = dict(type='fleet_transport_observation', profile=self.profile, role=role,
                     correlation_id=observation.get('correlation_id'), state=state,
                     elapsed_ms=elapsed, authority='transport_observation_only',
                     source_sha256=hashlib.sha256(canonical(observation)).hexdigest())
        # Emit failure never causes a republish or modifies canonical tasks.
        self.emit(event)
        return event
