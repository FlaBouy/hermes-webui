"""Finite owner-requested Synology card/view action, over the existing GUI receipt authority."""
from contextlib import contextmanager
from contextvars import ContextVar
from threading import RLock
import re,time,json,hashlib,copy
_SCOPE=ContextVar('synology_owner_turn',default=None);_LOCK=RLock();_PENDING={};_RESULTS={}
TARGET='net-ds1618';STATES={'card_selected','tab_requested','click_required','unavailable'}
def domain(text):return bool(re.search(r'\b(?:synology|ds1618\+?|lastimages[_ -]?nas|truenas|nas)\b',str(text),re.I))
def intent(text):
 raw=str(text or '').strip();q=re.sub(r'''"[^"\n]*"|“[^”\n]*”|`[^`\n]*`|(?<!\w)'[^'\n]*' '''.strip(), ' ',raw).lower()
 q=re.sub(r"(?:don't|do not|never)\s+(?:enter|type|fill|submit|provide)\s+(?:my |the )?(?:password|credentials)",'',q)
 no_login=bool(re.search(r"\b(?:don't|do not|never)\s+(?:open|launch)\s+(?:the\s+)?(?:login|sign[ -]in|dsm)\b",q))
 q=re.sub(r"\b(?:don't|do not|never)\s+(?:open|launch)\s+(?:the\s+)?(?:login|sign[ -]in|dsm)\b",'',q)
 q=q.replace('sign-in','sign in').replace('log-in','login')
 credential=bool(re.search(r'\b(?:enter|type|fill|submit|provide|use)\b.{0,45}\b(?:password|credentials|passcode|secret)\b',q))
 knowledge=bool(re.match(r'^(?:where|how|what|why|explain|tell me about)\b',q))
 forbidden=bool(re.search(r"\b(?:don't|do not|never|hypothetically|example|quoted|pretend|imagine)\b",q))
 forbidden=forbidden or bool(re.search(r'\b(?:note|guide|lesson|instructions?|they|he|she)\b.{0,25}\b(?:says?|said|asked|wrote)\b',q))
 forbidden=forbidden or bool(re.search(r'\b(?:delete|erase|format|reboot|restart|shutdown|configure|install|change settings)\b',q))
 credential=credential or bool(re.match(r'^\s*(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:log|sign)\s+(?:me\s+)?(?:in|into)\b',q))
 physical=bool(re.search(r'\bon (?:my|the) (?:phone|watch|handset|s26)\b',q))
 mixed=bool(re.search(r'\b(?:and|then|also)\b.{0,60}\b(?:weather|calendar|music|email|audio|call|text|spotify|dinner|task)\b',q))
 exact=bool(re.search(r'\b(?:synology|ds1618\+?|lastimages[_ -]?nas)\b',q))
 other=bool(re.search(r'\btruenas\b',re.sub(r'\b(?:not|except|excluding)\s+(?:the\s+)?truenas\b','',q)))
 find=bool(re.search(r'\b(?:find|locate|select|focus|show|display|bring|take|pull)\b',q))
 login=bool(re.search(r'\b(?:open|launch|login|log in|sign in)\b',q))
 strict_find=bool(re.search(r'\b(?:find|locate|select|focus)\b',q))
 login_page=bool(re.search(r'\b(?:login|log in|sign in|dsm)\b',q))
 mode='find' if strict_find or no_login and find else 'login' if login_page and (find or login) else 'find' if find or login else None
 # Only source-read/status intents retain their existing non-view route.
 if re.search(r'\b(?:status|health|online|offline|capacity|traffic|ip address)\b',q) and not re.search(r'\b(?:login|log in|sign in|dsm|card)\b',q):mode=None
 if re.search(r'\b(?:just|only)\b.{0,20}\b(?:find|show|card)\b',q):mode='find'
 if credential or knowledge or forbidden or physical:mode=None
 return {'mode':mode,'exact':exact and not other,'other':other,'credential':credential,'knowledge':knowledge,'forbidden':forbidden,'physical':physical,'mixed':mixed,'domain':domain(raw)}
