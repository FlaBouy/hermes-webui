"""PRIVATE PROTOTYPE: server-owned provider-result verification, no network setup.

A real server-owned transport factory, owner/custody admission, API routes and
cancellation wiring are NOT implemented. Never pass a client-controlled event
stream into this object. Results remain process-local; restart is unknown.
"""
import copy,hashlib,json,logging,re,threading,time

class ProviderRefused(ValueError):pass

_TOOL_SCOPES=frozenset({'read_plan','rea_request','rag_request','olympus_request','source_request'})
_CORRECTION_TEXT=(
 'The server rejected the completed handoff arguments before executing any operation. '
 'Correct only the argument structure for the current request. Use handoff_to_pa_core '
 'with exactly one offered request object: read_plan, rea_request, rag_request, olympus_request, or source_request. '
 'Use an object, with no null placeholders, extra fields, or outer request text. '
 'Keep the intended scope and leave the actual owner wording and tool authorization to the server. '
 'Return only the corrected function call, without a claimed result.'
)

def _tool_arguments(raw):
 try:args=json.loads(raw)
 except (TypeError,ValueError):return None,'invalid_json'
 if not isinstance(args,dict):return None,'not_object'
 if set(args)-_TOOL_SCOPES:return None,'unexpected_scope'
 if len(args)>1:return None,'multiple_scopes'
 if any(not isinstance(value,dict) for value in args.values()):return None,'scope_not_object'
 if 'source_request' in args:
  from api.voice_source_scope import selected_scope
  try:selected_scope(args)
  except ValueError:return None,'source_scope_invalid'
 return args,None

def _hash(text):return hashlib.sha256(text.encode('utf-8')).hexdigest()
def _id(x):return isinstance(x,str) and re.fullmatch(r'[-A-Za-z0-9_]{1,128}',x) is not None

def _validated_read_preamble(plan, context):
 if not isinstance(plan,dict):
  return False
 current=next((item for item in reversed(context)
               if isinstance(item,dict) and item.get('role')=='user'),None)
 parts=current.get('content') if current else None
 if not isinstance(parts,list) or len(parts)!=1 or not isinstance(parts[0],dict):
  return False
 text=parts[0].get('text')
 if parts[0].get('type')!='input_text' or not isinstance(text,str) or not text.strip():
  return False
 from api.realtime_tool_plan import validate
 try:
  return validate(plan,text)['allowed_read_tools']==plan.get('allowed_read_tools')
 except ValueError:
  return False

