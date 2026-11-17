"""Source-service client for the existing Workspace activity journal.

The signer is host-installed and purpose-limited. Neither signer nor journal
methods are browser routes. A transport timeout is never automatically retried.
"""
from __future__ import annotations
import json
import re
from urllib.request import Request

ID = re.compile(r'^[A-Za-z0-9_-]{1,100}$')


class JournalBridge:
    def __init__(self, request_id, signer, *, transport=None):
        if not ID.fullmatch(request_id): raise ValueError('exact_request_id_required')
        self.request_id, self.signer = request_id, signer
        self.transport = transport or self._transport

    def _transport(self, operation_id, packet=None):
        from api.biggy_workspace_embed import load_upstream_origin, _owner_session_token, _upstream_opener
        origin = load_upstream_origin()
        if not origin: raise ValueError('canonical_bridge_unavailable')
        url = origin + '/api/v1/chief-coordination/' + self.request_id + '/execution-journal/' + operation_id
        headers = {'Cookie': 'biggy_owner_session=' + _owner_session_token(), 'Accept': 'application/json'}
        body = None
        if packet is not None:
            headers.update({'Content-Type': 'application/json', 'Origin': origin})
            body = json.dumps(packet, ensure_ascii=False, allow_nan=False).encode('utf-8')
        request = Request(url, data=body, headers=headers)
        with _upstream_opener().open(request, timeout=8) as response:
            raw = response.read(2_500_001)
            if response.status != 200 or len(raw) > 2_500_000: raise ValueError('bounded_journal_response_required')
        return json.loads(raw)

    def _call(self, operation_id, action=None, context_hash=None, event=None):
        if not isinstance(operation_id, str) or not ID.fullmatch(operation_id):
            raise ValueError('exact_operation_id_required')
        packet = None
        if action:
            call = dict(request_id=self.request_id, operation_id=operation_id,
                        action=action, context_hash=context_hash)
            if event is not None: call['event'] = event
            packet = {'call': call, 'source_receipt': self.signer(call)}
        return self.transport(operation_id, packet)

    def get(self, operation_id):
        return self._call(operation_id)['journal']

    def claim_once(self, operation_id, context_hash):
        result = self._call(operation_id, 'claim_once', context_hash)
        if type(result.get('claimed')) is not bool: raise ValueError('source_claim_response_invalid')
        return result['claimed']

    def record(self, operation_id, expected_context_hash, event):
        return self._call(operation_id, 'record', expected_context_hash, event)['journal']
