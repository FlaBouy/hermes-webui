"""Internal server-side seams, never provider/account availability assertions.

No adapter is installed from browser input, environment strings or registry data.
The lifecycle owner's durable dispatch fence must precede any provider I/O.
"""
from typing import Protocol

VERSION = 'agent-operations.v1'


class Authority(Protocol):
    def snapshot(self) -> dict: ...
    def validate_assignment(self, assignment: dict, now_ms: int) -> bool:
        """Authenticate exact existing task/revision/operation/hash/lease/worker.

        Must reject unresolved submission uncertainty; this is not a dispatch grant.
        """
        ...


class Verifier(Protocol):
    def qualify(self, worker: dict, now_ms: int) -> bool: ...
    def receipt(self, assignment: dict, receipt: dict, now_ms: int) -> bool: ...
    def evidence(self, assignment: dict, receipt: dict, now_ms: int) -> bool:
        """Independently validate approved artifact identity, bytes and scope.

        Provider success text and a supplied hash are insufficient. No arbitrary
        path/URL fetch from an untrusted receipt is permitted.
        """
        ...


class ProviderAdapter(Protocol):
    """For future qualified server bindings behind existing Coordination only.

    observe/reconcile never submit work; submit_once requires Coordination's
    committed fence, exact owner authorization, bounded deadline and provider
    idempotency evidence. An uncertain response must never be retried.
    Cancellation request acceptance does not prove termination.
    """
    def capabilities(self) -> dict: ...
    def observe(self, native_id: str, deadline_ms: int) -> dict: ...
    def reconcile(self, correlation_id: str, deadline_ms: int) -> dict: ...
    def submit_once(self, envelope: dict, deadline_ms: int) -> dict: ...
    def cancel_once(self, native_id: str, correlation_id: str, deadline_ms: int) -> dict: ...


class CoordinationReadPort:
    """Real candidate seam: read-only snapshot; assignment attestation absent."""
    def __init__(self, coordination):
        self.coordination = coordination

    def snapshot(self):
        return self.coordination.snapshot()

    def validate_assignment(self, assignment, now_ms):
        return False  # Lease/assignment contract not exposed by current candidate.


class UnqualifiedVerifier:
    def qualify(self, worker, now_ms):
        return False

    def receipt(self, assignment, receipt, now_ms):
        return False

    def evidence(self, assignment, receipt, now_ms):
        return False
