import pytest
from api.realtime_tool_plan import validate, input_schema

def plan(tool='mail_read'):
    return {'read_objective':'Check my inbox','structured_intent':{'kind':'owner_read','needs_evidence':True,'write_requested':False},'allowed_read_tools':[tool]}

def test_direct_mail_plan_preserves_exact_owner_and_real_provenance():
    result=validate(plan(),'My actual question')
    assert result['owner_request_verbatim']=='My actual question'
    assert result['allowed_read_tools']==['mail_read']
    assert result['provenance']=='openai_realtime_tool_call'
    assert result['responding_assistant']=='biggy'

def test_writes_unknown_tools_and_scoped_record_aliases_are_rejected():
    for tool in ['send_mail','records_read','rag_read','memory_search']:
        with pytest.raises(ValueError):validate(plan(tool),'question')
    value=plan();value['structured_intent']['write_requested']=True
    with pytest.raises(ValueError):validate(value,'question')

def test_calendar_requires_real_bounded_window_and_timezone():
    with pytest.raises(ValueError):validate(plan('calendar_read'),'question')
    value=plan('calendar_read');value['calendar_window']={'time_min':'2026-10-17T00:00:00-05:00','time_max':'2026-10-18T00:00:00-05:00','timezone':'America/Chicago'}
    result=validate(value,'question')
    assert result['calendar_window']['timezone']=='America/Chicago'
    value['calendar_window']['time_max']='2026-12-18T00:00:00-06:00'
    with pytest.raises(ValueError):validate(value,'question')

def test_tool_schema_and_validation_offer_the_same_read_tools():
    from api.realtime_tool_plan import READ_TOOLS
    assert set(input_schema()['properties']['allowed_read_tools']['items']['enum'])==READ_TOOLS


def test_event_calendar_defers_only_with_maps_and_preserves_origin_override():
    raw=plan('maps_read');raw['read_objective']='Map the next Auburn football game and check calendar conflicts'
    raw['allowed_read_tools']=['maps_read','calendar_read']
    raw['route_parameters']={'destination':'next Auburn football game'}
    raw['calendar_window_resolution']='event_or_travel_date'
    checked=validate(raw,'Map the next Auburn game and check my calendar')
    assert checked['route_parameters']['origin']=='Lynn Haven, Florida'
    assert checked['calendar_window_resolution']=='event_or_travel_date' and 'calendar_window' not in checked
    assert checked['allowed_read_tools']==['maps_read','calendar_read']
    assert 'origin' not in raw['route_parameters'], 'caller not mutated'
    explicit=validate(raw,'Map from Atlanta, Georgia to the next Auburn game and check my calendar')
    assert explicit['route_parameters']['origin']=='Atlanta, Georgia'
    raw['route_parameters']['origin']='Denver, Colorado'
    assert validate(raw,'Map from Atlanta, Georgia to the next Auburn game')['route_parameters']['origin']=='Atlanta, Georgia'
    for change in [{'calendar_window':{'time_min':'invented'}},{'allowed_read_tools':['calendar_read']},{'calendar_window_resolution':'today'},{'allowed_read_tools':['maps_read','send_mail','calendar_read']}]:
        with pytest.raises(ValueError):validate({**raw,**change},'Map the next game')


def test_typed_origin_contract_preserves_standing_default_and_explicit_override():
    from api.argus_route_contract import route_endpoints
    assert route_endpoints('Map to the next Auburn game',{})[0]=='Lynn Haven, Florida'
    assert route_endpoints('Map from Atlanta, Georgia to the next Auburn game',{})[0]=='Atlanta, Georgia'
