from api.governed_presentation import attach_presentation_fields, governed_delivery_personality_from_planning


def test_verified_travel_cards_survive_fast_voice_persistence_boundary():
    cards={'schema':'jarvis.trip_plan_view_model.v1','categories':[{'category':'lodging','options':[{'title':'Hotel One'}]}]}
    source={'map_view_model':{'schema':'argus.map_view_model.v1'},'trip_plan_view_model':cards,'recommendation_view_model':cards['categories'][0]}
    saved={};attach_presentation_fields(saved,source)
    assert saved['trip_plan_view_model']==cards
    assert saved['recommendation_view_model']['options'][0]['title']=='Hotel One'


def test_travel_execution_actor_is_argus_but_calendar_remains_biggy():
    assert governed_delivery_personality_from_planning({'allowed_read_tools':['maps_read'],'structured_intent':{'kind':'game_trip_map_and_lodging'}})=='argus'
    assert governed_delivery_personality_from_planning({'allowed_read_tools':['web_research_read'],'structured_intent':{'kind':'trip_lodging_comparison'}})=='argus'
    assert governed_delivery_personality_from_planning({'allowed_read_tools':['calendar_read']})=='biggy'


def test_result_voice_follows_retained_actor_and_never_caller_voice_id():
    from api.biggy_realtime import result_voice_id, AUSTIN
    from api.argus_route import argus_voice_id
    assert result_voice_id({'voice_personality':'argus','voice_id':'arbitrary'})==argus_voice_id()
    assert result_voice_id({'voice_personality':'biggy','voice_id':'arbitrary'})==AUSTIN
    assert result_voice_id()==AUSTIN


def test_transcription_has_vocabulary_guidance_without_rewriting_transcript():
    import json
    from api.biggy_realtime import mint_token
    captured=[]
    class Reply:
        def __enter__(self):return self
        def __exit__(self,*args):pass
        def read(self,*args):return b'{"value":"fixture-only","expires_at":0}'
    def open_fake(req,timeout):
        captured.append(json.loads(req.data));return Reply()
    mint_token('fixture',opener=open_fake,key_reader=lambda _: 'fixture-only')
    trans=captured[0]['session']['audio']['input']['transcription']
    assert trans['language']=='en'
    for word in ('Biggy','ARGUS','accommodations','motels'): assert word in trans['prompt']


def test_poi_card_prefers_hotel_name_to_street_address():
    from api.argus_travel import _poi_card
    card=_poi_card({'geometry':{'coordinates':[-83.3,33.9]},'properties':{'name':'Named Hotel','full_address':'123 Main Street'}},location_label='Athens')
    assert card['name']=='Named Hotel'
    assert card['address']=='123 Main Street'


def test_trip_memory_includes_named_choices_from_all_travel_categories():
    from api.active_trip_context import active_trip_context
    from types import SimpleNamespace
    row={'role':'assistant','delivery_state':'completed','map_view_model':{'schema':'argus.map_view_model.v1','emitted_by':'A.R.G.U.S. PA Tool','available':True,'destination':{'label':'Athens'}},'trip_plan_view_model':{'categories':[{'category':'entertainment','options':[{'name':'Named Museum'}]}]}}
    result=active_trip_context(SimpleNamespace(messages=[row],session_id='sid'))
    assert result['discussed_options'][0]['options'][0]['name']=='Named Museum'


def test_handoff_receipt_is_published_before_native_callback(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import api.biggy_realtime as rt
    from api import biggy_sync_progress
    owner=rt.ConversationOwner();owner.lease={'sid':'receipt-fixture','token':'fixture','expires':owner.clock()+100,'turn':None,'transport':'browser'}
    monkeypatch.setattr(rt,'OWNER',owner)
    session=SimpleNamespace(session_id='receipt-fixture')
    def callback(request):
        ack=biggy_sync_progress.snapshot(session.session_id)['governed_quick_ack']
        assert ack['request_id']=='h_fixture'
        assert ack['spoken_text']=='Got it.'
        assert ack['native_admission_claimed'] is False
        assert list((tmp_path/'biggy-realtime-handoffs').glob('*.json'))
        return 'callback-reached'
    assert rt.handoff(None,session,{'request_id':'h_fixture','text':'Have ARGUS find hotels.','lease':'fixture'},state_dir=tmp_path,callback=callback,respond=lambda *a,**k:None)=='callback-reached'


def test_realtime_browser_and_pedal_advertise_governed_core_handoff():
    import json
    from api.biggy_realtime import mint_token
    for scope in ('biggy:fixture', 'biggy-pedal:fixture'):
        captured=[]
        class Reply:
            def __enter__(self):return self
            def __exit__(self,*args):pass
            def read(self,*args):return b'{"value":"fixture-only","expires_at":0}'
        def open_fake(req,timeout):
            captured.append(json.loads(req.data));return Reply()
        mint_token(scope,opener=open_fake,key_reader=lambda _: 'fixture-only')
        session=captured[0]['session']
        assert session['tool_choice']=='auto'
        assert [t['name'] for t in session['tools']]==['handoff_to_pa_core']
        from api.realtime_tool_plan import input_schema
        assert session['tools'][0]['parameters']=={'type':'object','properties':{'read_plan':input_schema()},'required':[],'additionalProperties':False}
        assert 'NO execution tools' not in session['instructions']


def test_physical_handoff_preserves_server_ack_transport(tmp_path,monkeypatch):
    from types import SimpleNamespace
    import api.biggy_realtime as rt
    from api.governed_quick_ack import resolve_governed_ack_delivery_lane_from_chat_body
    owner=rt.ConversationOwner()
    owner.lease={'sid':'physical-ack-fixture','token':'fixture','expires':owner.clock()+100,'turn':None,'transport':'physical_pedal'}
    monkeypatch.setattr(rt,'OWNER',owner)
    acknowledgments=[]
    monkeypatch.setattr('api.argus_route.queue_biggy_austin_ack',lambda **kw: acknowledgments.append(kw) or {'queued':True})
    def callback(request):
        assert acknowledgments==[{'correlation_id':'h_physical_fixture','spoken_text':'Got it.'}]
        assert request['message']=='Find accommodation for two people, three nights.'
        assert request['ptt_owned_tts'] is True
        assert request['voice_transport']=='jarvis_physical_pedal'
        assert resolve_governed_ack_delivery_lane_from_chat_body(request)=='smedley_server'
        return 'physical-transport-preserved'
    assert rt.handoff(None,SimpleNamespace(session_id='physical-ack-fixture'),{'request_id':'h_physical_fixture','text':'Find accommodation for two people, three nights.','lease':'fixture'},state_dir=tmp_path,callback=callback,respond=lambda *a,**k:None)=='physical-transport-preserved'