def constrained_toolsets(enabled,text):
 i=intent(text)
 if not i['domain'] or i['mixed'] or i['physical'] or re.search(r'\b(?:status|health|online|offline|ip address|traffic|read|capacity|storage space)\b',str(text),re.I) and not re.search(r'\b(?:login|log in|sign in|dsm|card)\b',str(text),re.I):return enabled
 import toolsets
 toolsets.create_custom_toolset('biggy_synology','Fixed Synology action and source guidance only',tools=['pa_synology'])
 return ['skills','biggy_synology']
@contextmanager
def owner_turn(session_id,text):
 from api.biggy_gui_control import request_ticket
 ticket=request_ticket(session_id);i=intent(text);now=time.monotonic()
 with _LOCK:
  for key in list(_PENDING):
   if _PENDING[key]['expires']<=now:_PENDING.pop(key,None)
  if len(_PENDING)>=128:_PENDING.pop(next(iter(_PENDING)))
  pending=_PENDING.get(session_id)
  if i['domain'] and i['mode'] and not i['exact'] and not i['other'] and ticket:
   _PENDING[session_id]={'mode':i['mode'],'expires':now+90,'receiver':ticket[0]}
  if pending and pending['expires']>now and ticket and ticket[0]==pending['receiver'] and re.fullmatch(r'\s*(?:the\s+)?(?:synology|ds1618\+?|lastimages[_ -]?nas)[.!]?\s*',str(text),re.I):
   i.update(mode=pending['mode'],exact=True,domain=True);_PENDING.pop(session_id,None)
 scope={'session_id':session_id,'original_text_sha256':hashlib.sha256(str(text).encode()).hexdigest(),'intent':i,'ticket':ticket,'request_id':ticket[1] if ticket else None,'at':now}
 token=_SCOPE.set(scope)
 try:yield
 finally:_SCOPE.reset(token)
def validate_receipt(view,action,command_id):
 fields={'schema','command_id','mode','target','state','card_selected','login_tab_created','sign_in_observed','reason'}
 if not isinstance(view,dict) or set(view)!=fields or view['schema']!='biggy.synology.view.v1' or view['command_id']!=command_id or view['target']!=TARGET or view['mode']!=action.removeprefix('synology_'):raise ValueError('synology_receipt_binding')
 if view['state']not in STATES or type(view['card_selected'])is not bool or view['state']!='unavailable' and view['card_selected'] is not True or view['sign_in_observed'] is not False or type(view['login_tab_created'])is not bool or view['login_tab_created']!=(view['state']=='tab_requested') or not isinstance(view['reason'],str) or len(view['reason'])>200:raise ValueError('synology_receipt_state')
 if view['mode']=='find' and view['state'] not in ('card_selected','unavailable'):raise ValueError('synology_find_popup')
 return view
def reply(receipt):
 state=receipt.get('state')
 return {'card_selected':'The Synology card is selected in Sentinel, Network, Photo Rack. No sign-in tab was requested.','tab_requested':'The Synology card is selected, and the browser created a new tab and requested the fixed DSM sign-in. I have not verified the sign-in page or logged in.','click_required':'The Synology card is selected in Photo Rack. The browser did not open the DSM tab automatically; click its existing Log in to Synology link.','unavailable':'I could not complete that Synology view request. '+str(receipt.get('reason')or'No trusted live cockpit receipt was available.')}.get(state,'I could not confirm the Synology view result. Nothing will be retried automatically.')
