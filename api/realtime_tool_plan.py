"""A model-selected read plan, not another inference or authorization layer."""
from copy import deepcopy

from api.biggy_gpt_governed_plan import DYNAMIC_TOOL_SPEC, validate_governed_read_plan

# These have existing authenticated PA executors. Scoped records and documents
# retain their existing source-selection contract; they are not generic aliases.
READ_TOOLS = frozenset({'calendar_read','mail_read','weather_read','web_research_read','maps_read','clock_read'})

def input_schema():
    schema = deepcopy(DYNAMIC_TOOL_SPEC['inputSchema'])
    schema['properties']['allowed_read_tools']['items']['enum'] = sorted(READ_TOOLS)
    schema['properties']['allowed_read_tools']['minItems'] = 1
    schema['properties']['clock_parameters']={'type':'object','additionalProperties':False,'properties':{'timezone':{'type':'string','minLength':1,'maxLength':100,'description':'IANA timezone; default America/Chicago unless Rick specifies another zone.'}},'required':['timezone']}
    schema['properties']['structured_intent']['properties']['write_requested']['enum'] = [False]
    for key in ('record_read','document_read','shared_call','notes_action','paperclip_plan'):
        schema['properties'].pop(key,None)
    schema['properties']['responding_assistant']={'type':'string','enum':['biggy'],
        'description':'Biggy owns and speaks personal-assistant reads. ARGUS engineering and RAG use their separate tools.'}
    schema['properties']['mail_parameters']={'type':'object','additionalProperties':False,
        'properties':{'query':{'type':'string','maxLength':200,'description':'Read-only Gmail search; default in:inbox newer_than:7d. Resolve sender or topic from the request.'},
                      'max_results':{'type':'integer','minimum':1,'maximum':10}},'required':['query','max_results']}
    schema['properties']['calendar_window_resolution']={'type':'string','enum':['event_or_travel_date'],
        'description':'For maps plus calendar when the owner has not supplied a resolved date: Resolve the event/venue/date from its existing verified source before calendar lookup. Omit calendar_window; never invent timestamps.'}
    calendar=schema['properties']['calendar_window']['properties']
    calendar['time_min']['description']='Inclusive start: ISO-8601 with seconds and explicit Z or UTC offset, e.g. YYYY-MM-DDTHH:MM:SS-06:00. A bare local time is invalid even when timezone is supplied.'
    calendar['time_max']['description']='Exclusive end: ISO-8601 with seconds and explicit Z or UTC offset. Must follow time_min by at most 31 days. Use the offset valid for the requested date.'
    calendar['timezone']['description']='Valid IANA timezone, e.g. America/Chicago; do not use CST/CDT abbreviations. This label does not replace timestamps with explicit offsets.'
    schema['properties']['route_parameters']['required']=['destination']
    schema['properties']['route_parameters']['properties']['origin']['description']='Default Lynn Haven, Florida unless the owner directs otherwise; explicit departure wins.'
    schema['properties']['route_parameters']['properties']['destination']['description']='Named destination or the owner\'s unresolved event objective, e.g. next Auburn football game. Resolve venue/home/away/date from verified evidence; do not ask the owner first.'
    return schema

def validate(raw, owner_text):
    if not isinstance(raw,dict) or set(raw)-set(input_schema()['properties']):
        raise ValueError('Unexpected read-plan fields.')
    intent=raw.get('structured_intent')
    if (not isinstance(intent,dict) or intent.get('write_requested') is not False
            or raw.get('shared_call') is not None or raw.get('notes_action') is not None):
        raise ValueError('Realtime tool plans are read-only; use the existing scoped native action path.')
    raw=deepcopy(raw)
    deferred=raw.pop('calendar_window_resolution',None)
    tools=raw.get('allowed_read_tools',[])
    if not isinstance(tools,list) or any(not isinstance(tool,str) for tool in tools):
        raise ValueError('Read tools must be named explicitly.')
    if deferred is not None:
        if (deferred!='event_or_travel_date' or not isinstance(tools,list)
                or not {'maps_read','calendar_read'} <= set(tools) or raw.get('calendar_window') is not None):
            raise ValueError('Event calendar resolution requires maps plus calendar and no invented window.')
        raw['allowed_read_tools']=[tool for tool in tools if tool!='calendar_read']
    if isinstance(raw.get('route_parameters'),dict) and 'maps_read' in tools:
        from api.argus_route_contract import route_endpoints,route_request_text,route_origin_from_owner
        explicit,_=route_endpoints(owner_text,{})
        params=raw['route_parameters']
        # Only owner spatial wording may override the standing departure.
        # Calendar "from 9 AM to 1 PM" is not a supplied route origin.
        import re
        owner_departure=bool(re.search(r'\b(?:from|leav(?:e|es|ing)|depart(?:ure|ing)?|start(?:ing)?|origin)\b',route_request_text(owner_text),re.I))
        if route_origin_from_owner(owner_text) is not None or not owner_departure or not str(params.get('origin') or '').strip():
            params['origin']=explicit
    plan=validate_governed_read_plan(raw,allow_runtime_clock=True)
    if deferred is not None:
        plan['allowed_read_tools']=list(tools)
        plan['calendar_window_resolution']=deferred
    if not set(plan['allowed_read_tools']) <= READ_TOOLS:
        raise ValueError('This source requires its existing scoped selection.')
    plan['owner_request_verbatim']=owner_text
    plan['provenance']='openai_realtime_tool_call'
    actor=raw.get('responding_assistant','biggy')
    if actor not in {'biggy','argus'}:
        raise ValueError('Invalid responding assistant.')
    # Older Realtime providers may still return the prior voice preference.
    # A model label or explicit address never transfers PA ownership.
    plan['responding_assistant']='biggy'
    if 'mail_read' in plan['allowed_read_tools']:
        mail=raw.get('mail_parameters',{'query':'in:inbox newer_than:7d','max_results':5})
        if (not isinstance(mail,dict) or set(mail)!={'query','max_results'}
                or not isinstance(mail['query'],str) or not 1<=len(mail['query'])<=200
                or type(mail['max_results']) is not int or not 1<=mail['max_results']<=10):
            raise ValueError('Invalid bounded mail query.')
        plan['mail_parameters']=mail
    elif raw.get('mail_parameters') is not None:
        raise ValueError('Mail parameters without a mail read.')
    return plan
