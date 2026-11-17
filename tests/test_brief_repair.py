import json, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import pytest

NOW = datetime(2026, 10, 22, 17, tzinfo=timezone.utc)

def nhc(stamps=None):
    return {'activeStorms': [dict(id=ident, name=name, classification='STS', intensity='55', latitudeNumeric=38.7, longitudeNumeric=-68.3, movementDir=40, movementSpeed=13, lastUpdate=(stamps or [NOW, NOW])[i].isoformat()) for i, (ident, name) in enumerate([('al102026', 'Josephine'), ('ep222026', 'Vance')])]}

def test_nhc_preserves_basins_and_clocks():
    from api.pa_brief_tropical import project_nhc
    out = project_nhc(nhc(), NOW)
    assert out['coverage']['complete'] is True
    assert len([r for r in out['rows'] if r['source_id'].startswith('glass:tropical:active:')]) == 2
    assert all(b in str(out['rows']) for b in ['Atlantic', 'Eastern Pacific'])
    assert out['coverage']['nhc_fetched_at'] == NOW.isoformat()
    assert len(out['coverage']['advisory_clocks']) == 2

def test_empty_is_not_formation_all_clear():
    from api.pa_brief_tropical import project_nhc
    out = project_nhc({'activeStorms': []}, NOW)
    assert out['coverage']['complete']
    assert 'not_expected=None' in out['rows'][0]['text']
    assert 'active_cyclones_only' in out['rows'][0]['text']

@pytest.mark.parametrize('raw', [{}, {'activeStorms': None}, {'activeStorms': [{}]}, {'activeStorms': [nhc()['activeStorms'][0]] * 2}])
def test_malformed_never_all_clear(raw):
    from api.pa_brief_tropical import project_nhc
    with pytest.raises(ValueError): project_nhc(raw, NOW)

def test_stale_and_future_advisory():
    from api.pa_brief_tropical import project_nhc
    out = project_nhc(nhc([NOW - timedelta(hours=8), NOW]), NOW)
    assert not out['coverage']['complete']
    assert 'stale' in str(out['rows'])
    with pytest.raises(ValueError): project_nhc(nhc([NOW + timedelta(hours=1), NOW]), NOW)

def test_hal_projections_do_not_masquerade_build_as_nhc_clock():
    from api.pa_brief_public_sections import weather_station
    from api.pa_brief_hal_display import weather
    raw = json.loads((Path(__file__).parent / 'hal-weather-before.json').read_text())
    built = datetime.fromisoformat(raw['updated'].replace('Z', '+00:00'))
    for fn in [weather_station, weather]:
        out = fn(raw, built)
        assert any(r['source_id'] == 'glass:tropical:summary' for r in out['rows'])
        assert not out['coverage']['tropical_covered']
        assert 'qualified=False' in str(out['rows'])

def config(tmp_path):
    from api.pa_brief_http import PreviewConfig, COMPLETED_ROUTINE
    home = tmp_path / 'biggy'; root = home / 'webui-state'; root.mkdir(parents=True)
    c = PreviewConfig(home, root, 'biggy', COMPLETED_ROUTINE); c.directory.mkdir(mode=0o700)
    return c

def test_saved_partial_and_latest_attempt_separate(tmp_path):
    from api.pa_brief_auto_prepare import today_brief_status
    from api.pa_brief_current_refresh import _save, _empty, _path
    c = config(tmp_path); v = _empty(c); ids = [str(uuid.uuid4()) for _ in range(2)]
    for i, rid in enumerate(ids): v['intents'][rid] = {'local_date': '2026-10-22', 'reserved_at': (NOW - timedelta(hours=3-i)).isoformat(), 'session_id': str(i)}
    v['revisions'][ids[0]] = {'body': json.dumps({'source_complete': False}), 'committed_at': (NOW - timedelta(hours=3)).isoformat()}
    _save(_path(c), v)
    out = today_brief_status(c, SimpleNamespace(now=lambda: NOW))
    assert out['committed_request_id'] == ids[0]
    assert out['saved_readiness'] == 'partial'
    assert out['readiness'] == 'uncertain'
    assert out['blocked_request_id'] == ids[1]