def run(args,**kwargs):
 from api.biggy_gui_control import COMMANDS
 s=_SCOPE.get();base={'schema':'biggy.synology.action.v1','target':TARGET,'state':'unavailable','card_selected':False,'login_tab_created':False,'sign_in_observed':False}
 if not isinstance(args,dict) or set(args)!={'mode'} or args.get('mode')not in ('find','login'):return {**base,'reason':'invalid_fixed_action'}
 if not s:return {**base,'reason':'authenticated_owner_turn_unavailable'}
 i=s['intent'];mode=args['mode'];base.update(request_id=s['request_id'],mode=mode)
 if not i['exact'] or i['mode']!=mode:
  reason='credentials_are_human_only' if i['credential'] else 'confirm_synology_or_truenas' if not i['exact'] else 'not_an_explicit_matching_view_action'
  return {**base,'reason':reason,'reply':'Do you mean the Synology DS1618+ (LastImages_NAS), or TrueNAS?' if reason=='confirm_synology_or_truenas' else 'No view action was taken. Credentials and sign-in submission remain yours.'}
 ticket=s['ticket']
 if not ticket:return {**base,'reason':'gui_request_receiver_unavailable','reply':'No live owner cockpit is bound to this request; no view action was taken.'}
 key=(s['session_id'],s['request_id'])
 with _LOCK:
  if key in _RESULTS:return copy.deepcopy(_RESULTS[key]) if _RESULTS[key]['mode']==mode else {**base,'reason':'request_mode_conflict'}
  if len(_RESULTS)>=256:_RESULTS.pop(next(iter(_RESULTS)))
  _RESULTS[key]={**base,'state':'outcome_unknown','reason':'original_request_reserved_no_retry'}
 action='synology_'+mode
 result=COMMANDS.execute(ticket[0],ticket[1],{'action':action,'request_id':ticket[1],'detail':{'target':TARGET,'mode':mode,'request_id':ticket[1]}},deadline=time.monotonic()+18)
 view=result.get('view')
 try:
  if result.get('state')!='committed':raise ValueError('browser_result_unconfirmed')
  validate_receipt(view,action,result['command_id']);out={**base,**view,'schema':'biggy.synology.action.v1','view_schema':view['schema'],'request_id':ticket[1],'transport_state':result['state']};out['reply']=reply(out)
 except (ValueError,KeyError,TypeError):out={**base,'state':'outcome_unknown','reason':result.get('reason')or'browser_result_unconfirmed','reply':'I could not confirm the card or sign-in result. I will not repeat it automatically.'}
 with _LOCK:_RESULTS[key]=copy.deepcopy(out)
 return out


DIRECTIONS = "In Biggy, the documented path is Sentinel, then Network, then Photo Rack. The card is Synology DS1618+ (LastImages_NAS). Its button is Log in to Synology."

def directions(text):
    """Fixed card-location knowledge only; never a current observation or action."""
    q=str(text or '').strip()
    if not q or len(q)>400 or '\n' in q:return None
    if not re.search(r'\b(?:synology|ds1618\+?|lastimages[_ -]?nas)\b',q,re.I):return None
    if re.search(r'\b(?:true\s*nas|status|health|capacity|storage|space|online|offline|alarms?|traffic|ip address|password|credentials?|username|authenticate|reboot|restart|configure|settings|currently|already|visible|weather|email|calendar|music)\b',q,re.I):return None
    if re.search(r'(?:[.;]|\b(?:and|then|also)\b)\s*(?:(?:please|can you)\s+)?(?:open|show|select|launch|weather|email|calendar)\b',q,re.I):return None
    location=bool(re.match(r"^(?:where(?:'s| is| are| can| do| in)?\b|what\s+(?:(?:is\s+)?the\s+)?(?:path|route|menu)\b|(?:can|could|would)\s+you\s+(?:please\s+)?(?:tell|remind|point)\b|(?:tell|remind)\s+me\b|how\s+(?:do|can)\s+I\s+(?:find|get to|navigate to)\b)",q,re.I))
    context=bool(re.search(r'\b(?:card|button|biggy|sentinel|network|path|route|menu|photo rack)\b',q,re.I))
    if re.match(r'^(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:tell|remind|point)\b',q,re.I) and not re.search(r'\b(?:where|path|route|way)\b|how to (?:find|get|navigate)',q,re.I):return None
    return DIRECTIONS if location and context else None

