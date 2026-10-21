"""A model-selected read plan, not another inference or authorization layer."""
from copy import deepcopy

from api.biggy_gpt_governed_plan import DYNAMIC_TOOL_SPEC, validate_governed_read_plan

# These have existing authenticated PA executors. Scoped records and documents
# retain their existing source-selection contract; they are not generic aliases.
READ_TOOLS = frozenset({'calendar_read','mail_read','weather_read','web_research_read','maps_read'})

def input_schema():
    schema = deepcopy(DYNAMIC_TOOL_SPEC['inputSchema'])
    schema['properties']['allowed_read_tools']['items']['enum'] = sorted(READ_TOOLS)
    schema['properties']['structured_intent']['properties']['write_requested']['enum'] = [False]
    for key in ('record_read','document_read','shared_call','notes_action'):
        schema['properties'].pop(key,None)
    schema['properties']['responding_assistant']={'type':'string','enum':['biggy','argus'],
        'description':'Biggy handles routine personal-assistant reads himself. Select argus only when Rick requests ARGUS or the specialist.'}
    schema['properties']['mail_parameters']={'type':'object','additionalProperties':False,
        'properties':{'query':{'type':'string','maxLength':200,'description':'Read-only Gmail search; default in:inbox newer_than:7d. Resolve sender or topic from the request.'},
                      'max_results':{'type':'integer','minimum':1,'maximum':10}},'required':['query','max_results']}
    return schema

def validate(raw, owner_text):
    if not isinstance(raw,dict) or set(raw)-set(input_schema()['properties']):
        raise ValueError('Unexpected read-plan fields.')
    intent=raw.get('structured_intent')
    if (not isinstance(intent,dict) or intent.get('write_requested') is not False
            or raw.get('shared_call') is not None or raw.get('notes_action') is not None):
        raise ValueError('Realtime tool plans are read-only; use the existing scoped native action path.')
    plan=validate_governed_read_plan(raw)
    if not set(plan['allowed_read_tools']) <= READ_TOOLS:
        raise ValueError('This source requires its existing scoped selection.')
    plan['owner_request_verbatim']=owner_text
    plan['provenance']='openai_realtime_tool_call'
    actor=raw.get('responding_assistant','biggy')
    if actor not in {'biggy','argus'}:
        raise ValueError('Invalid responding assistant.')
    plan['responding_assistant']=actor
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