class ServerProviderTurns:
 def __init__(self,transport_factory,*,clock=time.monotonic,timeout_s=90):
  if not callable(transport_factory):raise ProviderRefused('transport_unavailable')
  if not isinstance(timeout_s,(int,float)) or not 0<timeout_s<=180:raise ProviderRefused('invalid_timeout')
  self.factory,self.clock,self.timeout_s=transport_factory,clock,timeout_s;self.lock=threading.RLock();self.rows={}
 def get_verified_result(self,session_id,turn_id):
  with self.lock:
   row=self.rows.get((session_id,turn_id));return copy.deepcopy(row.get('result')) if row and row.get('state')=='verified' else None
 def run(self,session_id,turn_id,context,tools,*,cancelled=lambda:False):
  if not _id(session_id) or not _id(turn_id) or not isinstance(context,list) or not isinstance(tools,list):raise ProviderRefused('invalid_turn')
  key=(session_id,turn_id)
  with self.lock:
   if key in self.rows:raise ProviderRefused('turn_already_started')
   self.rows[key]={'state':'unknown'}
  transport=None
  try:
   if cancelled():raise ProviderRefused('cancelled')
   # The owning server creates and authenticates the transport; context/tools
   # are server-derived. Neither may be chosen by the owner browser request.
   transport=self.factory(session_id,turn_id)
   if cancelled():raise ProviderRefused('cancelled')
   # Match the existing Realtime clients: tools are configured in the minted
   # session, while response.create carries only the server-owned context.
   request={'type':'response.create','response':{'conversation':'none','metadata':{'turn_id':turn_id},'output_modalities':['text'],'input':copy.deepcopy(context)}}
   transport.send(request)
   response_id=None;rejected_response_id=None;generated='';deadline=self.clock()+self.timeout_s
   while True:
    if cancelled():raise ProviderRefused('cancelled')
    remaining=deadline-self.clock()
    if remaining<=0:raise ProviderRefused('provider_timeout_unknown')
    # Short bounded receives allow local cancellation checks; the actual
    # transport must translate its read timeout to TimeoutError and honor it.
    try:event=transport.receive(timeout=min(remaining,.25))
    except TimeoutError:continue
    if not isinstance(event,dict):raise ProviderRefused('invalid_event')
    kind=event.get('type')
    if kind=='response.created':
     r=event.get('response') or {}
     metadata=r.get('metadata') or {}
     if metadata.get('turn_id')!=turn_id:continue
     if rejected_response_id and r.get('id')==rejected_response_id:continue
     if metadata.get('tool_correction')!=('1' if rejected_response_id else None):continue
     if not _id(r.get('id')) or response_id is not None:raise ProviderRefused('invalid_response_identity')
     response_id=r['id'];continue
    if kind=='response.output_text.delta' and response_id and event.get('response_id')==response_id:
     delta=event.get('delta')
     if not isinstance(delta,str) or len(generated)+len(delta)>24000:raise ProviderRefused('invalid_delta')
     generated+=delta;continue
    if kind=='response.done':
     r=event.get('response') or {}
     if not response_id or r.get('id')!=response_id:continue
     if r.get('status')!='completed':raise ProviderRefused('provider_incomplete')
     output=r.get('output')
     if not isinstance(output,list) or not output or any(not isinstance(item,dict) for item in output):raise ProviderRefused('invalid_output')
     calls=[x for x in output if x.get('type')=='function_call']
     result={'session_id':session_id,'turn_id':turn_id,'provider_response_id':response_id}
     if calls:
      if len(calls)!=1:raise ProviderRefused('multiple_tool_calls')
      if calls[0].get('name')!='handoff_to_pa_core':raise ProviderRefused('unexpected_tool_name')
      args,malformed=_tool_arguments(calls[0].get('arguments',''))
      if malformed:
       logging.getLogger(__name__).warning('voice_provider turn_id=%s invalid_tool_argument_shape=%s',turn_id,malformed)
       correct=getattr(transport,'correct_invalid_tool',None)
       # Only a confirmed completed response and a completed call can be
       # corrected. A timeout, identity mismatch or uncertain send is final.
       if (rejected_response_id or calls[0].get('status')!='completed'
           or not callable(correct) or deadline-self.clock()<=1 or cancelled()):
        raise ProviderRefused('invalid_tool_arguments')
       feedback=copy.deepcopy(request)
       feedback['response']['metadata']['tool_correction']='1'
       feedback['response']['input'].append({'type':'message','role':'system',
           'content':[{'type':'input_text','text':_CORRECTION_TEXT}]})
       rejected_response_id=response_id
       response_id=None;generated=''
       deadline=min(deadline,self.clock()+10)
       correct(feedback,rejected_response_id)
       continue
      if 'source_request' in args:
       from api.voice_source_scope import REQUEST_SCHEMA
       offered=[t for t in tools if isinstance(t,dict) and t.get('name')=='handoff_to_pa_core']
       if len(offered)!=1 or offered[0].get('parameters',{}).get('properties',{}).get('source_request')!=REQUEST_SCHEMA:
        raise ProviderRefused('source_scope_not_offered')
      if rejected_response_id and not args:raise ProviderRefused('tool_correction_missing_scope')
      if generated or len(output)!=1:
       other=[item for item in output if item is not calls[0]]
       if len(other)==1 and other[0].get('type')=='message':
        # A single bounded read handoff may include a textual preamble. Check
        # the completed message against its stream and discard it; only the
        # separately authorized result can become the answer. A source scope
        # still requires its current-custody claim and verified source receipt.
        message=other[0];parts=message.get('content');plan=args.get('read_plan')
        tools=plan.get('allowed_read_tools') if isinstance(plan,dict) else None
        compound=(set(args)=={'read_plan'} and isinstance(tools,list)
            and len(tools)==2 and all(isinstance(tool,str) for tool in tools)
            and set(tools)=={'maps_read','calendar_read'})
        map_only=(set(args)=={'read_plan'} and isinstance(tools,list)
            and len(tools)==1 and tools[0]=='maps_read')
        governed_read=compound or map_only or (set(args)=={'read_plan'}
            and calls[0].get('status') in (None,'completed') and _validated_read_preamble(plan,context))
        document_candidate=args=={} or set(args)=={'source_request'}
        valid_parts=(isinstance(parts,list) and bool(parts) and all(isinstance(p,dict) and p.get('type')=='output_text' and isinstance(p.get('text'),str) for p in parts))
        message_complete=(message.get('role')=='assistant' and message.get('status')=='completed')
        stream_matches=bool(valid_parts and ''.join(p['text'] for p in parts)==generated)
        accepted_shape=governed_read or document_candidate
        if not accepted_shape or not message_complete or not stream_matches:
         # Only booleans and the server-issued turn ID; never log content or arguments.
         logging.getLogger(__name__).warning('voice_tool_message_refused turn_id=%s accepted_shape=%s message_complete=%s content_shape=%s stream_matches=%s',turn_id,int(accepted_shape),int(message_complete),int(valid_parts),int(stream_matches))
         raise ProviderRefused('tool_with_message')
        result['suppressed_untrusted_preamble']=True
        shape='read_handoff_with_suppressed_message' if governed_read else 'document_candidate_with_suppressed_message'
        logging.getLogger(__name__).warning('voice_provider turn_id=%s shape=%s',turn_id,shape)
       elif not other and generated:raise ProviderRefused('tool_with_unpaired_delta')
       else:raise ProviderRefused('tool_with_other_items')
      canonical=json.dumps({'name':'handoff_to_pa_core','arguments':args},sort_keys=True,separators=(',',':'),ensure_ascii=False)
      result.update(kind='tool',result_sha256=_hash(canonical),tool_arguments=args)
     else:
      if rejected_response_id:raise ProviderRefused('tool_correction_missing_scope')
      parts=[]
      for item in output:
       if item.get('type')!='message' or not isinstance(item.get('content'),list):raise ProviderRefused('invalid_message')
       for part in item['content']:
        if not isinstance(part,dict) or part.get('type')!='output_text' or not isinstance(part.get('text'),str):raise ProviderRefused('invalid_message')
        parts.append(part['text'])
      text=''.join(parts)
      if not text.strip() or text!=generated:raise ProviderRefused('text_receipt_mismatch')
      result.update(kind='direct',result_sha256=_hash(text),text=text)
     if rejected_response_id:
      result['corrected_from_provider_response_id']=rejected_response_id
      logging.getLogger(__name__).warning('voice_provider turn_id=%s completed_tool_correction=1',turn_id)
     with self.lock:self.rows[key]={'state':'verified','result':result}
     return {'verified':True,'kind':result['kind'],'provider_response_id':response_id}
    if kind=='error':raise ProviderRefused('provider_error')
  except Exception:
   # No retries after any ambiguous transport outcome, including failure to
   # connect, unless separate proof establishes it was never submitted.
   with self.lock:self.rows[key]={'state':'unknown'}
   raise
  finally:
   if transport is not None:
    try:transport.close()
    except Exception:pass
