"""Prepared exact-output verifier; private host inputs only, never task acceptance.
No imports from the installed runtime, signing keys, I/O, provider or launcher.
The canonical host must supply its verified retained journal and pinned context.
"""
from dataclasses import dataclass
import hashlib,json,re
class Refused(ValueError):pass
def digest(value):return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
@dataclass(frozen=True)
class PinnedBinding:
 request_id:str
 operation_id:str
 context_sha256:str
 package_sha256:str
 model:str
 card_id:str='t_e87709d4'
 issue_identifier:str='BIGGY-1'
 prompt_sha256:str='fbebd043731b2fcd32ccc09c33ec1d031e3908d834924730269cb5e6966ee8ef'
def verify_binding_ack(journal,binding):
 if not isinstance(binding,PinnedBinding):raise Refused('private_pinned_binding_required')
 for value in [binding.request_id,binding.operation_id]:
  if not isinstance(value,str) or not re.fullmatch('[A-Za-z0-9_-]{1,100}',value):raise Refused('exact_canonical_selectors_required')
 for value in [binding.context_sha256,binding.package_sha256]:
  if not isinstance(value,str) or not re.fullmatch('[a-f0-9]{64}',value):raise Refused('pinned_hash_required')
 if binding.card_id!='t_e87709d4' or binding.issue_identifier!='BIGGY-1':raise Refused('exact_current_card_issue_required')
 raw=json.dumps(journal,ensure_ascii=False,allow_nan=False).encode()
 if len(raw)>1000000 or not isinstance(journal,dict):raise Refused('bounded_private_journal_required')
 if (journal.get('request_id'),journal.get('operation_id'),journal.get('context_hash'))!=(binding.request_id,binding.operation_id,binding.context_sha256):raise Refused('canonical_identity_mismatch')
 latest=journal.get('latest') or {};thread,turn=latest.get('thread_id'),latest.get('turn_id')
 if not all(isinstance(x,str) and re.fullmatch('[A-Za-z0-9_-]{1,100}',x) for x in [thread,turn]):raise Refused('exact_native_identity_required')
 events=journal.get('events')
 if not isinstance(events,list) or any(not isinstance(e,dict) or e.get('provider')!='codex' for e in events):raise Refused('canonical_codex_events_required')
 ids=[e.get('event_id') for e in events]
 if any(not isinstance(x,str) for x in ids) or len(set(ids))!=len(ids):raise Refused('unique_retained_events_required')
 created=[e for e in events if e.get('kind')=='thread_created' and e.get('thread_id')==thread]
 if len(created)!=1 or created[0].get('payload',{}).get('model')!=binding.model:raise Refused('actual_native_model_binding_required')
 exact=[e for e in events if e.get('thread_id')==thread and e.get('turn_id')==turn]
 if len([e for e in exact if e.get('kind')=='turn_started'])!=1:raise Refused('one_native_start_required')
 terminals=[e for e in exact if e.get('kind')=='terminal']
 if len(terminals)!=1 or terminals[0].get('payload',{}).get('status')!='completed':raise Refused('actual_completed_turn_required')
 texts=[]
 input_echoes=0
 for event in exact:
  if event.get('kind')=='unknown':raise Refused('uncertain_execution_not_accepted')
  if event.get('kind')!='turn_event':continue
  native=event.get('payload') or {}
  if native.get('method')!='item/completed':raise Refused('unexpected_native_turn_event')
  item=(native.get('params') or {}).get('item') or {}
  if item.get('type')=='userMessage':
   content=item.get('content')
   if (not isinstance(content,list) or len(content)!=1 or not isinstance(content[0],dict) or
       content[0].get('type')!='text' or not isinstance(content[0].get('text'),str) or
       content[0].get('text_elements',[])!=[] or
       hashlib.sha256(content[0]['text'].encode()).hexdigest()!=binding.prompt_sha256):
    raise Refused('approved_native_input_echo_required')
   input_echoes+=1
   continue
  if item.get('type') not in {'agentMessage','reasoning','plan'}:raise Refused('tool_or_unexpected_item')
  if item.get('type')=='agentMessage':
   text=item.get('text')
   if not isinstance(text,str) or len(text.encode())>6000:raise Refused('bounded_output_required')
   texts.append(text)
 if input_echoes!=1:raise Refused('one_exact_input_echo_required')
 if len(texts)!=1:raise Refused('one_final_output_required')
 expected={'paperclip_binding':'acknowledged','card_id':binding.card_id,'issue_identifier':binding.issue_identifier}
 if json.loads(texts[0])!=expected:raise Refused('exact_output_mismatch')
 return {'schema':'biggy.paperclip.binding-output.v1','request_id':binding.request_id,'operation_id':binding.operation_id,'package_sha256':binding.package_sha256,'native_task_id':thread,'native_run_id':turn,'output_sha256':hashlib.sha256(texts[0].encode()).hexdigest(),'journal_sha256':digest(journal),'verified_output':expected,'canonical_task_acceptance':False}
