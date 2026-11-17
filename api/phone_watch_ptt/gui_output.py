"""Explicit authenticated GUI controller grant, separate from read-only presentation."""
import json,hashlib
from datetime import datetime,timezone
from dataclasses import replace
from . import output_selection as output
from .existing_webui import Target,ExistingWebUiReuse,bind_existing_routes

def strong_gui(handler,controller,session_id):
 from api import routes
 from api.fleet_nats.http import auth_context
 principal,profile,cookie=auth_context(handler)
 output.require(principal is not None and principal==controller and profile=='biggy','gui_owner_required')
 if cookie:
  from api.auth import get_session_info,trusted_session_allows_active_profile,verify_session,verify_csrf_token,CSRF_HEADER_NAME
  # Anonymous-local browser trust is presentation-only. A signed controller
  # always proves its own session token, even when the generic local CSRF
  # helper allows same-origin anonymous requests. Never copy a stored owner.
  csrf=handler.headers.get(CSRF_HEADER_NAME) or handler.headers.get('X-CSRF-Token')
  output.require(verify_session(cookie) and verify_csrf_token(cookie,csrf or ''),'gui_session_csrf_required')
  info=get_session_info(cookie)
  output.require(info is not None and trusted_session_allows_active_profile(info),'gui_bound_profile_required')
 output.require(routes._check_same_origin_browser_request(handler,require_provenance=True) and routes._check_csrf(handler),'gui_origin_required')
 session=routes.get_session(session_id,metadata_only=True)
 output.require(session.profile=='biggy' and routes._session_visible_to_active_profile(session.profile,handler),'gui_conversation_required')
 return session

def binding_scope(db,rid,session_id):
 output.uuid_value(rid)
 rows=db.execute('SELECT owner,profile,epoch,audio_hash,peer,conversation FROM watch_binding WHERE rid=? AND conversation=?',(rid,session_id)).fetchall()
 output.require(len(rows)==1,'unique_watch_scope_required')
 owner,profile,epoch,audio_hash,peer,conversation=tuple(rows[0])
 output.require(profile=='biggy','gui_profile_required')
 return Target(owner,profile,conversation,peer,epoch,datetime.fromtimestamp(0,timezone.utc)),audio_hash

def current_scope(db,scope):
 from .link_leases import restore
 now=datetime.now(timezone.utc)
 epochs=db.execute('SELECT DISTINCT epoch FROM watch_link_renewal WHERE owner=? AND conversation=? AND peer=? AND revoked=0 AND expires_ms>?',(scope.owner,scope.conversation,scope.peer,int(now.timestamp()*1000))).fetchall()
 output.require(len(epochs)==1,'unique_current_watch_grant_required')
 target=restore(db,scope.owner,epochs[0][0],now)
 output.require(target is not None and target.profile==scope.profile and target.conversation==scope.conversation and target.peer==scope.peer,'current_watch_grant_required')
 return target

def request_transport(handler,controller,db,rid,session_id):
 # UX metadata only. Every POST still revalidates the unchanged strong_gui.
 # Never infer an owner from HTTPS, generic loopback trust or caller headers.
 try:
  strong_gui(handler,controller,session_id)
  binding_scope(db,rid,session_id)
  from api.fleet_nats.http import auth_context
  principal,profile,cookie=auth_context(handler)
  output.require(principal is not None and principal==controller and profile=='biggy','gui_owner_required')
  if cookie:return 'session_csrf'
  from api.local_trust import classify_tailscale_serve
  serve=classify_tailscale_serve(handler)
  if (serve.get('trusted') is True and serve.get('actor')=='tailscale-serve'
      and serve.get('reason')=='tailscale-serve-owner-device'
      and all(getattr(handler,'_local_trust_'+key,None)==serve.get(key) for key in ('actor','user','peer','reason'))):
   return 'owner_serve'
 except Exception:pass
 return 'unavailable'

def preference_access(handler,controller,db,rid,session_id):
 # Presentation may be readable without mutation authority. Never promote it.
 try:strong_gui(handler,controller,session_id)
 except output.OutputSelectionRefused:return {'preference_control':False,'preference_unavailable_reason':'owner_session_required'}
 except Exception:return {'preference_control':False,'preference_unavailable_reason':'watch_context_unavailable'}
 try:scope,_=binding_scope(db,rid,session_id)
 except Exception:return {'preference_control':False,'preference_unavailable_reason':'watch_context_unavailable'}
 try:current_scope(db,scope)
 except output.OutputSelectionRefused:return {'preference_control':False,'preference_unavailable_reason':'watch_connection_required'}
 except Exception:return {'preference_control':False,'preference_unavailable_reason':'watch_context_unavailable'}
 return {'preference_control':True,'preference_unavailable_reason':None}

def canonical(handler,journal,ports,scope,rid,audio_hash):
 from api import routes
 result=ExistingWebUiReuse(journal,ports)._status(handler,scope,rid,audio_hash)
 text=result.get('text')
 output.require(result.get('state')=='complete' and isinstance(text,str) and 0<len(text.encode())<=10000,'canonical_completed_reply_required')
 session=routes.get_session(scope.conversation)
 rows=[r for r in session.messages if isinstance(r,dict) and r.get('role')=='assistant' and (r.get('voice_timing')or{}).get('request_id')==rid]
 output.require(len(rows)==1 and rows[0].get('content')==text,'canonical_reply_mismatch')
 from api import biggy_realtime
 output.require(biggy_realtime.result_speaker(rows[0])=='biggy','austin_reply_required')
 return hashlib.sha256(text.encode()).hexdigest()

