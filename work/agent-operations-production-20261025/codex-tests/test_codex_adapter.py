import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from api.chief_agent_operations.codex_adapter import CodexTaskAdapter, account_binding
from api.chief_agent_operations.exact_task_adapter import Refused


class Authority:
    allowed = True
    def verify(self, *args): return self.allowed


class Journal:
    def __init__(self): self.state = None
    def get(self, op): return copy.deepcopy(self.state)
    def claim_once(self, op, h):
        if self.state is not None: return False
        self.state = dict(context_hash=h, events=[], latest={})
        return True
    def record(self, op, h, event):
        assert self.state['context_hash'] == h
        assert len(json.dumps(event).encode()) <= 8192
        self.state['events'].append(copy.deepcopy(event))
        self.state['latest'].update({k: event[k] for k in ('thread_id','turn_id') if k in event})
        return self.get(op)


class Rpc:
    def __init__(self): self.calls=[]; self.events=[]; self.closed=False; self.fail=None
    def call(self, method, params, seconds):
        self.calls.append((method, params))
        if method == self.fail: raise TimeoutError()
        if method == 'account/read': return {'account': {'type':'chatgpt', 'id':'test'}}
        if method == 'config/read': return {'config': {'mcp_servers': {'example': {'url': 'not-retained'}}, 'plugins': {'example': {}}}}
        if method == 'thread/start': return {'thread': {'id':'thread'}}
        if method == 'turn/start': return {'turn': {'id':'turn'}}
        if method == 'thread/read': return {'thread': {'id':'thread', 'turns':[]}}
        return {}
    def close(self): self.closed=True
    def read(self, deadline): raise TimeoutError()
    def write(self, event): self.calls.append(('write', event))


class CodexAdapterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.rpc=Rpc(); self.journal=Journal(); self.auth=Authority()
        self.c=dict(request_id='request', operation_id='dispatch', data=dict(provider='codex',
            max_runtime_seconds=120,
            prompt='Inspect supplied policy facts.', prompt_sha256=hashlib.sha256(b'Inspect supplied policy facts.').hexdigest(),
            workspace_path=self.tmp.name, account_binding_sha256=account_binding(self.rpc)))
        self.rpc.calls=[]
        self.a=CodexTaskAdapter(self.auth,self.journal,lambda:self.rpc,self.tmp.name,deadline_handler=lambda *a:None)
        self.addCleanup(lambda: [t.cancel() for t in self.a.timers.values()])
    def test_starts_codex_once_after_durable_fence(self):
        result=self.a.dispatch(self.c); self.a.dispatch(self.c)
        self.assertEqual([m for m,p in self.rpc.calls].count('turn/start'),1)
        self.assertEqual([e['kind'] for e in result['events']], ['thread_created','turn_start_fenced','turn_started'])
        self.assertFalse(self.rpc.closed)
        config = next(p['config'] for m,p in self.rpc.calls if m == 'thread/start')
        self.assertEqual(config['mcp_servers']['example'], {'enabled':False})
    def test_uncertain_turn_is_never_repeated(self):
        self.rpc.fail='turn/start'
        with self.assertRaises(TimeoutError): self.a.dispatch(self.c)
        self.a.dispatch(self.c)
        self.assertEqual([m for m,p in self.rpc.calls].count('turn/start'),1)
        self.assertEqual(self.journal.state['events'][-1]['kind'],'unknown')
    def test_lost_start_response_recovers_actual_turn_notification(self):
        self.rpc.fail='turn/start'
        with self.assertRaises(TimeoutError): self.a.dispatch(self.c)
        self.rpc.events=[{'method':'turn/started','params':{'threadId':'thread','turn':{'id':'turn'}}}]
        state=self.a.observe(self.c,0)
        self.assertEqual(state['latest']['turn_id'],'turn')
        self.assertEqual([m for m,p in self.rpc.calls].count('turn/start'),1)
        self.assertIn('dispatch',self.a.timers)
    def test_provider_and_authority_required(self):
        self.c['data']['provider']='hermes'
        with self.assertRaises(Refused): self.a.dispatch(self.c)
        self.c['data']['provider']='codex'; self.auth.allowed=False
        with self.assertRaises(Refused): self.a.dispatch(self.c)
        self.assertEqual(self.rpc.calls,[])
    def test_changed_prompt_account_or_workspace_denied(self):
        for field in ('prompt_sha256','account_binding_sha256','workspace_path'):
            c=copy.deepcopy(self.c); c['data'][field]='incorrect'
            with self.assertRaises(Refused): self.a.dispatch(c)
            self.assertIsNone(self.journal.state)
    def test_native_terminal_only_exact_turn(self):
        self.a.dispatch(self.c)
        self.rpc.events=[{'method':'turn/completed','params':{'threadId':'other','turn':{'id':'turn','status':'completed'}}}]
        self.a.observe(self.c,0); self.assertFalse(self.rpc.closed)
        self.rpc.events=[{'method':'turn/completed','params':{'threadId':'thread','turn':{'id':'turn','status':'completed'}}}]
        result=self.a.observe(self.c,0)
        self.assertEqual(result['events'][-1]['kind'],'terminal'); self.assertTrue(self.rpc.closed)
    def test_recovery_reads_no_generation(self):
        self.a.dispatch(self.c); self.a.sessions.clear()
        self.a.observe(self.c)
        self.assertEqual([m for m,p in self.rpc.calls].count('turn/start'),1)
        self.assertIn('thread/read',[m for m,p in self.rpc.calls])
    def test_cancel_ack_not_terminal_and_no_resend(self):
        self.a.dispatch(self.c)
        cancel=dict(operation_id='cancel',data=dict(provider='codex',dispatch_operation_id='dispatch',native_task_id='thread',native_run_id='turn'))
        self.a.cancel(cancel); self.a.cancel(cancel)
        self.assertFalse(self.rpc.closed)
        self.assertEqual([m for m,p in self.rpc.calls].count('turn/interrupt'),1)
        self.assertNotIn('terminal',[e['kind'] for e in self.journal.state['events']])
    def test_wrong_turn_cancel_denied(self):
        self.a.dispatch(self.c)
        with self.assertRaises(Refused): self.a.cancel(dict(data=dict(provider='codex',dispatch_operation_id='dispatch',native_task_id='thread',native_run_id='wrong')))
        self.assertNotIn('turn/interrupt',[m for m,p in self.rpc.calls])
    def test_large_source_event_hash_retained_bounded(self):
        self.a.dispatch(self.c)
        self.rpc.events=[{'method':'item/completed','params':{'threadId':'thread','turnId':'turn','item':{'text':'x'*20000}}}]
        state=self.a.observe(self.c,0)
        self.assertEqual(state['events'][-1]['payload']['source_omitted'],'journal_size_limit')
    def test_runtime_handler_required_before_start(self):
        self.a.deadline_handler=None
        with self.assertRaises(Refused): self.a.dispatch(self.c)
        self.assertEqual(self.rpc.calls,[])
    def test_deadline_does_not_invent_cancel_authority(self):
        self.a.dispatch(self.c); self.auth.allowed=False
        self.a._deadline(self.c,'thread','turn')
        self.assertNotIn('turn/interrupt',[m for m,p in self.rpc.calls])
        self.assertFalse(self.journal.state['events'][-1]['payload']['termination_confirmed'])
    def test_account_without_identity_refused(self):
        self.rpc.call=lambda *a: {'account':{'type':'chatgpt'}}
        with self.assertRaises(Refused): account_binding(self.rpc)


if __name__ == '__main__': unittest.main()
