"""Read an already-persisted native Core final; never execute or replay Core.

Speech must be the approved text or an exact output of an existing deterministic
server renderer, with any travel inputs read from the same retained Core result.
"""
import copy,hashlib,threading,time
from api.core_saved_history import saved_core_final_matches

class NativeCoreFinalRefused(ValueError):pass
def _hash(text):return hashlib.sha256(text.encode()).hexdigest()

def _speech_derivations(content,result):
 from api.argus_route import _sanitize_spoken_prose,_restore_canonical_venue,compact_travel_tts,reject_tts_residue,build_weather_briefing_spoken
 outputs={'core_text':content};clean=_sanitize_spoken_prose(content)
 if clean:outputs['argus_sanitized']=clean
 mvm=result.get('map_view_model');lvm=result.get('lodging_view_model');rvm=result.get('recommendation_view_model')
 category=str(rvm.get('category') or '') or None if isinstance(rvm,dict) else None
 if category and category!='lodging':lvm=None
 travel=bool((isinstance(mvm,dict) and (str(mvm.get('schema') or '').startswith(('argus.map_view_model','jarvis.map_view_model')) or any(mvm.get(k) for k in ('destination','origin','route','geometry'))))
     or (isinstance(lvm,dict) and str(lvm.get('schema') or '').startswith(('argus.lodging_view_model','jarvis.lodging_view_model')))
     or (isinstance(rvm,dict) and (rvm.get('category') or rvm.get('schema'))))
 if travel and clean:
  restored=_restore_canonical_venue(clean,mvm if isinstance(mvm,dict) else None)
  available=bool(isinstance(rvm,dict) and str(rvm.get('category') or '').lower()=='lodging' and rvm.get('available') is not False and isinstance(rvm.get('options'),list) and rvm['options'])
  names=[]
  for view in (rvm,result.get('lodging_view_model')):
   if isinstance(view,dict):
    for option in view.get('options') or []:
     if isinstance(option,dict) and option.get('name'):names.append(str(option['name']))
  compact=compact_travel_tts(restored,recommendation_category=category,lodging_names=names,allow_lodging_claims=available)
  if compact and not reject_tts_residue(compact):outputs['argus_travel_compact']=compact
 briefing=result.get('weather_briefing')
 if isinstance(briefing,dict):
  weather=build_weather_briefing_spoken(briefing)
  if weather:outputs['argus_weather_briefing']=weather
 return outputs

def build(*,writer_for,session_current_fast,read_scoped,read_record_final):
 if not all(callable(x) for x in (writer_for,session_current_fast,read_scoped,read_record_final)):raise NativeCoreFinalRefused('native_core_final_configuration')
 def verify(session,request_id,correlation_id,content,spoken):
  sid=getattr(session,'session_id',None)
  if getattr(session,'profile',None)!='biggy' or not all(isinstance(x,str) and x for x in (sid,request_id,correlation_id,content,spoken)):raise NativeCoreFinalRefused('native_core_final_text_unqualified')
  writer=writer_for(sid)
  def snapshot():
   end=time.monotonic()+1
   while not writer.acquire(blocking=False):
    if time.monotonic()>=end:raise NativeCoreFinalRefused('native_core_final_busy')
    threading.Event().wait(.01)
   try:
    if session_current_fast(session,request_id) is not True:raise NativeCoreFinalRefused('native_core_final_actor_changed')
    rows=getattr(session,'messages',None);row=rows[-1] if isinstance(rows,list) and rows else None
    if (not isinstance(row,dict) or row.get('role')!='assistant' or row.get('content')!=content
        or (row.get('spoken_text') or row.get('spoken_reply'))!=spoken
        or (row.get('_correlation_id') or row.get('correlation_id'))!=correlation_id
        or (row.get('voice_timing') or {}).get('request_id')!=request_id):raise NativeCoreFinalRefused('native_core_final_row_changed')
    return {k:copy.deepcopy(row.get(k)) for k in ('role','content','spoken_text','spoken_reply','_correlation_id','correlation_id','voice_timing','delivery_state','core_result_receipt')}
   finally:writer.release()
  first=snapshot();native=read_scoped(request_id,conversation_scope='biggy:'+sid)
  phases=native.get('core_phases') if isinstance(native,dict) else None
  record_final=isinstance(phases,dict) and 'final_disposition' in phases
  if record_final:
   # This existing adapter re-reads and validates final, source and
   # interpretation receipts; it performs no transport or history writes.
   retained=read_record_final(request_id,conversation_scope='biggy:'+sid)
   result=retained.get('core_disposition_receipt') if isinstance(retained,dict) else None
  else:retained=None;result=(native.get('core_disposition') or {}).get('receipt') if isinstance(native,dict) else None
  scope=_hash('biggy:'+sid)
  if record_final:
   saved=first.get('core_result_receipt') or {}
   final_matches=bool(isinstance(retained,dict) and retained.get('reply')==content and retained.get('request_id')==request_id
       and isinstance(result,dict) and all(saved.get(k)==result.get(k) for k in ('request_id','session_id','operation_id','core_execution_id','status'))
       and first.get('delivery_state')=='completed')
  else:final_matches=saved_core_final_matches(first,native,sid)
  if (not isinstance(result,dict) or native.get('scope_hash')!=scope or result.get('conversation_scope_hash')!=scope
      or result.get('input_hash')!=native.get('input_hash') or result.get('permitted') is not True
      or result.get('status')!='COMPLETED' or result.get('final_answer') is not True
      or not isinstance(result.get('operation_id'),str) or not result['operation_id']
      or not isinstance(result.get('core_execution_id'),str) or not result['core_execution_id']
      or not final_matches):raise NativeCoreFinalRefused('native_core_final_unconfirmed')
  derivations=_speech_derivations(content,result)
  method=next((name for name,value in derivations.items() if value==spoken),None)
  if method is None:raise NativeCoreFinalRefused('native_core_final_speech_unqualified')
  if snapshot()!=first:raise NativeCoreFinalRefused('native_core_final_row_changed')
  return {'source':'native_core_disposition','permitted':True,'final_answer':True,'status':'COMPLETED','session_id':sid,'request_id':request_id,'correlation_id':correlation_id,'operation_id':result['operation_id'],'speech_derivation':method,'content_sha256':_hash(content),'spoken_sha256':_hash(spoken)}
 return verify
