import importlib.util
from pathlib import Path
import plistlib
import subprocess
import os
import time
import pytest


def load_module():
    p=Path(__file__).parents[1]/'api'/'managed_launchagents.py'
    spec=importlib.util.spec_from_file_location('managed_launchagents_under_test',p)
    mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod)
    return mod

@pytest.fixture
def service(tmp_path):
    m=load_module()
    plist=tmp_path/'publisher.plist'
    plist.write_bytes(plistlib.dumps({'Label':'test.publisher','ProgramArguments':['/bin/true'],'StartInterval':5}))
    snap=tmp_path/'snapshot.db';snap.write_bytes(b'snapshot')
    log=tmp_path/'publisher.log';log.write_text('published 2026-10-22T10:49:43Z via venv-python bridge\n')
    s={'id':'launchagent:test.publisher','label':'test.publisher','name':'Publisher','owner_profile':'default','plist':str(plist),'snapshot':str(snap),'log':str(log),'stale_after_seconds':60}
    return m,s


def completed(args,code=0,out='',err=''):
    return subprocess.CompletedProcess(args,code,out,err)

def test_status_is_real_service_and_freshness(service):
    m,s=service
    m._run=lambda args: completed(args,out='state = not running\nruns = 15\nlast exit code = 0\n')
    row=m.status(s,'biggy')
    assert row['state']=='scheduled' and row['read_only'] is True
    assert row['snapshot_fresh'] is True and row['service_runs']==15
    assert row['last_exit_code']==0 and row['kind']=='launchagent'
    assert row['next_run_at'] is None

def test_stale_snapshot_is_not_green(service):
    m,s=service
    os.utime(s['snapshot'],(time.time()-180,time.time()-180))
    m._run=lambda args: completed(args,out='state = not running\nlast exit code = 0\n')
    row=m.status(s,'default')
    assert row['state']=='needs_attention' and row['snapshot_fresh'] is False

def test_permission_failure_is_unknown_not_paused(service):
    m,s=service
    m._run=lambda args: completed(args,code=1,err='Operation not permitted')
    row=m.status(s,'default')
    assert row['state']=='unknown' and row['enabled'] is None
    assert 'Operation not permitted' in row['last_error']

def test_nonzero_exit_is_error_even_fresh_snapshot(service):
    m,s=service
    m._run=lambda args: completed(args,out='state = not running\nlast exit code = 1\n')
    row=m.status(s,'default')
    assert row['state']=='needs_attention' and row['last_exit_code']==1

def test_controls_reject_foreign_owner_before_launchctl(service):
    m,s=service
    m._run=lambda args: pytest.fail('foreign owner executed launchctl')
    with pytest.raises(PermissionError):m.control(s,'biggy','pause')

def test_repeated_controls_idempotent_and_no_duplicate_producer(service):
    m,s=service;loaded=True;commands=[]
    def run(args):
        nonlocal loaded
        commands.append(args)
        if args[0]=='print':
            return completed(args,out='state = not running\nlast exit code = 0\n') if loaded else completed(args,code=113,err='Could not find service "test.publisher" in domain for user gui: 502')
        if args[0]=='bootout':loaded=False
        elif args[0]=='bootstrap':loaded=True
        return completed(args)
    m._run=run
    for _ in range(2):assert m.control(s,'default','pause')['state']=='paused'
    for _ in range(2):assert m.control(s,'default','resume')['state']=='scheduled'
    for _ in range(2):assert m.control(s,'default','run')['enabled'] is True
    assert sum(c[0]=='bootstrap' for c in commands)==1
    assert sum(c[0]=='bootout' for c in commands)==1
    assert all('-k' not in c for c in commands)

def test_control_failure_reports_error(service):
    m,s=service
    def run(args):
        return completed(args,out='state = not running\nlast exit code = 0\n') if args[0]=='print' else completed(args,code=1,err='permission denied')
    m._run=run
    with pytest.raises(RuntimeError,match='permission denied'):m.control(s,'default','pause')

def test_invalid_action_or_changed_label_fails_closed(service):
    m,s=service
    with pytest.raises(ValueError):m.control(s,'default','delete')
    s['label']='another.service'
    with pytest.raises(ValueError):m.status(s,'default')


