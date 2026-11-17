import importlib.util
import json
import os
from contextlib import nullcontext
from pathlib import Path
import sys
import threading
from types import SimpleNamespace

import pytest

ROOT = Path(os.environ.get('ARGUS_CANDIDATE', str(Path(__file__).resolve().parents[1])))
sys.path.insert(0, os.environ.get('ARGUS_REPO', str(ROOT)))


def load(name):
    spec = importlib.util.spec_from_file_location('api.' + name, ROOT / 'api' / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_native_completion_projects_actual_models_and_retains_native_text(tmp_path, monkeypatch):
    from api import config
    monkeypatch.setattr(config, 'STATE_DIR', tmp_path)
    bridge = load('opencode_argus_bridge')
    monkeypatch.setitem(sys.modules, 'api.opencode_argus_bridge', bridge)
    runtime = load('opencode_runtime')
    path = bridge._receipt('stream')
    path.parent.mkdir()
    payload = {'state': 'completed', 'ok': True, 'correlation_id': 'real-corr', 'reply': 'Verified route',
               'map_view_model': {'schema': 'argus.map_view_model.v1', 'destination': {'label': 'Auburn'}},
               'calendar_evidence': {'coverage_complete': False, 'event_count': 0},
               'trip_plan_view_model': {'categories': [{'category': 'fuel'}]}}
    path.write_text(json.dumps(payload))
    rows = runtime.argus_source_messages([{'role': 'assistant', 'content': 'Model narrative'}], 'stream')
    assert len(rows) == 1
    assert rows[0]['opencode_native_messages'][0]['content'] == 'Model narrative'
    assert rows[-1]['map_view_model'] == payload['map_view_model']
    assert rows[-1]['calendar_evidence']['coverage_complete'] is False
    assert rows[-1]['trip_plan_view_model'] == payload['trip_plan_view_model']
    assert rows[-1]['_correlation_id'] == 'real-corr'
    assert rows[-1]['suppress_speech'] is False
    assert rows[-1]['voice_personality'] == 'argus'
    assert rows[-1]['tts_voice_profile'] == 'argus_alistar'
    assert runtime.argus_source_messages(rows[:1], 'other') == rows[:1]
    mixed = runtime.argus_source_messages([{'role': 'assistant', 'content': 'Other tool answer'}], 'stream', [{'name': 'office_planner_read'}])
    assert mixed[0]['content'] == 'Other tool answer'
    assert mixed[-1]['map_view_model'] == payload['map_view_model']


def test_handoff_is_bound_to_owner_turn_and_not_replayed(tmp_path, monkeypatch):
    from api import config, models, opencode_nats_bridge, profiles, routes, argus_route
    from api.opencode_transport import OpenCodeProcess
    bridge = load('opencode_argus_bridge')
    monkeypatch.setattr(config, 'STATE_DIR', tmp_path)
    agent = object.__new__(OpenCodeProcess)
    agent.native_session_id = 'ses_native'
    agent.session_id = 'gui'
    session = SimpleNamespace(active_stream_id='stream', profile='biggy',
                              pending_user_message='Ask ARGUS to map Jordan Hare and check my calendar')
    monkeypatch.setattr(config, 'AGENT_INSTANCES', {'stream': agent})
    monkeypatch.setattr(config, 'CANCEL_FLAGS', {'stream': threading.Event()})
    monkeypatch.setattr(config, '_get_session_agent_lock', lambda _: nullcontext())
    monkeypatch.setattr(models, 'get_session', lambda _: session)
    monkeypatch.setattr(opencode_nats_bridge, '_active_owner', lambda *args, **kwargs: ('owner', 'cookie'))
    monkeypatch.setattr(profiles, 'profile_scope_for_detached_worker', lambda *args: nullcontext())
    monkeypatch.setattr(argus_route, 'argus_pa_core_enabled', lambda: True)
    calls = []
    def route(objective, **kwargs):
        calls.append((objective, kwargs))
        return {'ok': True, 'reply': 'Source answer', 'map_view_model': {'available': True}}
    monkeypatch.setattr(routes, '_run_argus_with_transport_fallback', route)
    first = bridge.travel_read('ses_native', 'secret', None)
    assert bridge.travel_read('ses_native', 'secret', None) == first
    assert len(calls) == 1
    assert calls[0][0] == session.pending_user_message
    assert calls[0][1]['session_id'] == 'gui'
    assert calls[0][1]['pa_core_enabled'] is True
    session.active_stream_id = 'different'
    with pytest.raises(PermissionError):
        bridge.travel_read('ses_native', 'secret', None)
    session.active_stream_id = 'stream'
    config.CANCEL_FLAGS['stream'].set()
    with pytest.raises(PermissionError):
        bridge.travel_read('ses_native', 'secret', None)


def test_uncertain_result_does_not_replay_or_claim_completion(tmp_path, monkeypatch):
    from api import config
    monkeypatch.setattr(config, 'STATE_DIR', tmp_path)
    bridge = load('opencode_argus_bridge')
    path = bridge._receipt('stream')
    path.parent.mkdir()
    path.write_text(json.dumps({'state': 'unknown', 'ok': False, 'correlation_id': 'corr'}))
    message = bridge.completion_message('stream')
    assert message['delivery_state'] == 'delivery_uncertain'
    assert 'map_view_model' not in message
    assert 'verified results' in message['content']


def test_signed_owner_failure_never_reaches_handoff(monkeypatch):
    from api import opencode_nats_bridge
    bridge = load('opencode_argus_bridge')
    def denied(*args, **kwargs):
        raise PermissionError('owner expired')
    monkeypatch.setattr(opencode_nats_bridge, '_active_owner', denied)
    with pytest.raises(PermissionError, match='owner expired'):
        bridge.travel_read('ses_native', 'wrong-secret', None)


def test_model_summary_omits_geometry_but_retains_all_categories_and_date_truth(tmp_path, monkeypatch):
    from api import config
    monkeypatch.setattr(config, 'STATE_DIR', tmp_path)
    bridge = load('opencode_argus_bridge')
    model = {'available': True, 'origin': {'label': 'Lynn Haven'}, 'destination': {'label': 'Jordan-Hare'},
             'route': {'distance_m': 311412, 'duration_min': 230.4,
                       'geometry': {'coordinates': [[-85.6, 30.2]] * 20000}}}
    categories = [{'category': name, 'available': True, 'notice': 'Public listings only',
                   'options': [{'name': name+' one', 'address': 'one'}, {'name': name+' two', 'address': 'two'}]}
                  for name in ('lodging', 'meals', 'entertainment', 'fuel')]
    payload = {'ok': True, 'state': 'completed', 'reply': 'Lodging-only paraphrase', 'correlation_id': 'corr',
               'map_view_model': model, 'trip_plan_view_model': {'categories': categories},
               'calendar_evidence': {'ok': False, 'outcome': 'date_required', 'window': None,
                                     'event_count': 0, 'spoken': 'What date or travel window should I check?'}}
    compact = bridge.model_summary(payload)
    assert len(json.dumps(compact)) < 4500
    assert 'geometry' not in json.dumps(compact)
    assert [(c['category'], c['option_count']) for c in compact['categories']] == [(c['category'], 2) for c in categories]
    assert compact['calendar']['outcome'] == 'date_required'
    assert compact['calendar']['window'] is None
    assert 'What date' in compact['summary']
    assert 'clear' not in compact['summary']
    path = bridge._receipt('stream')
    path.parent.mkdir()
    path.write_text(json.dumps(payload))
    rendered = bridge.completion_message('stream')
    assert rendered['map_view_model'] == model
    assert rendered['trip_plan_view_model']['categories'] == categories
    assert all(('2 '+c['category']) in rendered['content'] for c in categories)


def test_source_summary_keeps_verified_calendar_window_and_conflicts():
    bridge = load('opencode_argus_bridge')
    result = {'ok': True, 'state': 'completed', 'correlation_id': 'corr',
              'map_view_model': {'available': True, 'route': {'distance_m': 1609.344, 'duration_min': 2}},
              'calendar_evidence': {'ok': True, 'outcome': 'conflicts',
                                    'window': {'start': '2026-11-07T00:00:00Z', 'end': '2026-11-08T00:00:00Z'},
                                    'event_count': 2, 'busy_event_count': 1, 'coverage': {'complete': True},
                                    'spoken': 'One busy calendar event in the November 7 window.'}}
    compact = bridge.model_summary(result)
    assert compact['calendar']['window'] == result['calendar_evidence']['window']
    assert compact['calendar']['busy_event_count'] == 1
    assert 'One busy calendar event' in compact['summary']
    assert '1.0 miles / 2.0 minutes' in compact['summary']
    assert 'Friday, November 6, 2026 at 6 PM to Saturday, November 7, 2026 at 6 PM Central time' in compact['summary']
    assert '2026-11-07T00:00:00Z' not in compact['summary']


def test_acknowledgement_emits_before_dispatch_and_honors_owner_silence(monkeypatch):
    from api import argus_route
    bridge = load('opencode_argus_bridge')
    monkeypatch.setattr(bridge, '_owner_turn_bound', lambda _: True)
    steps = []
    monkeypatch.setattr(argus_route, 'queue_biggy_austin_ack', lambda **kw: steps.append(('speech', kw)) or {'queued': True})
    ack = bridge.acknowledge_travel('Have ARGUS map a route to the next Auburn home game', 'stream', lambda *a: steps.append(('emit', a)))
    assert [row[0] for row in steps] == ['emit', 'speech']
    assert ack['argus_ack'] and ack['_correlation_id'] == 'opencode-argus-stream'
    assert steps[0][1][0] == 'interim_assistant'
    steps.clear()
    quiet = bridge.acknowledge_travel('Ask ARGUS to map a route. No voice or TTS playback.', 'quiet', lambda *a: steps.append(('emit', a)))
    assert len(steps) == 1 and quiet['tts_ack']['queued'] is False
    assert bridge.acknowledge_travel('Read my Office Planner', 'other', lambda *a: None) is None
    monkeypatch.setattr(bridge, '_owner_turn_bound', lambda _: False)
    assert bridge.acknowledge_travel('Have ARGUS map a route', 'unsigned', lambda *a: pytest.fail('unsigned ack')) is None


def test_source_publication_uses_existing_alistar_once_before_native_final(tmp_path, monkeypatch):
    from api import config, argus_route
    bridge = load('opencode_argus_bridge')
    monkeypatch.setattr(config, 'STATE_DIR', tmp_path)
    calls = []
    monkeypatch.setattr(argus_route, 'queue_argus_smedley_tts', lambda text, **kw: calls.append((text, kw)) or {'queued': True})
    payload = {'state':'completed', 'ok':True, 'correlation_id':'corr', 'voice_personality':'argus',
               'tts_voice_id':argus_route.argus_voice_id(), 'tts_voice_profile':'argus_alistar',
               'map_view_model':{'available':True, 'route':{'distance_m':1609.344,'duration_min':2}},
               'route_contract':{'calendar_window':{'expression':'matched Auburn Arkansas game: 2026-11-07'}},
               'calendar_evidence':{'spoken':'One busy event.', 'window':{'start':'2026-11-07T06:00:00Z','end':'2026-11-08T06:00:00Z'}}}
    path=bridge._receipt('stream');path.parent.mkdir();path.write_text(json.dumps(payload))
    emitted=[]
    assert bridge.publish_travel_result('stream', lambda *a: emitted.append(a), lambda: True)
    assert emitted[0][0]=='interim_assistant' and 'Event: Auburn Arkansas game on Saturday, November 7, 2026' in emitted[0][1]['text']
    assert calls[0][1]['voice_id']==argus_route.argus_voice_id()
    assert calls[0][1]['correlation_id']=='corr'
    assert not calls[0][1].get('wait_ack_correlation_id'), 'no wait on nonexistent/failed ack completion'
    assert not bridge.publish_travel_result('stream', lambda *a: pytest.fail('duplicate source'), lambda: True)
    assert len(calls)==1
    final=bridge.completion_message('stream')
    assert final['tts_voice_id']==argus_route.argus_voice_id() and final['tts_voice_profile']=='argus_alistar'
    assert final['voice_personality']=='argus' and final['dialog_speaker']=='argus'
    assert final['ask_argus_hard_bind'] and final['ask_jarvis_hard_bind'] and final['jarvis_response']
    assert final['server_spoken_text']==final['content'] and final['suppress_speech'] and final['argus_server_owned']
    assert not final['spoken_text'] and not final['spoken_reply'], 'already-open browser cannot synthesize duplicate final' 
    assert final['calendar_evidence']==payload['calendar_evidence']
    assert final['map_view_model']==payload['map_view_model']
    for state in ('unknown','completed'):
        payload.update(state=state,silence_requested=True);path.write_text(json.dumps(payload));emitted.clear();calls.clear()
        published=bridge.publish_travel_result('stream', lambda *a: emitted.append(a), lambda: True)
        assert published is (state=='completed') and calls==[]
    path.write_text(json.dumps(payload))
    assert not bridge.publish_travel_result('stream', lambda *a: pytest.fail('cancelled publish'), lambda: False)


def test_runtime_ack_reaches_stream_before_model_setup(monkeypatch):
    import queue
    from api import config, models, argus_route, opencode_recovery, run_journal, turn_journal, routes, clarify
    bridge=load('opencode_argus_bridge')
    monkeypatch.setitem(sys.modules,'api.opencode_argus_bridge',bridge)
    runtime=load('opencode_runtime')
    monkeypatch.setattr(bridge,'_owner_turn_bound',lambda _: True)
    monkeypatch.setattr(argus_route,'queue_biggy_austin_ack',lambda **kw:{'queued':False,'reason':'mocked_no_audio'})
    channel=queue.Queue()
    for name,value in {'STREAMS':{'stream':channel},'CANCEL_FLAGS':{'stream':threading.Event()},'AGENT_INSTANCES':{},'STREAM_PARTIAL_TEXT':{},'STREAM_REASONING_TEXT':{},'STREAM_LIVE_TOOL_CALLS':{},'STREAM_LAST_EVENT_ID':{}}.items():
        monkeypatch.setattr(config,name,value)
    sess=SimpleNamespace(profile='biggy',session_id='gui',active_stream_id='stream',pending_user_message='Have ARGUS map a route to the next Auburn home game',pending_started_at=1,pending_attachments=[],messages=[],tool_calls=[],save=lambda:None)
    monkeypatch.setattr(models,'get_session',lambda _:sess)
    monkeypatch.setattr(routes,'_checkpoint_user_message_for_eager_session_save',lambda *a:None)
    monkeypatch.setattr(run_journal,'RunJournalWriter',lambda *a:SimpleNamespace(append_sse_event=lambda *a:{}))
    monkeypatch.setattr(turn_journal,'append_turn_journal_event_for_stream',lambda *a:None)
    monkeypatch.setattr(opencode_recovery,'update',lambda *a,**kw:None)
    monkeypatch.setattr(opencode_recovery,'worker_finished',lambda *a:None)
    monkeypatch.setattr(clarify,'clear_pending',lambda *a:None)
    checked=[]
    def settings(*a):
        event=channel.get_nowait()
        assert event[0]=='interim_assistant' and 'Argus' in event[1]['text']
        checked.append(True)
        raise RuntimeError('deliberately stop before model or transport; no audio')
    monkeypatch.setattr(runtime,'inherited_settings',settings)
    runtime.run_stream('gui',sess.pending_user_message,'unchanged-model','/tmp','stream')
    assert checked==[True]


def test_voice_turn_scope_survives_completion_but_stops_on_cancel_home_or_new_turn():
    bridge=load('opencode_argus_bridge');cancel=threading.Event()
    sess=SimpleNamespace(active_stream_id='stream',messages=[],_home_generation=1)
    assert bridge.source_turn_current(sess,'stream',cancel,1)
    sess.active_stream_id=None;sess.messages=[{'role':'assistant','_correlation_id':'opencode-argus-stream'}]
    assert bridge.source_turn_current(sess,'stream',cancel,1)
    sess.active_stream_id='new-stream';assert not bridge.source_turn_current(sess,'stream',cancel,1)
    sess.active_stream_id=None;sess._home_generation=2;assert not bridge.source_turn_current(sess,'stream',cancel,1)
    sess._home_generation=1;cancel.set();assert not bridge.source_turn_current(sess,'stream',cancel,1)


def test_completion_metadata_reaches_actual_browser_tts_selector(tmp_path, monkeypatch):
    import subprocess
    from api import config, argus_route
    bridge=load('opencode_argus_bridge');monkeypatch.setattr(config,'STATE_DIR',tmp_path)
    path=bridge._receipt('stream');path.parent.mkdir()
    path.write_text(json.dumps({'state':'completed','ok':True,'correlation_id':'corr','reply':'Verified ARGUS result',
        'voice_personality':'argus','dialog_speaker':'argus','tts_voice_id':argus_route.argus_voice_id(),'tts_voice_profile':'argus_alistar'}))
    final=bridge.completion_message('stream');fixture=tmp_path/'completion.json';fixture.write_text(json.dumps(final))
    harness=ROOT/'tests'/'opencode_argus_tts_selection.mjs'
    if not harness.exists():harness=ROOT/'test-tts-selection.mjs'
    result=subprocess.run(['node',str(harness),str(ROOT/'static'/'ui.js'),str(fixture)],capture_output=True,text=True)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('window,expected',[
    ({'start':'2026-11-07T06:00:00Z','end':'2026-11-08T06:00:00Z'},'Saturday, November 7, 2026, all day, Central time'),
    ({'time_min':'2026-11-01T05:00:00Z','time_max':'2026-11-02T06:00:00Z'},'Sunday, November 1, 2026, all day, Central time'),
    ({'start':'2026-03-08T06:00:00Z','end':'2026-03-09T05:00:00Z'},'Sunday, March 8, 2026, all day, Central time'),
    ({'start':'2026-11-02T00:00:00+00:00','end':'2026-11-09T00:00:00+00:00'},'Sunday, November 1, 2026 at 6 PM to Sunday, November 8, 2026 at 6 PM Central time'),
    ({'start':'2026-11-05T16:00:00Z','end':'2026-11-05T18:30:00Z'},'Thursday, November 5, 2026, 10 AM to 12:30 PM Central time'),
    ({'start':'2026-11-05T06:00:00Z','end':'2026-11-07T06:00:00Z'},'Thursday, November 5, 2026 through Friday, November 6, 2026, whole days, Central time'),
    ({'start':'2027-01-01T05:00:00Z','end':'2027-01-01T07:00:00Z'},'Thursday, December 31, 2026 at 11 PM to Friday, January 1, 2027 at 1 AM Central time'),
    ({'start':'2026-11-05T16:00:03.5Z','end':'2026-11-05T16:01:00Z'},'Thursday, November 5, 2026, 10:00:03.5 AM to 10:01 AM Central time'),
    ({'start':'bad','end':'2026-11-05T18:00:00Z'},None),
    ({'start':'2026-11-05T10:00:00','end':'2026-11-05T11:00:00'},None),
    ({'start':'2026-11-05T18:00:00Z','end':'2026-11-05T17:00:00Z'},None),
    ({'start':'2026-11-05T18:00:00Z','end':'2026-11-05T18:00:00Z'},None),
])
def test_calendar_window_display_keeps_exact_bounds(window,expected):
    bridge=load('opencode_argus_bridge')
    before=json.dumps(window,sort_keys=True)
    assert bridge.calendar_window_label(window)==expected
    assert json.dumps(window,sort_keys=True)==before


def test_source_and_completion_use_same_readable_window_without_mutating_receipt(tmp_path,monkeypatch):
    from api import config,argus_route
    monkeypatch.setattr(config,'STATE_DIR',tmp_path)
    bridge=load('opencode_argus_bridge')
    payload={'state':'completed','ok':True,'correlation_id':'corr','silence_requested':True,
             'map_view_model':{'available':True,'route':{'distance_m':1609.344,'duration_min':2}},
             'route_contract':{'calendar_window':{'expression':'matched Auburn Arkansas game: 2026-11-07'}},
             'calendar_evidence':{'ok':True,'window':{'start':'2026-11-05T06:00:00Z','end':'2026-11-06T06:00:00Z'},
                                  'busy_event_count':1,'spoken':'One busy event in the checked window.'}}
    original=json.dumps(payload,sort_keys=True)
    text=bridge.source_summary(payload)
    assert 'Event: Auburn Arkansas game on Saturday, November 7, 2026' in text
    assert 'Calendar checked: Thursday, November 5, 2026, all day, Central time' in text
    assert bridge.model_summary(payload)['calendar']['window']==payload['calendar_evidence']['window']
    assert json.dumps(payload,sort_keys=True)==original
    p=bridge._receipt('stream');p.parent.mkdir();p.write_text(json.dumps(payload))
    monkeypatch.setattr(argus_route,'queue_argus_smedley_tts',lambda *a,**kw:pytest.fail('silent request synthesized speech'))
    emitted=[];assert bridge.publish_travel_result('stream',lambda *x:emitted.append(x),lambda:True)
    assert emitted[0][1]['text']==text
    message=bridge.completion_message('stream')
    assert message['content']==text
    assert message['calendar_evidence']==payload['calendar_evidence']
    assert not bridge.publish_travel_result('stream',lambda *a:pytest.fail('duplicate transition'),lambda:True)
