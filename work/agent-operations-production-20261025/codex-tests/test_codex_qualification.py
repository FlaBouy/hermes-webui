import copy,hashlib,json,pathlib,sys,tempfile,time,types,unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
from api.chief_agent_operations import qualification as q
from api.chief_agent_operations import service
from api.chief_agent_operations.exact_task_adapter import Refused,digest
from api.chief_agent_operations.source_attestation import sign_journal_call,sign_policy


class QualificationTests(unittest.TestCase):
    def setUp(self):
        self.package={key:key for key in q.ASSIGNMENT_FIELDS}
        self.package.update(provider='codex',card_id='t_683c5aff',max_runtime_seconds=120,
            execution_policy=dict(provider='codex',max_runtime_seconds=120,on_timeout='cancel_exact_turn'))
        plan=dict(summary='Bounded supplied-source analysis',assignment_ref=q.assignment_ref(self.package),execution_policy=self.package['execution_policy'])
        self.state=dict(id='request',revision=3,phase='planned',plan=plan,plan_hash=digest(plan),operations={})
        self.call=dict(request_id='request',revision=3,action='authority_check',data={'plan_hash':digest(plan)})
        self.witness=dict(schema='chief.coordination.command-observation.v1',room='212320ea54408196a7cdc61cb03f148a',
            command={**self.call,'schema':'wire','reference':'reference','nonce':'nonce','commit':True},reply_message_id='reply',owner_message_id='owner',
            paired_identity_hash='binding',fresh_checked_at_ms=time.time_ns()//1000000)
        self.witness['command_sha256']=digest(self.witness['command'])
        self.patchers=[patch.object(q,'qualified_package',return_value=self.package),
            patch.object(q,'read_existing_request',return_value=self.state),
            patch.object(q,'sign_policy',side_effect=lambda purpose,call,source:dict(purpose=purpose,source=source))]
        for p in self.patchers:p.start();self.addCleanup(p.stop)
    def test_private_fresh_witness_and_exact_plan(self):
        proof=q.qualify_existing_call(self.call,lambda:self.witness)
        self.assertEqual(proof['purpose'],'authority')
        with self.assertRaises(Refused):q.qualify_existing_call(self.call,self.witness)
        self.witness['fresh_checked_at_ms']-=10000
        with self.assertRaises(Refused):q.qualify_existing_call(self.call,lambda:self.witness)
    def test_changed_plan_or_revision_denied(self):
        self.state['plan']['assignment_ref']['provider']='hermes'
        with self.assertRaises(Refused):q.qualify_existing_call(self.call,lambda:self.witness)
    def test_exact_dispatch_requires_owner_approval(self):
        self.call.update(action='dispatch',data=dict(operation_id='op',assignment_ref=q.assignment_ref(self.package),timeout_ms=30000))
        self.witness['command'].update(self.call);self.witness['command_sha256']=digest(self.witness['command']);self.state.update(phase='approved',approval={'plan_hash':self.state['plan_hash']})
        self.assertEqual(q.qualify_existing_call(self.call,lambda:self.witness)['purpose'],'dispatch_authority')
        proof=q.qualify_existing_call(self.call,lambda:self.witness)
        self.assertEqual(proof['source']['resolved_assignment'],q.approved_assignment(self.state,self.package))
        self.state['approval']['plan_hash']='changed'
        with self.assertRaises(Refused):q.qualify_existing_call(self.call,lambda:self.witness)
    def test_full_wire_hash_and_exact_subset_required(self):
        for key,value in [('nonce','changed'),('revision',True),('data',{'changed':True})]:
            original=copy.deepcopy(self.witness)
            self.witness['command'][key]=value
            with self.assertRaises(Refused):q.qualify_existing_call(self.call,lambda:self.witness)
            self.witness=original
    def test_retained_scope_is_requalified(self):
        c=dict(operation_id='op',data=q.approved_assignment(self.state,self.package))
        source=dict(provider='codex',card_id='t_683c5aff',qualification_sha256=digest([q.PACKAGE_SHA,q.VISIBILITY_SHA]),installed_source_sha256=self.package['supplied_source_sha256'])
        self.state['operations']['op']=dict(request_receipt=dict(context_hash=digest(c),result='accepted',source={'policy_receipt':{'source':source}}))
        self.assertTrue(q.RetainedQualification().verify('dispatch_exact_task',c,self.state,0))
        c['data']['prompt']='changed'
        self.assertFalse(q.RetainedQualification().verify('dispatch_exact_task',c,self.state,0))
    def test_no_context_crosses_selector_entry(self):
        with self.assertRaises(Refused):service.execute_existing_operation({'context':'injected'},'op')
        with self.assertRaises(Refused):service.execute_existing_operation('request','op','arbitrary')
    def test_dedicated_timer_inherits_and_releases_biggy_context(self):
        calls=[];fake=types.ModuleType('api.profiles')
        fake.set_request_profile=lambda name:calls.append(('set',name))
        fake.clear_request_profile=lambda:calls.append(('clear',None))
        with patch.dict(sys.modules,{'api.profiles':fake}), patch.object(service.CodexTaskAdapter,'_deadline',side_effect=RuntimeError('fixture')):
            adapter=object.__new__(service._BiggyCodexAdapter)
            with self.assertRaises(RuntimeError):adapter._deadline({},'thread','turn')
        self.assertEqual(calls,[('set','biggy'),('clear',None)])


class SourceSignerTests(unittest.TestCase):
    def test_existing_bridge_scoped_signature(self):
        fake=types.ModuleType('api.biggy_workspace_embed');fake.load_bridge_secret=lambda:'fixture-secret-only-not-production-'*2
        with patch.dict(sys.modules,{'api.biggy_workspace_embed':fake}):
            call=dict(request_id='r',operation_id='o',action='claim_once',context_hash='h')
            packet=sign_journal_call(call)
            self.assertEqual(packet['purpose'],'execution_journal');self.assertEqual(packet['context_hash'],digest(call))
            self.assertEqual(packet['source']['provider'],'codex')
            with self.assertRaises(ValueError):sign_policy('dispatch_authority',{},dict(provider='hermes'))
            with self.assertRaises(ValueError):sign_journal_call({**call,'actor':'owner'})
    def test_pinned_artifact_bytes_required(self):
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp)/'artifact';path.write_text('{}',encoding='utf-8')
            sha=hashlib.sha256(path.read_bytes()).hexdigest();self.assertEqual(q.pinned_json(path,sha),{})
            path.write_text('{"changed":true}',encoding='utf-8')
            with self.assertRaises(Refused):q.pinned_json(path,sha)


if __name__=='__main__':unittest.main()
