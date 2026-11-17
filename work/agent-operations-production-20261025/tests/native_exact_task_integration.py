"""Installed native SQLite primitives, isolated fixture DB; spawn is simulated.

No production DB, model, worker or process termination is invoked.
"""
import importlib.util,pathlib,tempfile,unittest,sys
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('exact_task_adapter',pathlib.Path(__file__).resolve().parents[1]/'api/chief_agent_operations/exact_task_adapter.py')
m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)


class Authority:
    def verify(self,purpose,context,now):return context.get('fixture_authority') is True


class NativeStoreIntegration(unittest.TestCase):
    def test_native_claim_spawn_receipt_reopen_replay_and_neighbor(self):
        sys.path.insert(0,'/Users/rick/.hermes/hermes-agent')
        from hermes_cli import kanban_db as kb,kanban_db_dispatch as kd,kanban_db_workspace as kw,kanban_db_connect as kc
        import hashlib
        modules=(kb,kd,kw,kc)
        hashes={mod.__name__:hashlib.sha256(pathlib.Path(mod.__file__).read_bytes()).hexdigest() for mod in modules}
        with tempfile.TemporaryDirectory() as tmp:
            path=pathlib.Path(tmp)/'fixture.sqlite'
            original_connect=kc.connect_closing
            kc.init_db(db_path=path)
            def connect(*args,**kwargs):return original_connect(db_path=path)
            with patch.object(kc,'connect_closing',connect),patch.object(kb,'_fire_task_hook'),patch.object(kb,'_fire_worker_spawned_hook'),\
                 patch.object(kw,'resolve_workspace',return_value=pathlib.Path(tmp)),\
                 patch.object(kd,'_default_spawn',return_value=123456) as spawn,\
                 patch.object(kd,'_process_fingerprint',return_value='FIXTURE-FINGERPRINT'):
                native=m.NativeHermes(expected_source_hashes=hashes)
                with connect() as conn:
                    task_id=kb.create_task(conn,title='Isolated maintenance fixture',body='No worker invocation',assignee='biggy',
                        initial_status='scheduled',workspace_kind='scratch',max_retries=1,max_runtime_seconds=30)
                    neighbor=kb.create_task(conn,title='Neighbor must remain ready',assignee='biggy',initial_status='scheduled',workspace_kind='scratch')
                    kb.unblock_task(conn,task_id);kb.unblock_task(conn,neighbor)
                before=native.snapshot(task_id)
                c=dict(request_id='fixture-request',operation_id='fixture-op',fixture_authority=True,
                    data=dict(native_task_id=task_id,board='fleet-coordination',purpose='maintenance',profile='biggy',
                              native_task_sha256=m.task_digest(before['task'])))
                import time
                deadline=time.time_ns()//1000000+30000
                adapter=m.ExactTaskAdapter(native,Authority())
                result=adapter.dispatch_once(c,deadline)
                self.assertEqual(result['outcome'],'spawned_reported',str(result))
                run=result['native']['runs'][0]
                self.assertEqual(run['worker_pid'],123456)
                self.assertEqual(result['native']['process']['fingerprint'],'FIXTURE-FINGERPRINT')
                self.assertTrue(any(e['kind']=='spawned' for e in result['native']['events']))
                self.assertEqual(native.snapshot(neighbor)['task']['status'],'ready')
                restarted=m.ExactTaskAdapter(m.NativeHermes(expected_source_hashes=hashes),Authority())
                self.assertEqual(restarted.dispatch_once(c,deadline)['outcome'],'retained_existing_attempt')
                self.assertEqual(spawn.call_count,1)
                c['data']['native_run_id']=run['id']
                with patch.object(kd,'_terminate_reclaimed_worker',return_value={'terminated':False}) as terminate:
                    result=adapter.cancel_once(c,deadline)
                    self.assertEqual(result['outcome'],'cancellation_uncertain')
                    self.assertEqual(native.snapshot(task_id)['task']['status'],'blocked')
                    self.assertEqual(native.snapshot(neighbor)['task']['status'],'ready')
                    self.assertEqual(terminate.call_count,1)


if __name__=='__main__':unittest.main(verbosity=2)
