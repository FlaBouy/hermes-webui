"""Codex app-server execution supervised by the canonical activity journal.

This module owns RPC resources, never task lifecycle or approval. Generation is
attempted once after a durable fence. Lost responses require observation only.
"""
from __future__ import annotations
import copy
import hashlib
import json
from pathlib import Path
import threading
import time
from .exact_task_adapter import Refused, digest


def account_binding(rpc):
    account = (rpc.call('account/read', {'refreshToken': False}, 8).get('account') or {})
    identity = account.get('id') or account.get('email')
    if account.get('type') != 'chatgpt' or not isinstance(identity, str) or not identity.strip():
        raise Refused('qualified_codex_account_identity_required')
    selected = {'type': account.get('type'), 'identity': account.get('id') or account.get('email'),
                'workspace_routing': account.get('workspaceRouting')}
    return hashlib.sha256(json.dumps(selected, sort_keys=True).encode('utf-8')).hexdigest()


def tool_free_config(rpc):
    # Read only through the supported API, retain no config values or credentials.
    config = rpc.call('config/read', {'includeLayers': False}, 8).get('config')
    if not isinstance(config, dict): raise Refused('effective_tool_configuration_unavailable')
    result = {'features.shell_tool': False, 'features.apps': False, 'web_search': 'disabled'}
    for section in ('mcp_servers', 'plugins'):
        entries = config.get(section) or {}
        if not isinstance(entries, dict): raise Refused('effective_tool_configuration_invalid')
        if entries: result[section] = {name: {'enabled': False} for name in entries}
    return result


