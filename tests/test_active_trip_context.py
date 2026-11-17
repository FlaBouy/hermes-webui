from types import SimpleNamespace
from api.native_owner_delivery_context import owner_visible_delivery_context_block


def trip_rows(destination='Sanford Stadium'):
    return [
        {'role':'user','content':'Have ARGUS map a route to '+destination+' for October 24. Two adults, under $200 per night.'},
        {'role':'assistant','content':'Route and hotel choices.', 'delivery_state':'completed',
         'biggy_native_request_id':'request-1', 'assistant_identity':'biggy',
         'map_view_model':{'schema':'argus.map_view_model.v1','emitted_by':'A.R.G.U.S. PA Tool','available':True,
                          'origin':{'label':'Lynn Haven, Florida'},'destination':{'label':destination}},
         'recommendation_view_models':[{'category':'lodging','options':[{'title':'Hotel One','address':'Main Street'},{'title':'Hotel Two','address':'Oak Street'}]}]},
        {'role':'user','content':'Prefer Hotel Two. We need free parking.'},
        {'role':'assistant','content':'I can compare the two options.'}]


def test_native_context_keeps_new_native_trip_and_owner_constraints():
    block=owner_visible_delivery_context_block(SimpleNamespace(messages=trip_rows(),session_id='trip-a'))
    assert 'ACTIVE TRIP CONTEXT' in block
    for text in ('Sanford Stadium','Lynn Haven','October 24','Two adults','under $200','Hotel Two','free parking'):
        assert text in block

from api.active_trip_context import active_trip_context, trip_followup_objective
from api.biggy_realtime import context_for
import json


def test_followups_bind_lodging_entertainment_and_option_selection():
    session=SimpleNamespace(messages=trip_rows(),session_id='trip-a')
    for text in ('What hotels are nearby?', 'What can we do Saturday night?', 'Compare the second option.', 'Book that hotel for two nights.'):
        assert trip_followup_objective(session,text).endswith(text)
    assert trip_followup_objective(session,'Tell me a story about a mouse') is None
    assert trip_followup_objective(SimpleNamespace(messages=[],session_id='other'),'What hotels are nearby?') is None


def test_same_trip_refresh_retains_preferences_and_options_after_reload():
    rows=trip_rows()
    rows.extend([{'role':'user','content':'What entertainment is nearby?'},dict(rows[1])])
    session=SimpleNamespace(**json.loads(json.dumps({'messages':rows,'session_id':'trip-a'})))
    context=active_trip_context(session)
    text=json.dumps(context)
    assert 'free parking' in text
    assert 'under $200' in text
    assert context['discussed_options'][0]['options'][1]['title']=='Hotel Two'
    voice=json.dumps(context_for(session))
    assert 'ACTIVE TRIP CONTEXT' in voice and 'free parking' in voice


def test_new_destination_and_cancel_do_not_inherit_previous_trip():
    session=SimpleNamespace(messages=trip_rows()+trip_rows('Grand Canyon'),session_id='trip-a')
    context=active_trip_context(session)
    assert context['destination']=='Grand Canyon'
    assert 'Sanford Stadium' not in json.dumps(context)
    session.messages.append({'role':'user','content':'Cancel this trip.'})
    assert active_trip_context(session) is None
    assert trip_followup_objective(session,'What hotels are nearby?') is None


def test_pending_or_failed_map_is_not_trip_memory():
    rows=trip_rows(); rows[1]['delivery_state']='failed'
    assert active_trip_context(SimpleNamespace(messages=rows,session_id='trip-a')) is None