def test_start_failure_requires_absent_native_request(tmp_path):
    from api.pa_brief_current_refresh import record_start_failure, _empty, _save, _path, lookup_current_refresh, canonical_hash
    c = config(tmp_path); rid = str(uuid.uuid4()); sid = 'fixture'; v = _empty(c)
    intent = dict(request_id=rid, session_id=sid, profile='biggy', local_date='2026-10-22', reserved_at=NOW.isoformat())
    intent['input_hash'] = canonical_hash({k: intent[k] for k in ['request_id', 'session_id', 'profile', 'local_date']})
    v['intents'][rid] = intent; _save(_path(c), v)
    with patch('api.biggy_gpt_readiness.scope_readiness', return_value=dict(request_absent=True, clean=True, reason='ready')):
        result = record_start_failure(c, rid, sid, ValueError('workspace_core_request_mismatch'))
        assert result['state'] == 'collection_failed' and result['execution'] == 'not_started'
        assert result['error_code'] == 'workspace_core_request_mismatch'
        assert lookup_current_refresh(c, rid)['error_code'] == result['error_code']
    with patch('api.biggy_gpt_readiness.scope_readiness', return_value=dict(request_absent=False, clean=False, reason='request_already_reserved')):
        with pytest.raises(ValueError): record_start_failure(c, rid, sid, ValueError('fixture'))

@pytest.mark.parametrize('result', [dict(backend='gpt', delivery_state='core_governance_unconfirmed', brief_error_code='core_capabilities_invalid'), ValueError('workspace_core_request_mismatch')])
def test_collect_captures_callback_exception_or_returned_refusal(tmp_path,result):
    import sys
    from api.pa_brief_http import collect_current_refresh
    c=config(tmp_path);rid=str(uuid.uuid4());sid='fixture';session=SimpleNamespace(session_id=sid,profile='biggy',messages=[])
    def call(*a,**k):
        if isinstance(result,Exception):raise result
        return result
    failure=dict(state='collection_failed',execution='not_started',error_type='ValueError',error_code='fixture')
    profiles=SimpleNamespace(get_active_profile_name=lambda:'biggy')
    with patch.dict(sys.modules,{'api.profiles':profiles}),patch('api.core_record_orchestration.retained_record_result',return_value=None),patch('api.pa_brief_current_refresh.record_start_failure',return_value=failure) as record:
        out=collect_current_refresh(c,dict(mode='current_refresh',request_id=rid,session_id=sid),session_loader=lambda _:session,core_voice=call,reserve=lambda *a,**k:dict(owned=True,intent=dict(request_id=rid,session_id=sid,profile='biggy',local_date='2026-10-22')))
        assert out==failure
        assert str(record.call_args.args[-1]) in ['core_capabilities_invalid','workspace_core_request_mismatch']


def test_no_reclassification_when_native_execution_exists(tmp_path):
    import sys
    from api.pa_brief_http import collect_current_refresh
    c=config(tmp_path);rid=str(uuid.uuid4());sid='fixture';session=SimpleNamespace(session_id=sid,profile='biggy',messages=[])
    with patch.dict(sys.modules,{'api.profiles':SimpleNamespace(get_active_profile_name=lambda:'biggy')}),patch('api.core_record_orchestration.retained_record_result',return_value=None),patch('api.pa_brief_current_refresh.record_start_failure',side_effect=ValueError('brief_start_failure_native_outcome_uncertain')):
        out=collect_current_refresh(c,dict(mode='current_refresh',request_id=rid,session_id=sid),session_loader=lambda _:session,core_voice=lambda *a,**k:dict(backend='gpt',delivery_state='core_governance_unconfirmed'),reserve=lambda *a,**k:dict(owned=True,intent=dict(request_id=rid,session_id=sid,profile='biggy',local_date='2026-10-22')))
        assert out['state']=='collection_uncertain'and out['execution']=='unknown'


def test_reader_retains_nhc_when_local_weather_unavailable_and_calls_once():
    import asyncio
    from api.pa_brief_public_readers import build_public_readers
    from api.core_brief_source import SOURCE_CONTRACTS
    calls=[];rid=str(uuid.uuid4())
    request=dict(namespace='daily_brief',operation='current_refresh',profile='biggy',session_id='fixture',timezone='America/Chicago',request_id=rid,refresh_id=rid,operation_id='fixture',source_contracts=SOURCE_CONTRACTS)
    def source():calls.append('nhc');return nhc(),NOW
    def missing():raise ValueError('fixture_local_unavailable')
    readers=build_public_readers(request,profile='biggy',session_id='fixture',verify_disposition=lambda _:True,clients_factory=lambda:dict(station=missing,forecast=missing,tropical=source))
    out=asyncio.run(readers['weather']())
    assert len([r for r in out['rows']if r['source_id'].startswith('glass:tropical:active:')])==2
    assert not out['coverage']['complete']
    assert out['coverage']['tropical_covered']
    assert asyncio.run(readers['weather']())['state']=='unavailable'
    assert calls==['nhc']