def release(scope,rid,a):
 from api import biggy_realtime
 # Cleanup can release the prior exact claimant after Watch consent expiry.
 old=replace(scope,epoch=a['current_epoch'])
 with biggy_realtime.OWNER.lock:biggy_realtime.OWNER.release_device_output(old,rid,a['pid'])

def handle(handler,op,body,*,controller):
 from api import routes,helpers
 from . import ProfileJournal
 output.require(isinstance(body,bytes) and len(body)<=16384,'gui_body_limit')
 d=json.loads(body);output.require(isinstance(d,dict),'gui_fields')
 common={'request_id','session_id'}
 fields={'output-preference':common|{'destination','expected_revision'},'gui-play':common|{'playback_id','client_id','reply_sha256'},
  'gui-reply-audio':common|{'playback_id','client_id','enrollment_epoch','audio_sha256','current_epoch','offset'},
  'gui-playback':common|{'playback_id','client_id','stage','sequence'},'gui-retire':common|{'playback_id','client_id'},'gui-authority':common|{'playback_id','client_id'}}
 output.require(set(d)==fields[op],'gui_fields')
 rid=d['request_id'];sid=d['session_id'];strong_gui(handler,controller,sid)
 journal=ProfileJournal()
 try:
  scope,audio_hash=binding_scope(journal.db,rid,sid)
  if op=='output-preference':
   target=current_scope(journal.db,scope)
   p=output.set_preference(journal.db,target,controller,d['destination'],d['expected_revision'])
   return helpers.j(handler,{'preference':p['destination'],'revision':p['revision'],'applies_to':'future_requests'})
  output.gui_request(journal.db,scope,rid,controller)
  pid=output.uuid_value(d['playback_id']);client=output.uuid_value(d['client_id'])
  if op=='gui-retire':
   a=output.attempt(journal.db,scope.owner,rid)
   if a is None:a=output.retire_unclaimed(journal.db,scope,rid,pid,client,controller)
   else:
    # Explicit same-controller Stop after reload may retire only the exposed
    # exact prior pid. Stored client is used for cleanup, never playback.
    output.require(a['pid']==pid and a['controller']==controller,'gui_claimant')
    a=output.owned_attempt(journal.db,scope,rid,pid,a['client'],controller)
    if a['state']not in {'paused','failed','completed'}:output.receipt(journal.db,scope,rid,pid,a['client'],controller,'paused',a['sequence']+1)
   release(scope,rid,a)
   terminal=output.attempt(journal.db,scope.owner,rid)['state']
   return helpers.j(handler,{'destination':'gui','state':terminal,'request_id':rid,'playback_id':pid})
  if op=='gui-playback' and d['stage']in {'paused','failed'}:
   state=output.receipt(journal.db,scope,rid,pid,client,controller,d['stage'],d['sequence'])
   release(scope,rid,output.attempt(journal.db,scope.owner,rid))
   return helpers.j(handler,{'destination':'gui','state':state,'request_id':rid,'playback_id':pid})
  target=current_scope(journal.db,scope);ports=bind_existing_routes(local_asr_qualified=lambda:False,production_activation=True)
  if op=='gui-play':
   digest=canonical(handler,journal,ports,scope,rid,audio_hash)
   output.require(d['reply_sha256']==digest,'gui_reply_hash')
   output.claim_gui(journal.db,target,rid,pid,client,controller,digest,request_epoch=scope.epoch)
   return helpers.j(handler,{'destination':'gui','request_id':rid,'playback_id':pid,'enrollment_epoch':scope.epoch,'audio_sha256':audio_hash,'current_epoch':target.epoch,'reply_sha256':digest,'expires_at_ms':int(target.expires_at.timestamp()*1000)})
  a=output.owned_attempt(journal.db,target,rid,pid,client,controller)
  output.require(a['current_epoch']==target.epoch,'gui_current_epoch')
  def authorized(t):
   strong_gui(handler,controller,sid)
   output.require(current_scope(journal.db,scope)==t,'gui_authority_changed')
   current=output.owned_attempt(journal.db,t,rid,pid,client,controller)
   return output.GUI_SELECTION_ENABLED and current['state']in {'ready','preparing','received','playing','segment_completed'} and current['current_epoch']==t.epoch
  if op=='gui-authority':
   output.require(authorized(target),'gui_authority_ended')
   if a['state']!='ready':
    from .audio_http import check_custody
    check_custody(target,rid,pid,a['reply_hash'],authorized)
   return helpers.j(handler,{'destination':'gui','active':True,'request_id':rid,'playback_id':pid,'expires_at_ms':int(target.expires_at.timestamp()*1000)})
  if op=='gui-playback':
   from .audio_http import check_custody
   check_custody(target,rid,pid,a['reply_hash'],authorized)
   state=output.receipt(journal.db,target,rid,pid,client,controller,d['stage'],d['sequence'])
   if state=='completed':release(scope,rid,a)
   return helpers.j(handler,{'destination':'gui','state':state,'request_id':rid,'playback_id':pid})
  output.require(d['current_epoch']==target.epoch and d['enrollment_epoch']==scope.epoch and d['audio_sha256']==audio_hash,'gui_audio_identity')
  raw={k:d[k]for k in ('request_id','playback_id','enrollment_epoch','audio_sha256','current_epoch','offset')}
  from .audio_http import send_retained
  delivered=False
  try:
   delivered=send_retained(handler,raw,target,journal=journal,ports=ports,current_authorized=authorized,gui_claim=dict(a,controller=controller))
   return True  # route handled even when a post-header stream aborted
  finally:
   if not delivered:release(scope,rid,a)
 finally:journal.close()
