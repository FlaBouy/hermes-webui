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