def test_executor_monitor_only_denies_all_actions_without_side_effects(service):
    m,s=service
    s.update(observer='operator_executor',control_actions=[])
    m._run=lambda args: pytest.fail('monitor-only service reached launchctl')
    for action in ('pause','resume','run'):
        with pytest.raises(PermissionError):m.control(s,'default',action)


def executor_fixture(service,tmp_path,content):
    m,s=service
    s.pop('snapshot');s.update(observer='operator_executor',control_actions=[],queue_roots=[str(tmp_path/'dashboard')])
    Path(s['log']).write_text(content)
    root=tmp_path/'dashboard/data/kanban'
    for kind in ('operator-actions','operator-acks'):
        for state in ('pending','processed'):(root/kind/state).mkdir(parents=True)
    (root/'operator-actions/pending/a.json').write_text('{}')
    (root/'operator-acks/pending/a.json').write_text('{}')
    m._run=lambda args:completed(args,out='state = not running\nlast exit code = 0\n')
    return m,s


def test_executor_failed_pass_overrides_wrapper_exit_zero(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'2026-10-22T11:19:59Z executor pass dashboard=x\n2026-10-22T11:20:02Z ERROR FAIL action a request=a task=t_12345678: cannot archive\ndone processed=0 executed=0 no_hermes=0 skipped=539 failed=5\n2026-10-22T11:20:47Z executor exit=1 (failed requests left pending)\n')
    row=m.status(s,'default')
    assert row['last_exit_code']==0 and row['state']=='needs_attention'
    assert row['application_status']=='Failed actions'
    assert row['executor_last_summary']['failed']==5
    assert row['queue_counts']['operator-actions/pending']==1
    assert row['queue_counts']['operator-acks/pending']==1
    assert row['log_bytes']>0 and row['snapshot_fresh'] is None


def test_executor_missing_completed_summary_is_unknown(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'2026-10-22T11:19:59Z executor pass dashboard=x\n')
    row=m.status(s,'default')
    assert row['application_status']=='Unknown' and row['state']=='needs_attention'


def test_executor_current_failures_not_hidden_by_prior_success(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'done processed=1 executed=1 no_hermes=0 skipped=0 failed=0\n2026-10-22T11:21:00Z executor pass dashboard=x\n2026-10-22T11:21:02Z ERROR FAIL action a request=a task=t_12345678: cannot archive\n')
    row=m.status(s,'default')
    assert row['application_status']=='Failed actions' and row['state']=='needs_attention'


def test_executor_previous_failures_do_not_override_latest_success(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'2026-10-22T11:21:02Z ERROR FAIL action a request=a task=t_12345678: cannot archive\ndone processed=1 executed=1 no_hermes=0 skipped=0 failed=0\n')
    row=m.status(s,'default')
    assert row['application_status']=='Completed pass' and row['state']=='scheduled'


def test_executor_missing_queue_is_error_not_zero(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'done processed=0 executed=0 no_hermes=0 skipped=0 failed=0\n')
    s['queue_roots']=[str(tmp_path/'missing')]
    row=m.status(s,'default')
    assert row['queue_counts'] is None and 'Queue root unavailable' in row['last_error']


def test_json_publisher_rejects_stale_embedded_time_even_fresh_file(service):
    import json
    m,s=service
    s.update(observer='json_publisher',output_schema='fleet_worker_pool_v1')
    Path(s['snapshot']).write_text(json.dumps({'schema':'fleet_worker_pool_v1','updated':'2020-01-01T00:00:00Z','observed':True}))
    m._run=lambda args:completed(args,out='state = not running\nlast exit code = 0\n')
    row=m.status(s,'default')
    assert row['snapshot_fresh'] is False and row['state']=='needs_attention'


def test_json_publisher_schema_and_missing_time_fail_closed(service):
    import json
    m,s=service
    s.update(observer='json_publisher',output_schema='fleet_worker_pool_v1')
    m._run=lambda args:completed(args,out='state = not running\nlast exit code = 0\n')
    for data in ({'schema':'wrong'},{'schema':'fleet_worker_pool_v1','observed':True}):
        Path(s['snapshot']).write_text(json.dumps(data))
        row=m.status(s,'default')
        assert row['state']=='needs_attention' and row['snapshot_fresh'] is False


