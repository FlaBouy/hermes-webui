"""Bounded FleetComms status requests on existing subjects and envelopes only."""
import asyncio
import copy
import hashlib
import re
import time
import uuid
from datetime import datetime, timezone

from .catalog import status_recipient
from .journal import canonical

# Same finite clock-skew budget already enforced by the runtime boundary.
CLOCK_SKEW_SECONDS = 5

ID = re.compile(r'^[A-Za-z0-9_.:-]{1,128}$')


class FleetStatusAdapter:
    def __init__(self, transport, journal, *, sender, enabled_roles=()):
        if not ID.fullmatch(sender) or sender != sender.upper():
            raise ValueError('configured_sender_required')
        for role in enabled_roles:
            status_recipient(role)
        self.transport, self.journal, self.sender = transport, journal, sender
        self.enabled_roles = frozenset(enabled_roles)

    def _identity(self, role, correlation_id):
        recipient = status_recipient(role)
        if role not in self.enabled_roles:
            raise PermissionError('role_not_selectively_enabled')
        if not isinstance(correlation_id, str) or not ID.fullmatch(correlation_id):
            raise ValueError('bounded_correlation_id_required')
        # Include principal and role: equal correlation strings in another
        # authenticated context cannot fetch or consume this request.
        return recipient, f'{self.sender}:{role}:{correlation_id}'

    @staticmethod
    def _receipts(trace, correlation, sender, recipient, issued_at):
        rows, seen, ack, terminal = [], {}, False, None
        if (not isinstance(trace, dict) or not isinstance(trace.get('receipts'), list)
                or len(trace['receipts']) > 128):
            return None, False, 'trace_contract_invalid'
        for original in trace.get('receipts', []):
            if not isinstance(original, dict):
                return None, False, 'receipt_contract_invalid'
            if (original.get('task_id') != correlation or original.get('sender') != recipient
                    or original.get('recipient') != sender):
                continue
            row = copy.deepcopy(original)
            if len(canonical(row)) > 16384:
                return None, False, 'receipt_size_invalid'
            try:
                created = datetime.fromisoformat(row['created_at'].replace('Z', '+00:00'))
                if created.utcoffset() is None:
                    return None, False, 'receipt_timestamp_invalid'
                stamp = created.timestamp()
                if not issued_at-CLOCK_SKEW_SECONDS <= stamp <= time.time()+CLOCK_SKEW_SECONDS:
                    return None, False, 'receipt_time_outside_request'
            except (KeyError, AttributeError, ValueError, TypeError, OverflowError):
                return None, False, 'receipt_timestamp_invalid'
            ident = row.get('message_id')
            if not isinstance(ident, str) or not ID.fullmatch(ident):
                return None, False, 'receipt_identity_invalid'
            digest = hashlib.sha256(canonical(row)).hexdigest()
            if ident in seen:
                if seen[ident] != digest:
                    return None, False, 'receipt_identity_conflict'
                continue
            seen[ident] = digest
            if row.get('status') == 'ACKNOWLEDGED':
                ack = True
            elif row.get('status') in {'COMPLETED', 'REJECTED', 'FAILED', 'CANCELLED', 'TIMED_OUT'}:
                if terminal is not None and canonical(terminal) != canonical(row):
                    return None, ack, 'terminal_receipt_conflict'
                terminal = row
            rows.append(row)
        if terminal is not None and not ack:
            return None, False, 'completion_without_acknowledgment'
        return terminal, ack, None

    async def request(self, role, correlation_id, *, timeout=8):
        recipient, key = self._identity(role, correlation_id)
        if type(timeout) not in (int, float) or not 0.1 <= timeout <= 30:
            raise ValueError('bounded_timeout_required')
        intent = dict(schema='biggy.fleet-nats.intent.v1', sender=self.sender,
                      role=role, recipient=recipient, correlation_id=correlation_id,
                      action='get_system_status', message_id=str(uuid.uuid4()),
                      issued_at=datetime.now(timezone.utc).timestamp())
        if not self.journal.reserve(key, intent):
            return dict(state='consumed_trace_only', correlation_id=correlation_id,
                        role=role, sender=self.sender, recipient=recipient,
                        authority='transport_observation_only',
                        evidence=self.journal.read(key), auto_retry=False)
        start = time.perf_counter_ns()
        ack = False
        ack_receipt = {}
        try:
            async with asyncio.timeout(timeout):
                await self.transport.send_status(intent)
                while True:
                    trace = await self.transport.trace(correlation_id)
                    terminal, ack, conflict = self._receipts(trace, correlation_id, self.sender, recipient, intent['issued_at'])
                    if ack and not conflict:
                        ack_receipt = next((r for r in trace['receipts'] if r.get('status')=='ACKNOWLEDGED'
                            and r.get('task_id')==correlation_id and r.get('sender')==recipient and r.get('recipient')==self.sender), {})
                    if conflict:
                        result = dict(state='unknown', reason=conflict, acknowledged=ack)
                        break
                    if terminal:
                        result = dict(state='completed' if terminal['status'] == 'COMPLETED' else 'failed',
                                      acknowledged=ack, receipt=terminal)
                        break
                    await asyncio.sleep(0.05)
        except asyncio.CancelledError:
            self.journal.finish(key, dict(state='unknown', reason='caller_cancelled_not_remote_cancel',
                                         correlation_id=correlation_id, auto_retry=False))
            raise
        except Exception as error:
            # No exception text, credentials, or new grant enters the trace.
            result = dict(state='unknown', reason='completion_timeout' if isinstance(error, TimeoutError) else type(error).__name__, acknowledged=ack)
        result.update(ack_created_at=ack_receipt.get('created_at'), ack_receipt_message_id=ack_receipt.get('message_id'), correlation_id=correlation_id, sender=self.sender, recipient=recipient,
                      role=role, elapsed_ms=(time.perf_counter_ns()-start)/1e6, auto_retry=False,
                      authority='transport_observation_only')
        self.journal.finish(key, result)
        return result

    async def trace(self, role, correlation_id, *, timeout=8):
        recipient, key = self._identity(role, correlation_id)
        start = time.perf_counter_ns()
        evidence = self.journal.read(key)
        if not evidence:
            return dict(state='unknown', reason='unknown_correlation_no_io', acknowledged=False,
                        role=role, correlation_id=correlation_id,
                        authority='transport_observation_only', auto_retry=False)
        intent = evidence.get('intent', {})
        if (intent.get('correlation_id') != correlation_id or intent.get('sender') != self.sender
                or intent.get('role') != role or intent.get('recipient') != recipient
                or type(intent.get('issued_at')) not in (int, float)):
            return dict(state='unknown', reason='unreadable_consumed_fence', retained=evidence,
                        role=role, correlation_id=correlation_id, authority='transport_observation_only', auto_retry=False)
        if type(timeout) not in (int, float) or not 0.1 <= timeout <= 30:
            raise ValueError('bounded_timeout_required')
        try:
            async with asyncio.timeout(timeout):
                trace = await self.transport.trace(correlation_id)
            terminal, ack, conflict = self._receipts(trace, correlation_id, self.sender, recipient, intent['issued_at'])
        except Exception as error:
            terminal, ack, conflict = None, False, type(error).__name__
        ack_receipt = next((r for r in trace.get('receipts', []) if ack and not conflict and r.get('status')=='ACKNOWLEDGED'
            and r.get('task_id')==correlation_id and r.get('sender')==recipient and r.get('recipient')==self.sender), {}) if 'trace' in locals() else {}
        return dict(ack_created_at=ack_receipt.get('created_at'), ack_receipt_message_id=ack_receipt.get('message_id'), state='unknown' if conflict or not terminal else 'completed' if terminal['status']=='COMPLETED' else 'failed',
                    reason=conflict, acknowledged=ack, receipt=terminal,
                    role=role, correlation_id=correlation_id, sender=self.sender, recipient=recipient,
                    elapsed_ms=(time.perf_counter_ns()-start)/1e6,
                    retained=evidence, authority='transport_observation_only', auto_retry=False)