class CodexTaskAdapter:
    def __init__(self, authority, journal, rpc_factory, workspace_root, *, clock=None, deadline_handler=None):
        self.authority, self.journal, self.rpc_factory = authority, journal, rpc_factory
        self.root = Path(workspace_root).resolve()
        self.clock = clock or (lambda: time.time_ns() // 1_000_000)
        self.sessions = {}
        self.timers = {}
        self.deadline_handler = deadline_handler
        self.lock = threading.RLock()

    def _admit(self, purpose, context):
        c = copy.deepcopy(context)
        if not self.authority or self.authority.verify(purpose, c, self.clock()) is not True:
            raise Refused('canonical_authority_or_fence_unverified')
        if c.get('data', {}).get('provider') != 'codex':
            raise Refused('owner_codex_only')
        return c

    def _record(self, c, kind, *, thread_id=None, turn_id=None, payload=None, event_id=None):
        if event_id:
            prior = self.journal.get(c['operation_id'])
            if prior and any(e['event_id'] == event_id for e in prior['events']):
                return prior
        event = dict(kind=kind, provider='codex', observed_at_ms=self.clock())
        if thread_id: event['thread_id'] = thread_id
        if turn_id: event['turn_id'] = turn_id
        if payload is not None:
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf-8')
            if len(raw) > 6000:
                status = payload.get('status') if isinstance(payload, dict) else None
                payload = {'source_sha256': hashlib.sha256(raw).hexdigest(),
                           'source_bytes': len(raw), 'source_omitted': 'journal_size_limit'}
                if status in {'completed', 'interrupted', 'failed'}: payload['status'] = status
            event['payload'] = payload
        event['event_id'] = event_id or digest([c['operation_id'], event])
        return self.journal.record(c['operation_id'], digest(c), event)

    def dispatch(self, context):
        c = self._admit('dispatch_exact_task', context)
        d = c['data']
        runtime = d.get('max_runtime_seconds')
        if type(runtime) is not int or not 1 <= runtime <= 120 or not callable(self.deadline_handler):
            raise Refused('qualified_bounded_runtime_handler_required')
        prompt = d.get('prompt')
        if not isinstance(prompt, str) or not prompt or len(prompt.encode('utf-8')) > 32768:
            raise Refused('bounded_approved_prompt_required')
        if hashlib.sha256(prompt.encode('utf-8')).hexdigest() != d.get('prompt_sha256'):
            raise Refused('approved_prompt_hash_mismatch')
        workspace = Path(d.get('workspace_path', '')).resolve()
        if workspace != self.root or not workspace.is_dir():
            raise Refused('fixed_workspace_required')
        with self.lock:
            existing = self.journal.get(c['operation_id'])
            if existing is not None:
                return existing
            rpc = self.rpc_factory()
            try:
                if account_binding(rpc) != d.get('account_binding_sha256'):
                    raise Refused('codex_account_binding_mismatch')
                config = tool_free_config(rpc)
                if not self.journal.claim_once(c['operation_id'], digest(c)):
                    rpc.close()
                    return self.journal.get(c['operation_id'])
                self.sessions[c['operation_id']] = (rpc, c)
                response = rpc.call('thread/start', dict(cwd=str(workspace),
                    runtimeWorkspaceRoots=[str(workspace)], sandbox='read-only',
                    approvalPolicy='on-request', ephemeral=False,
                    config=config,
                    developerInstructions='Perform only the approved task. Do not delegate, use tools, request permissions, or access external services.'), 10)
                thread_id = response['thread']['id']
                self._record(c, 'thread_created', thread_id=thread_id)
                self._record(c, 'turn_start_fenced', thread_id=thread_id,
                             payload={'runtime_deadline_ms': self.clock() + runtime * 1000})
                params = {'threadId': thread_id, 'input': [{'type': 'text', 'text': prompt}]}
                if d.get('output_schema') is not None: params['outputSchema'] = d['output_schema']
                result = rpc.call('turn/start', params, 10)
                turn_id = result['turn']['id']
                self._arm_deadline(c, thread_id, turn_id)
                return self._record(c, 'turn_started', thread_id=thread_id, turn_id=turn_id,
                                    payload={'runtime_deadline_ms': self.clock() + runtime * 1000})
            except Exception as exc:
                if c['operation_id'] in self.sessions:
                    self._record(c, 'unknown', payload={'stage': 'dispatch', 'error_type': type(exc).__name__})
                else:
                    rpc.close()
                raise

    def _arm_deadline(self, c, thread_id, turn_id):
        if c['operation_id'] in self.timers: return
        events = self.journal.get(c['operation_id'])['events']
        fence = next(e for e in events if e['kind'] == 'turn_start_fenced')
        due = fence['payload']['runtime_deadline_ms']
        timer = threading.Timer(max(0.001, (due-self.clock())/1000), self._deadline,
                                args=(c, thread_id, turn_id))
        timer.daemon = True
        self.timers[c['operation_id']] = timer
        timer.start()

    def _deadline(self, c, thread_id, turn_id):
        with self.lock:
            if c['operation_id'] not in self.sessions: return
            try:
                # Host handler obtains a distinct canonical exact-turn cancel fence.
                # Dispatch approval and elapsed time alone never authorize interrupt.
                cancel = self.deadline_handler(copy.deepcopy(c), thread_id, turn_id)
                self.cancel(cancel)
            except Exception as exc:
                self._record(c, 'unknown', thread_id=thread_id, turn_id=turn_id,
                             payload={'stage': 'runtime_deadline', 'error_type': type(exc).__name__,
                                      'termination_confirmed': False})

    def _drain(self, c, rpc, seconds):
        state = self.journal.get(c['operation_id'])
        latest = state['latest']
        thread_id, turn_id = latest.get('thread_id'), latest.get('turn_id')
        deadline = time.monotonic() + min(max(seconds, 0), 2)
        count = 0
        while count < 100:
            if rpc.events:
                event = rpc.events.pop(0)
            else:
                if time.monotonic() >= deadline: break
                try: event = rpc.read(deadline)
                except TimeoutError: break
            count += 1
            if 'id' in event and event.get('method'):
                # Requests for approval are never automatically granted.
                rpc.write({'id': event['id'], 'error': {'code': -32000, 'message': 'Task does not authorize tool or permission requests'}})
                continue
            p = event.get('params') or {}
            if p.get('threadId') != thread_id: continue
            source_turn = p.get('turnId') or (p.get('turn') or {}).get('id')
            if (not turn_id and event.get('method') == 'turn/started' and
                    isinstance(source_turn, str) and source_turn and
                    any(e['kind'] == 'turn_start_fenced' for e in state['events'])):
                turn_id = source_turn
                self._record(c, 'turn_started', thread_id=thread_id, turn_id=turn_id,
                             payload={'recovered_from_actual_notification': True})
                self._arm_deadline(c, thread_id, turn_id)
                continue
            if not turn_id or source_turn != turn_id: continue
            if len(json.dumps(event).encode('utf-8')) > 262144:
                self._record(c, 'unknown', thread_id=thread_id, turn_id=turn_id,
                             payload={'reason': 'oversized_native_event'})
                continue
            method = event.get('method')
            # Keep significant source facts, not token streams or rate notices.
            if method not in {'turn/completed', 'item/completed', 'error'}: continue
            terminal = method == 'turn/completed'
            payload = event
            if terminal:
                status = (p.get('turn') or {}).get('status')
                if status not in {'completed', 'interrupted', 'failed'}:
                    self._record(c, 'unknown', thread_id=thread_id, turn_id=turn_id,
                                 payload={'reason': 'unrecognized_native_terminal_status'})
                    continue
                payload = {'status': status, 'native_event': event}
            self._record(c, 'terminal' if terminal else 'turn_event', thread_id=thread_id,
                         turn_id=turn_id, payload=payload, event_id=digest(['native', event]))
            if terminal:
                self.sessions.pop(c['operation_id'], None)
                timer = self.timers.pop(c['operation_id'], None)
                if timer: timer.cancel()
                rpc.close()
                break
        return self.journal.get(c['operation_id'])

    def observe(self, context, seconds=0.2):
        c = self._admit('observe_exact_task', context)
        with self.lock:
            session = self.sessions.get(c['operation_id'])
            if session: return self._drain(c, session[0], seconds)
            state = self.journal.get(c['operation_id'])
            if not state or not state['latest'].get('thread_id'): return state
            rpc = self.rpc_factory()
            try:
                if account_binding(rpc) != c['data'].get('account_binding_sha256'):
                    raise Refused('codex_account_binding_mismatch')
                result = rpc.call('thread/read', {'threadId': state['latest']['thread_id'], 'includeTurns': True}, 8)
                # Retain native evidence; recovery never starts another turn.
                if len(json.dumps(result).encode('utf-8')) > 262144: raise Refused('native_read_too_large')
                return self._record(c, 'observation', thread_id=state['latest']['thread_id'], payload=result)
            finally: rpc.close()

    def cancel(self, context):
        cancel = self._admit('cancel_exact_task', context)
        source_id = cancel['data']['dispatch_operation_id']
        with self.lock:
            session = self.sessions.get(source_id)
            if not session: raise Refused('exact_live_codex_session_unavailable_observe_only')
            rpc, c = session
            latest = self.journal.get(source_id)['latest']
            thread_id, turn_id = latest.get('thread_id'), latest.get('turn_id')
            if (thread_id != cancel['data'].get('native_task_id') or
                    turn_id != cancel['data'].get('native_run_id') or not turn_id):
                raise Refused('exact_codex_turn_mismatch')
            fence_id = digest(['cancel', cancel])
            if any(e.get('event_id') == fence_id for e in self.journal.get(source_id)['events']):
                return self.journal.get(source_id)
            self._record(c, 'cancel_fenced', thread_id=thread_id, turn_id=turn_id,
                         payload={'cancel_operation_id': cancel['operation_id']}, event_id=fence_id)
            result = rpc.call('turn/interrupt', {'threadId': thread_id, 'turnId': turn_id}, 8)
            self._record(c, 'interrupt_result', thread_id=thread_id, turn_id=turn_id, payload=result)
            return self._drain(c, rpc, 2)
