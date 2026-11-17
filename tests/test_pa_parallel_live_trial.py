import json,time
from types import SimpleNamespace
from api import pa_parallel_live_trial as live

def setup(monkeypatch,tmp_path):
    monkeypatch.setattr(live,'_root',lambda:tmp_path)
    (tmp_path/'control.json').write_text(json.dumps({'enabled':True,'session_id':'owner','expires_at':time.time()+100,'max_rounds':3}))
    import api.active_trip_context,api.biggy_owner_route_origin,api.pa_parallel_router_trial
    monkeypatch.setattr(api.active_trip_context,'active_trip_context',lambda s:{})
    monkeypatch.setattr(api.biggy_owner_route_origin,'extract_owner_supplied_origin',lambda m:None)
    monkeypatch.setattr(api.biggy_owner_route_origin,'resolve_explicit_owner_route_origin',lambda:{'label':'Lynn Haven'})
    calls=[]
    monkeypatch.setattr(live,'_POOL',SimpleNamespace(submit=lambda *args:calls.append('gpt')))
    monkeypatch.setattr(api.pa_parallel_router_trial,'route_local',lambda *a,**k:{'ok':True,'seconds':.01,'candidate':{'lane':'travel','needs_clarification':False,'tools':['maps','lodging'],'destination':'Stadium','followup':False}})
    return SimpleNamespace(session_id='owner',messages=[]),calls

def test_scope_and_writes_do_not_dispatch(monkeypatch,tmp_path):
    s,calls=setup(monkeypatch,tmp_path)
    assert live.try_turn(SimpleNamespace(session_id='other'),'map','a') is None
    assert live.try_turn(s,'book a hotel','b') is None
    control=json.loads((tmp_path/'control.json').read_text());control['expires_at']=0
    (tmp_path/'control.json').write_text(json.dumps(control))
    assert live.try_turn(s,'map to stadium','c') is None
    assert not calls

def test_three_rounds_dedupe_actor_and_parallel_start(monkeypatch,tmp_path):
    s,calls=setup(monkeypatch,tmp_path)
    import api.argus_travel
    def tools(**kw):
        assert calls[-1]=='gpt'
        calls.append('tools')
        return {'ok':True,'map_view_model':{'route':{'distance_m':1000}},'recommendation_view_models':[]}
    monkeypatch.setattr(api.argus_travel,'plan_trip',tools)
    for i in range(3):
        result=live.try_turn(s,'map to stadium',str(i))
        assert result['status']=='completed'
        assert result['routed']['voice_personality']=='argus'
    assert live.try_turn(s,'map to stadium','0')['status']=='routing_error'
    assert live.try_turn(s,'map to stadium','fourth') is None
    assert calls==['gpt','tools']*3

def test_uncertain_read_is_not_replayed(monkeypatch,tmp_path):
    s,calls=setup(monkeypatch,tmp_path)
    import api.argus_travel
    monkeypatch.setattr(api.argus_travel,'plan_trip',lambda **k:{'ok':False})
    assert live.try_turn(s,'map to stadium','a')['status']=='routing_error'
    assert live.try_turn(s,'map to stadium','a')['status']=='routing_error'
    assert calls==['gpt']