def test_reader_denied_grant_never_constructs_clients_or_reads_nhc():
    from api.pa_brief_public_readers import build_public_readers
    from api.core_brief_source import SOURCE_CONTRACTS
    rid=str(uuid.uuid4());request=dict(namespace='daily_brief',operation='current_refresh',profile='biggy',session_id='fixture',timezone='America/Chicago',request_id=rid,refresh_id=rid,operation_id='fixture',source_contracts=SOURCE_CONTRACTS)
    with pytest.raises(ValueError):build_public_readers(request,profile='biggy',session_id='fixture',verify_disposition=lambda _:False,clients_factory=lambda:pytest.fail('client construction before grant'))


def test_newer_explicit_success_owns_status_without_replaying_old_uncertain(tmp_path):
    from api.pa_brief_auto_prepare import today_brief_status
    from api.pa_brief_current_refresh import _save,_empty,_path
    c=config(tmp_path);v=_empty(c);old,new=str(uuid.uuid4()),str(uuid.uuid4())
    v['intents']={old:dict(local_date='2026-10-22',reserved_at=(NOW-timedelta(hours=1)).isoformat()),new:dict(local_date='2026-10-22',reserved_at=NOW.isoformat())}
    v['revisions'][new]={'body':json.dumps({'source_complete':False}),'committed_at':NOW.isoformat()};_save(_path(c),v)
    out=today_brief_status(c,SimpleNamespace(now=lambda:NOW))
    assert out['readiness']=='partial'and out['committed_request_id']==new
    assert out['blocked_request_id'] is None
    assert old in json.loads(_path(c).read_text())['intents']


def test_brief_keeps_original_governance_error_code_without_changing_other_lanes():
    from api.biggy_voice_route import request_fast_voice_reply
    callbacks={k:lambda *a,**kw:None for k in ['admission','disposition','native_output']}
    with patch('api.biggy_gpt.enabled',return_value=True),patch('api.native_gpt_entry.run_core_admitted_native_call',side_effect=ValueError('core_capabilities_invalid')):
        out=request_fast_voice_reply('Collect a current Daily Brief',conversation_request_id='fixture',conversation_scope='biggy:fixture',system_context='Daily Brief current_refresh 2026-10-22',core_governance=callbacks)
        assert out['brief_error_code']=='core_capabilities_invalid'
        other=request_fast_voice_reply('hello',conversation_request_id='fixture',conversation_scope='biggy:fixture',core_governance=callbacks)
        assert 'brief_error_code'not in other


@pytest.mark.parametrize('script',['test_brief_projection.cjs','test_brief_failure_ui.cjs'])
def test_browser_projection_and_failed_start_controls(script):
    import shutil,subprocess
    node=shutil.which('node')
    if not node:pytest.skip('Node is required for isolated DOM regression')
    subprocess.run([node,str(Path(__file__).parent/script)],check=True,capture_output=True,text=True,timeout=15)


def test_unapproved_gate_directory_does_not_intercept_production(tmp_path):
    import sys
    from api.biggy_gpt import request_gpt_reply
    home=tmp_path/'biggy';(home/'webui-state/security-gate').mkdir(parents=True)
    profiles=SimpleNamespace(get_active_profile_name=lambda:'biggy',get_active_hermes_home=lambda:home)
    with patch.dict(sys.modules,{'api.profiles':profiles}),patch('api.biggy_gpt.enabled',return_value=True),patch('api.security_gate.outbound.PRODUCTION_OUTBOUND_ENABLED',False),patch('api.security_gate.local_reply.route',side_effect=AssertionError('Unapproved interception')):
        out=request_gpt_reply([{'role':'user','content':'Synthetic fixture'}],request_id='fixture',conversation_scope='biggy:fixture',state_dir=tmp_path/'native-state',rpc_factory=lambda:pytest.fail('No provider request permitted in fixture'))
        assert out['delivery_state']!='privacy_gate_held'
        assert (tmp_path/'native-state').exists()
