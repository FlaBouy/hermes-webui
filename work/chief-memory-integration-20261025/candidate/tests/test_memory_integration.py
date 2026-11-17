import importlib.util
import io
import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlparse

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
core_spec=importlib.util.spec_from_file_location('api.chief_memory_broker',ROOT/'api/chief_memory_broker.py')
core=importlib.util.module_from_spec(core_spec);sys.modules[core_spec.name]=core;core_spec.loader.exec_module(core)
MODULE=Path(os.environ.get('MEMORY_MODULE',str(ROOT/'api/chief_memory_inspector.py')))
spec=importlib.util.spec_from_file_location('memory_integrated',MODULE)
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class MemoryIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        for relative,_ in m.FILES.values():
            path=self.root/relative;path.parent.mkdir(parents=True,exist_ok=True)
            path.write_text('header\n'*40+'OWNER REJECTS production activation\nOlder owner mention\n',encoding='utf-8')

    def test_exact_search_cites_beyond_first_excerpt(self):
        result=m.search('OWNER REJECTS',root=self.root)
        self.assertEqual(result['result'],'OK')
        self.assertIn('OWNER REJECTS production activation',result['rows'][0]['excerpt'])
        self.assertGreater(result['rows'][0]['citation']['lines'][0],25)
        self.assertFalse(result['rows'][0]['action_authority'])

    def test_compact_index_does_not_truncate_history(self):
        path=self.root/'CURRENT_HANDOFF.md';before=path.read_bytes()
        result=m.compact_index(root=self.root,working=lambda:{'result':'UNAVAILABLE'})
        self.assertEqual(result['schema'],'chief.memory-handoff.v1')
        self.assertEqual(path.read_bytes(),before)
        self.assertTrue(all('excerpt' not in entry for entry in result['entries']))

    def test_real_procedure_content_pins_remain_proposed(self):
        folder=self.root/'skills'/'armory-operational-continuity';folder.mkdir(parents=True)
        (folder/'SKILL.md').write_text('Procedure v1; no automatic promotion')
        result=m.procedures(self.root/'skills')
        self.assertEqual(len(result['rows']),1)
        citation=result['rows'][0]['citation']
        self.assertEqual(citation['status'],'PROPOSED')
        self.assertEqual(citation['authority'],'WORKER')
        self.assertTrue(citation['version'].startswith('sha256:'))
        self.assertFalse(result['adoption_implied'])

    def test_unknown_query_and_failed_source_remain_explicit(self):
        result=m.search('no-such-term-123',root=self.root)
        self.assertEqual(result['result'],'NOT_FOUND');self.assertFalse(result['complete'])
        (self.root/'README.md').unlink()
        result=m.search('OWNER REJECTS',root=self.root)
        self.assertEqual(result['source_errors'][0]['result'],'UNAVAILABLE')

    def test_read_only_armory_projection(self):
        payload={'records':[{'kind':'incident','id':'i1','sha256':'abc','record':{'next_action':'trace original'}}],
                 'read_only':True,'complete':False}
        fake=types.ModuleType('api.coordinator_armory');fake.memory_projection=lambda home:payload
        with patch.dict(sys.modules,{'api.coordinator_armory':fake}):
            result=m.armory_projection(self.root)
        self.assertEqual(result['records'][0]['id'],'i1')
        self.assertTrue(result['read_only'])

    def test_workspace_snapshot_no_task_authority(self):
        snapshot={'schema':'armory.lifecycle-view.v1','observed_at':m.now(),'source':'existing.activity',
                  'tasks':[{'task_id':'r1','revision':2,'uncertain_request_ids':['keep-id'],
                            'native_task_id':None,'job_key':None}], 'truncated':False}
        from contextlib import contextmanager
        class Response:
            def __enter__(self):return self
            def __exit__(self,*a):pass
            def read(self,n):return json.dumps(snapshot).encode()
        embed=types.ModuleType('api.biggy_workspace_embed')
        embed.load_upstream_origin=lambda:'http://existing'
        embed._owner_session_token=lambda:'private-test-only'
        embed._upstream_opener=lambda:types.SimpleNamespace(open=lambda *a,**kw:Response())
        with patch.dict(sys.modules,{'api.biggy_workspace_embed':embed}):
            result=m.workspace_working()
        self.assertEqual(result['snapshot']['tasks'][0]['uncertain_request_ids'],['keep-id'])
        self.assertNotIn('private-test-only',json.dumps(result));self.assertFalse(result['action_authority'])

    def test_no_direct_rag_bypass(self):
        result=m.library_contract()
        self.assertEqual(result['status'],'core_admission_required')
        self.assertFalse(result['retrieval_executed'])


if __name__=='__main__':unittest.main()
