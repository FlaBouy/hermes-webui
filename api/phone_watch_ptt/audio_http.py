"""Shared retained Watch audio/custody; GUI authorization is supplied explicitly."""
import os
from datetime import datetime,timezone
from .existing_webui import ExistingWebUiReuse

def custody_guards(target,rid,pid,digest,current_authorized):
 from api import routes,biggy_realtime
 owner=biggy_realtime.OWNER;session=routes.get_session(target.conversation)
 identity=owner.device_output.identity(target,rid,pid,digest)
 def blocked(*,chief_already_admitted=False):
  from api.chief_gui.native_call import call_active
  return bool((not chief_already_admitted and call_active())or(owner.lease and owner.clock()<owner.lease['expires']and not(owner.lease.get('transport')=='watch_reply'and owner.lease.get('device_identity')==identity))or(owner.physical_intent and owner.clock()<owner.physical_intent['expires'])or session.session_id in owner.native_pending or getattr(session,'active_stream_id',None)or getattr(session,'pending_user_message',None))
 def authorized():
  from api.security_gate.outbound import enrolled
  return os.getenv('BIGGY_REALTIME_ENABLED')=='1'and current_authorized(target)and not enrolled('biggy')
 return owner,identity,blocked,authorized

def check_custody(target,rid,pid,digest,current_authorized):
 owner,identity,blocked,authorized=custody_guards(target,rid,pid,digest,current_authorized)
 with owner.lock:return owner.check_device_output(identity,blocked=blocked,authorize=authorized)

def send_retained(handler,d,target,*,journal,ports,current_authorized,gui_claim=None):
 from api import routes
 from .prior_status import read_prior_status
 from .reply_audio import render_retained_reply,buffer_existing_voice,send_audio,prepare_retained_reply,send_progressive_audio,STREAM_TYPE
 from api import biggy_realtime
 adapter=ExistingWebUiReuse(journal,ports)
 selected={}
 def read_reply(raw):
  original={k:raw[k]for k in ['request_id','enrollment_epoch','audio_sha256','current_epoch']}
  if gui_claim is not None:
   from dataclasses import replace
   result=adapter._status(handler,replace(target,epoch=raw['enrollment_epoch']),raw['request_id'],raw['audio_sha256'])
  elif raw['enrollment_epoch']==target.epoch:
   result=adapter.status(handler,target,target.peer,raw['request_id'],target.epoch,raw['audio_sha256'],now=datetime.now(timezone.utc))
  else:result=read_prior_status(handler,original,target,journal=journal,adapter=adapter,authorize=ports.authorize,now=datetime.now(timezone.utc))
  session=routes.get_session(target.conversation)
  matches=[row for row in session.messages if isinstance(row,dict)and row.get('role')=='assistant'and(row.get('voice_timing')or{}).get('request_id')==raw['request_id']]
  if len(matches)!=1 or matches[0].get('content')!=result.get('text'):raise ValueError('canonical reply mismatch')
  selected['row']=matches[0]
  return result
 def acquire_custody(rid,pid,digest):
  owner,identity,blocked,authorized=custody_guards(target,rid,pid,digest,current_authorized)
  from .device_output import reserve_intent
  with owner.lock:
   continuing=bool(owner.device_output.busy()and owner.device_output.active['identity']==identity)
   owner.claim_device_output(identity,(target.expires_at-datetime.now(timezone.utc)).total_seconds(),blocked=lambda:blocked(chief_already_admitted=True),authorize=authorized)
   try:reserve_intent(journal.db,identity,d['offset'],int(target.expires_at.timestamp()*1000),continuing=continuing,now_ms=int(datetime.now(timezone.utc).timestamp()*1000))
   except Exception:
    owner.release_device_output(target,rid,pid);raise
  def check():
   return owner.check_device_output(identity,blocked=blocked,authorize=authorized)
  return check
 options=dict(acquire_custody=acquire_custody,read_status=read_reply,authorize=current_authorized,
    speaker_for=lambda:biggy_realtime.result_speaker(selected.get('row')),voice_key_for=lambda:biggy_realtime.result_voice_id(selected.get('row')))
 if gui_claim is not None:
  from . import output_selection as output
  from .reply_audio import render_prepared,guarded_existing_voice
  prepared=prepare_retained_reply(d,target,**options)
  meta=prepared[0]
  if meta.reply_sha256!=gui_claim['reply_hash']:raise ValueError('GUI canonical hash changed')
  output.reserve_segment(journal.db,target,d['request_id'],d['playback_id'],gui_claim['client'],gui_claim['controller'],d['offset'],meta.next_offset)
  result=render_prepared(prepared,render_audio=lambda text,check:guarded_existing_voice(lambda:biggy_realtime.open_existing_speech_audio(text,selected.get('row'),assert_custody=check),check))
  old_timeout=None
  try:
   if hasattr(handler,'connection'):old_timeout=handler.connection.gettimeout();handler.connection.settimeout(1)
   send_audio(handler,result)
  except (OSError,TimeoutError):handler.close_connection=True;return False
  finally:
   if hasattr(handler,'connection'):
    try:handler.connection.settimeout(old_timeout)
    except Exception:pass
 elif handler.headers.get('Accept')==STREAM_TYPE:
  prepared=prepare_retained_reply(d,target,**options)
  delivered=False
  try:delivered=send_progressive_audio(handler,prepared,lambda text,check:biggy_realtime.open_existing_speech_audio(text,selected.get('row'),assert_custody=check))
  finally:
   if not delivered:
    with biggy_realtime.OWNER.lock:biggy_realtime.OWNER.release_device_output(target,d['request_id'],d['playback_id'])
 else:
  result=render_retained_reply(d,target,**options,
     render_audio=lambda text,check:buffer_existing_voice(biggy_realtime.open_existing_speech_audio(text,selected.get('row'),assert_custody=check)))
  send_audio(handler,result)
 return True
