"""Private transport candidate; not wired or production-ready.

Uses the already-running WebUI runtime's websockets package and existing
Biggy mint_token/privacy gate. No new provider, key, runtime or fallback.
The owning server, not an HTTP client, must create this object with exact
custody and gate callbacks. The logger intentionally drops handshake logs.
"""
from __future__ import annotations
import json,logging,os,re

class TransportRefused(RuntimeError):pass

class ExistingRealtimeTransport:
 ENDPOINT='wss://api.openai.com/v1/realtime'
 def __init__(self,session_id,*,physical,model,mint_token,assert_custody,privacy_enrolled,connector=None):
  if (not isinstance(session_id,str) or not re.fullmatch(r'[-A-Za-z0-9_]{1,128}',session_id)
      or type(physical) is not bool or not isinstance(model,str) or not re.fullmatch(r'[-A-Za-z0-9_.]{1,100}',model)
      or model!=os.getenv('BIGGY_REALTIME_MODEL','gpt-realtime-2.1')
      or not all(callable(x) for x in (mint_token,assert_custody,privacy_enrolled))):raise TransportRefused('invalid_provider_binding')
  self._custody,self._privacy=assert_custody,privacy_enrolled;self._ws=None;self._sent=False;self._corrected=False;self._turn_id=None;self._original=None;self._initial_response_id=None;self._completed_response_id=None
  if connector is None:
   try:from websockets.sync.client import connect as connector
   except ImportError:raise TransportRefused('existing_transport_unavailable') from None
  if not callable(connector):raise TransportRefused('existing_transport_unavailable')
  self._check()
  try:
   token=mint_token(('biggy-pedal:' if physical else 'biggy:')+session_id)
   if not isinstance(token,dict) or not isinstance(token.get('value'),str) or not token['value']:raise TransportRefused('provider_token_unavailable')
   self._check()
   # websockets debug handshake output includes headers. A detached logger
   # prevents credentials from being written by this connection's logger.
   quiet=logging.Logger('biggy.private.realtime',level=logging.CRITICAL+1);quiet.addHandler(logging.NullHandler());quiet.propagate=False
   # This connection carries one verified response. The library still shuts
   # down TCP and joins its receive thread if the peer ignores close.
   self._ws=connector(self.ENDPOINT+'?model='+model,additional_headers={'Authorization':'Bearer '+token['value']},open_timeout=10,close_timeout=.2,logger=quiet)
   self._check()
  except Exception:
   if self._ws is not None:
    try:self._ws.close()
    except Exception:pass
   self._ws=None
   raise TransportRefused('provider_connection_unavailable') from None
 def _check(self):
  try:
   if self._privacy('biggy'):raise TransportRefused('privacy_gate_held')
   self._custody()
  except Exception:raise TransportRefused('provider_authority_unavailable') from None
 def _send(self,event):
  try:encoded=json.dumps(event,separators=(',',':'),ensure_ascii=False)
  except (TypeError,ValueError):raise TransportRefused('invalid_provider_request') from None
  if len(encoded.encode('utf-8'))>1048576:raise TransportRefused('provider_request_too_large')
  try:self._ws.send(encoded)
  except Exception:raise TransportRefused('provider_send_unconfirmed') from None
 def send(self,event):
  self._check()
  if self._sent or not isinstance(event,dict) or event.get('type')!='response.create':raise TransportRefused('provider_request_not_admitted')
  metadata=(event.get('response') or {}).get('metadata') or {}
  self._turn_id=metadata.get('turn_id')
  self._original=json.loads(json.dumps(event))
  # Preserve the fence on every send error; the verifier never corrects an uncertain send.
  self._sent=True
  self._send(event)
 def correct_invalid_tool(self,event,rejected_response_id):
  """The server verifier alone calls this after exact completed malformed arguments."""
  self._check()
  if not isinstance(event,dict) or event.get('type')!='response.create':raise TransportRefused('provider_correction_not_admitted')
  response=event.get('response') or {}
  prior=(self._original or {}).get('response') or {}
  from api.voice_provider_stream import _CORRECTION_TEXT
  note={'type':'message','role':'system','content':[{'type':'input_text','text':_CORRECTION_TEXT}]}
  expected={**prior,'metadata':{'turn_id':self._turn_id,'tool_correction':'1'},'input':[*prior.get('input',[]),note]}
  if (not self._sent or self._corrected or not self._turn_id or not rejected_response_id
      or self._completed_response_id!=rejected_response_id
      or event!={'type':'response.create','response':expected}):
   raise TransportRefused('provider_correction_not_admitted')
  self._corrected=True
  self._send(event)
 def receive(self,*,timeout):
  self._check()
  if not isinstance(timeout,(int,float)) or isinstance(timeout,bool) or timeout<=0:raise TransportRefused('invalid_receive_timeout')
  try:raw=self._ws.recv(timeout=timeout)
  except TimeoutError:raise
  except Exception:raise TransportRefused('provider_receive_unconfirmed') from None
  self._check()
  if not isinstance(raw,(str,bytes)) or len(raw)>1048576:raise TransportRefused('invalid_provider_event')
  try:event=json.loads(raw)
  except (ValueError,UnicodeError):raise TransportRefused('invalid_provider_event') from None
  if not isinstance(event,dict):raise TransportRefused('invalid_provider_event')
  if not self._corrected:
   response=event.get('response')
   if isinstance(response,dict):
    if (event.get('type')=='response.created' and isinstance(response.get('metadata'),dict)
        and response['metadata']=={'turn_id':self._turn_id} and isinstance(response.get('id'),str)):
     self._initial_response_id=response['id']
    if (event.get('type')=='response.done' and self._initial_response_id
        and response.get('id')==self._initial_response_id and response.get('status')=='completed'):
     self._completed_response_id=self._initial_response_id
  return event
 def close(self):
  ws,self._ws=self._ws,None
  if ws is not None:
   try:ws.close()
   except Exception:pass

def server_owned_transport_factory(admission,owner,privacy_enrolled,*,connector=None):
 """Build only from trusted server objects; never from a browser request."""
 if not callable(getattr(admission,'assert_provider_custody',None)) or not callable(getattr(owner,'token_factory',None)) or not callable(privacy_enrolled):raise TransportRefused('server_binding_unavailable')
 def factory(session_id,turn_id):
  source=admission.assert_provider_custody(session_id,turn_id)
  if source not in {'physical','browser_realtime'}:raise TransportRefused('provider_source_unavailable')
  from api.biggy_realtime import mint_token
  token_factory=owner.token_factory
  if token_factory is mint_token:
   from functools import partial
   token_factory=partial(mint_token,coordinated=True)
  return ExistingRealtimeTransport(session_id,physical=source=='physical',model=os.getenv('BIGGY_REALTIME_MODEL','gpt-realtime-2.1'),mint_token=token_factory,assert_custody=lambda:admission.assert_provider_custody(session_id,turn_id),privacy_enrolled=privacy_enrolled,connector=connector)
 return factory