def test_gpt_partial_source_coverage_is_explicit(service):
    import json,datetime
    m,s=service
    s.update(observer='json_publisher',output_schema='fleet_agent_projection_v1')
    Path(s['snapshot']).write_text(json.dumps({'schema':'fleet_agent_projection_v1','updated':datetime.datetime.now(datetime.timezone.utc).isoformat(),'observed':True,'totals':{'agents':29,'attention':1,'sources_live':1,'sources_expected':5}}))
    m._run=lambda args:completed(args,out='state = not running\nlast exit code = 0\n')
    row=m.status(s,'default')
    assert row['snapshot_fresh'] is True and row['application_status']=='Published; partial source coverage'
    assert row['application_counts']['attention']==1


def test_executor_queue_scan_is_bounded(service,tmp_path):
    m,s=executor_fixture(service,tmp_path,'done processed=0 executed=0 no_hermes=0 skipped=0 failed=0\n')
    s['queue_entry_limit']=2
    root=tmp_path/'dashboard/data/kanban/operator-actions/pending'
    for name in ['b.json','c.json','d.json']:(root/name).write_text('{}')
    row=m.status(s,'default')
    assert row['queue_counts']['operator-actions/pending']=='at least 2 (scan capped)'

@pytest.mark.parametrize('out,expected', [('state = running\n','running'),('state = not running\n','idle')])
def test_unreviewed_service_unknown_outcome_no_raw_logs(service,out,expected):
    m,s=service;s.pop('snapshot');s.update(observer='service_only',control_actions=[],show_log_tail=False)
    plist=Path(s['plist']);plist.write_bytes(plistlib.dumps({'Label':s['label'],'RunAtLoad':True}))
    m._run=lambda args:completed(args,out=out+'last exit code = 0\n')
    m._tail=lambda *a,**kw:pytest.fail('Unreviewed log contents were read')
    row=m.status(s,'default')
    assert row['state']==expected and row['application_status'].startswith('Unknown')
    assert row['snapshot_fresh'] is None and row['log_bytes']>0 and row['log_tail']==''
    assert row['control_actions']==[] and 'at load' in row['schedule_display']


def test_missing_generic_log_does_not_imply_application_failure(service):
    m,s=service;s.pop('snapshot');s.pop('log');s.update(observer='service_only',control_actions=[])
    m._run=lambda args:completed(args,out='state = running\n')
    row=m.status(s,'default')
    assert row['state']=='running' and row['last_status']=='unknown'
    assert row['application_status'].startswith('Unknown') and row['last_error'] is None
    assert 'unavailable' in row['log_observation']


def test_not_loaded_is_not_user_paused_for_unreviewed_service(service):
    m,s=service;s.pop('snapshot');s.update(observer='service_only',control_actions=[])
    m._run=lambda args:completed(args,code=113,err='Could not find service')
    row=m.status(s,'default')
    assert row['state']=='not_loaded' and row['enabled'] is False
    assert row['application_status'].startswith('Unknown')


def test_service_only_never_gets_controls_from_missing_or_erroneous_config(service):
    m,s=service;s.update(observer='service_only',control_actions=['run','pause','resume'])
    m._run=lambda args:pytest.fail('Unreviewed control executed')
    for action in ['run','pause','resume']:
        with pytest.raises(PermissionError):m.control(s,'default',action)


@pytest.mark.parametrize('plist,expected', [({'KeepAlive':True},'keep alive'),({'StartCalendarInterval':{'Hour':3}},'calendar'),({},'on demand')])
def test_schedule_does_not_invent_cadence(service,plist,expected):
    m,s=service
    assert expected in m._schedule_display(plist)


def test_large_registry_and_visibility_isolation(service,tmp_path,monkeypatch):
    import json
    import api.config
    m,s=service
    services=[dict(s,id='launchagent:test.'+str(i),label='test.'+str(i),owner_profile='biggy' if i==0 else 'default') for i in range(53)]
    monkeypatch.setattr(api.config,'STATE_DIR',tmp_path)
    (tmp_path/'managed-launchagents.json').write_text(json.dumps({'services':services}))
    assert len(m.registrations())==53
    m.status=lambda s,active:{'id':s['id'],'owner':s['owner_profile'],'read_only':s['owner_profile']!=active}
    assert len(m.projected_rows('biggy',['biggy']))==1
    rows=m.projected_rows('biggy',['default','biggy'])
    assert len(rows)==53 and sum(r['read_only'] for r in rows)==52
