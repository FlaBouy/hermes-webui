import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
import sys
import types
from urllib.parse import urlparse
from unittest.mock import patch

spec = importlib.util.spec_from_file_location('agent_operations_http', Path(__file__).resolve().parents[1]/'api/agent_operations_http.py')
mod = importlib.util.module_from_spec(spec); spec.loader.exec_module(mod)
NOW = '2026-10-25T13:00:00+00:00'


class ProductionProjectionTests(unittest.TestCase):
    def snapshot(self, **kwargs):
        defaults = dict(lifecycle_reader=lambda: ({'schema':'armory.lifecycle-view.v1','authority':'read_only_projection',
            'tasks':[], 'observed_at':NOW,'truncated':False},'a'*64),
            tracking_reader=lambda: ([], 'b'*64, False), fleet_reader=lambda current: [], clock=lambda:NOW)
        defaults.update(kwargs); return mod.snapshot(**defaults)

    def test_empty_real_sources_are_not_fixtures(self):
        result = self.snapshot()
        self.assertEqual(result['tasks'],[]);self.assertEqual(result['workers'],[])
        self.assertTrue(result['lifecycle']['available']);self.assertEqual(len(result['providers']),8)
        self.assertFalse(result['dispatch_available']);self.assertFalse(result['cancellation_available'])

    def test_unavailable_source_preserves_unknown(self):
        def unavailable(): raise TimeoutError()
        result=self.snapshot(lifecycle_reader=unavailable,tracking_reader=unavailable)
        self.assertFalse(result['lifecycle']['available']);self.assertIsNone(result['lifecycle']['truncated'])
        self.assertEqual(result['tasks'],[]);self.assertEqual(len(result['source_errors']),2)

    def test_wrong_authority_or_schema_cannot_publish_tasks(self):
        for value in [{'schema':'fake','tasks':[{'task_id':'fake'}]},
                      {'schema':'armory.lifecycle-view.v1','authority':'task_owner','tasks':[]}]:
            result=self.snapshot(lifecycle_reader=lambda:(value,'a'*64))
            self.assertFalse(result['lifecycle']['available']);self.assertEqual(result['tasks'],[])

    def test_canonical_uncertainty_null_native_mapping_and_revision(self):
        task=dict(task_id='original-request',revision=9,state='dispatch_pending',worker_id=None,
                  heartbeat_at=None,native_task_id=None,job_key=None,uncertain_request_ids=['original-op'],evidence_refs=[])
        result=self.snapshot(lifecycle_reader=lambda:({'schema':'armory.lifecycle-view.v1','authority':'read_only_projection',
            'tasks':[task], 'truncated':False},'c'*64))
        item=result['tasks'][0]
        self.assertIsNone(item['native_task_id']);self.assertIsNone(item['heartbeat_at'])
        self.assertEqual(item['uncertain_request_ids'],['original-op']);self.assertEqual(item['revision'],9)

    def test_tracking_not_execution_and_private_body_not_exported(self):
        metadata={'kind':'codex','thread_id':'native-thread','host':'TD'}
        row={'id':'card1','status':'active','body':'[external-worker-tracking:v1] '+json.dumps(metadata)+'\nPRIVATE TASK BODY',
             'idempotency_key':'original-job'}
        result=self.snapshot(tracking_reader=lambda:([row], 'd'*64,False))
        w=result['workers'][0]
        self.assertEqual(w['execution_observation'],'tracking_only');self.assertEqual(w['qualification'],'unverified')
        self.assertEqual(w['card_id'],'card1');self.assertIsNone(w['native_task_id'])
        self.assertNotIn('PRIVATE TASK BODY',json.dumps(result))

    def test_fleet_timestamp_and_missing_reports(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            (root/'SMEDLEY-worker-status.json').write_text(json.dumps({'updated_at':NOW,'state':'busy','secret':'PRIVATE'}))
            (root/'HAL9000-worker-status.json').write_text(json.dumps({'updated_at':'2026-10-24T13:00:00Z','state':'idle'}))
            rows=mod.fleet_observations(NOW,root)
            self.assertEqual(rows[0]['freshness'],'fresh_report');self.assertEqual(rows[1]['freshness'],'stale_or_clock_mismatch')
            self.assertEqual(rows[2]['freshness'],'unavailable');self.assertNotIn('PRIVATE',json.dumps(rows))
            self.assertTrue(all(w['qualification']=='unverified' for w in rows))

    def test_future_and_naive_timestamps_never_fresh(self):
        self.assertNotEqual(mod.age_state('2027-01-01T00:00:00Z',NOW),'fresh_report')
        self.assertEqual(mod.age_state('2026-10-25T13:00:00',NOW),'unknown_timestamp')

    def test_no_subprocess_fallback_on_source_failure(self):
        with patch.object(mod.subprocess,'run',side_effect=AssertionError('unexpected execution')):
            self.snapshot()

    def call_route(self, *, enabled=True, authenticated=True, profile='biggy', method='GET', path='/api/biggy/agent-operations/snapshot'):
        auth=types.ModuleType('api.auth');auth.is_auth_enabled=lambda:enabled;auth.check_auth=lambda h,p:authenticated
        profiles=types.ModuleType('api.profiles');profiles.get_active_profile_name=lambda:profile
        with patch.dict(sys.modules,{'api.auth':auth,'api.profiles':profiles}), patch.object(mod,'snapshot',return_value={'source':'fixture'}):
            return mod.handle(object(),urlparse(path),method,None,lambda h,data,status=200:(status,data))

    def test_owner_profile_and_auth_required_even_if_outer_route_miswired(self):
        for kwargs in [{'enabled':False},{'authenticated':False},{'profile':'other'}]:
            self.assertEqual(self.call_route(**kwargs)[0],403)
        self.assertEqual(self.call_route()[0],200)

    def test_no_mutation_or_query_control_surface(self):
        for kwargs in [{'method':'POST'},{'path':'/api/biggy/agent-operations/dispatch'},
                       {'path':'/api/biggy/agent-operations/snapshot?provider=evil'}]:
            self.assertEqual(self.call_route(**kwargs)[0],404)

    def test_concurrent_route_refuses_second_read(self):
        mod.LOCK.acquire()
        try:self.assertEqual(self.call_route()[0],409)
        finally:mod.LOCK.release()


if __name__=='__main__':unittest.main()
