"""Existing-server PTT mount. Off until explicitly enabled; no independent listener."""
import os,json,uuid,threading,sqlite3,stat,re,logging
from datetime import datetime,timezone,timedelta
from dataclasses import replace
from .existing_webui import Target,ReuseJournal,ExistingWebUiReuse,bind_existing_routes
from .wire_host import decode_audio,handle_candidate
from .pinned_local_asr import prepare_pinned_existing_asr
PREFIX='/api/phone-watch/ptt/'
_bindings={};_lock=threading.RLock()

class ProfileJournal(ReuseJournal):
 def __init__(self):
  from api.config import STATE_DIR
  root=STATE_DIR/'phone-watch-ptt'
  if root.is_symlink():raise ValueError('state path rejected')
  root.mkdir(mode=0o700,exist_ok=True)
  info=root.stat()
  if info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o077:raise ValueError('private state required')
  self.path=root/'ingress.sqlite3'
  if self.path.is_symlink():raise ValueError('state path rejected')
  if not self.path.exists():
   try:fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
   except FileExistsError:pass
  self.db=sqlite3.connect(self.path,timeout=2,isolation_level=None);self.db.row_factory=sqlite3.Row
  self.db.execute('PRAGMA synchronous=FULL')
  self.db.execute('CREATE TABLE IF NOT EXISTS requests(owner TEXT,rid TEXT,device TEXT,conversation TEXT,fingerprint TEXT,state TEXT,sequence INTEGER,PRIMARY KEY(owner,rid))')
  self.db.execute('CREATE TABLE IF NOT EXISTS watch_binding(owner TEXT,rid TEXT,profile TEXT,epoch TEXT,audio_hash TEXT,chat_digest TEXT,peer TEXT,conversation TEXT,native_input_hash TEXT,native_thread_id TEXT,native_turn_id TEXT,http_start_seen INTEGER DEFAULT 0,PRIMARY KEY(owner,rid))')

def _restore_binding(principal,epoch,now):
 from .link_leases import restore
 journal=ProfileJournal()
 try:target=restore(journal.db,principal,epoch,now)
 finally:journal.close()
 if target is not None:
  if len(_bindings)>=100 and (principal,target.epoch) not in _bindings:return None
  _bindings[(principal,target.epoch)]=target
 return target

def handle_http(handler,parsed,method):
 from api import routes,helpers
 if not parsed.path.startswith(PREFIX):return False
 if os.environ.get('BIGGY_PHONE_WATCH_PTT_ENABLED')!='1':return helpers.j(handler,{'error':'PTT adapter is not activated'},status=503)
 # Presentation is an ordinary GUI read, admitted by the existing server
 # authentication and profile visibility. Device writes retain their stricter
 # owner/device principal below; no watch authority is created by this read.
 if method=='GET' and parsed.path==PREFIX+'presentation':
  from api.auth import check_auth,is_auth_enabled
  from api.profiles import get_active_profile_name
  if not is_auth_enabled():return helpers.j(handler,{'error':'Existing GUI access required'},status=403)
  if not check_auth(handler,parsed):return True
  from api.fleet_nats.http import auth_context
  from api.local_trust import classify_local_trust
  gui_principal,_,_=auth_context(handler)
  local=classify_local_trust(handler)
  local_gui=(local.get('trusted') is True and local.get('actor')=='local-socket' and local.get('reason')=='loopback'
    and all(getattr(handler,'_local_trust_'+key,None)==local.get(key) for key in ('actor','peer','reason')))
  if not gui_principal and not local_gui:return helpers.j(handler,{'error':'Existing GUI access required'},status=403)
  if get_active_profile_name()!='biggy' or not routes._check_same_origin_browser_request(handler,require_provenance=True) or not routes._check_csrf(handler):
   return helpers.j(handler,{'error':'Existing GUI access required'},status=403)
  if parsed.query:return helpers.j(handler,{'error':'No query parameters'},status=400)
  from .presentation import latest
  journal=ProfileJournal()
  try:
   result=latest(journal.db,get_session=lambda sid:routes.get_session(sid),session_visible=lambda session:routes._session_visible_to_active_profile(session.profile,handler))
   return helpers.j(handler,{'turn':result})
  finally:journal.close()
 from api.fleet_nats.http import auth_context
 principal,profile,_cookie=auth_context(handler)
 if not principal or profile!='biggy' or not routes._check_same_origin_browser_request(handler,require_provenance=True) or not routes._check_csrf(handler):
  return helpers.j(handler,{'error':'Existing owner/device access required'},status=403)
 now=datetime.now(timezone.utc);op=parsed.path[len(PREFIX):]
 if parsed.query:return helpers.j(handler,{'error':'No query parameters'},status=400)
 if method=='GET' and op=='conversations':
  with routes.LOCK:cached=list(routes.SESSIONS.values())
  rows=[{'session_id':s.session_id,'title':str(getattr(s,'title',None) or s.session_id)[:180]} for s in reversed(cached)
        if getattr(s,'profile',None)=='biggy' and routes._session_visible_to_active_profile(s.profile,handler)][:20]
  return helpers.j(handler,{'conversations':rows})
 if method!='POST' or op not in {'bind','resume','renew','unbind','submit','status','cancel','conversation-state','conversation-recover','prior-status','reply-audio','playback'}:return helpers.j(handler,{'error':'Unknown PTT operation'},status=404)
 envelope=None
 try:
  size=int(handler.headers.get('Content-Length') or 0)
  if not 0<size<=976432:raise ValueError('bounded request required')
  body=handler.rfile.read(size)
  if len(body)!=size:raise ValueError('truncated request')
  if op in {'reply-audio','playback'}:
   d=json.loads(body)
   if not isinstance(d,dict):raise ValueError('audio fields')
   from .link_leases import restore as restore_current
   journal=ProfileJournal()
   try:
    current_epoch=d.get('current_epoch')
    target=restore_current(journal.db,principal,current_epoch,datetime.now(timezone.utc))
    if target is None:return helpers.j(handler,{'error_code':'current_authorized_link_required'},status=403)
    ports=bind_existing_routes(local_asr_qualified=lambda:False,production_activation=True)
    def current_authorized(t):
     current=restore_current(journal.db,principal,t.epoch,datetime.now(timezone.utc))
     return current==t and ports.authorize(handler,t) is True
    if current_authorized(target)is not True:return helpers.j(handler,{'error_code':'current_authorized_link_required'},status=403)
    from . import presentation
    if op=='playback':
     expected={'request_id','current_epoch','sequence','stage','code','voice','playback_id'}
     if set(d)!=expected:raise ValueError('playback fields')
     from api import biggy_realtime
     if d['playback_id'] and str(uuid.UUID(d['playback_id']))!=d['playback_id']:raise ValueError('playback identity')
     if d['stage'] in {'completed','failed','paused'}:
      with biggy_realtime.OWNER.lock:biggy_realtime.OWNER.release_device_output(target,d['request_id'],d['playback_id'])
     changed=presentation.record(journal.db,target,d['request_id'],d['sequence'],d['stage'],d['code'],d['voice'])
     if changed:routes._publish_session_list_changed('watch_ptt:'+d['request_id'],profile=target.profile,session_id=target.conversation)
     return helpers.j(handler,{'recorded':True})
    from .prior_status import read_prior_status
    from .reply_audio import render_retained_reply,buffer_existing_voice,send_audio
    from api import biggy_realtime
    adapter=ExistingWebUiReuse(journal,ports)
    selected={}
    def read_reply(raw):
     original={k:raw[k]for k in ['request_id','enrollment_epoch','audio_sha256','current_epoch']}
     if raw['enrollment_epoch']==target.epoch:
      result=adapter.status(handler,target,target.peer,raw['request_id'],target.epoch,raw['audio_sha256'],now=datetime.now(timezone.utc))
     else:result=read_prior_status(handler,original,target,journal=journal,adapter=adapter,authorize=ports.authorize,now=datetime.now(timezone.utc))
     session=routes.get_session(target.conversation)
     matches=[row for row in session.messages if isinstance(row,dict)and row.get('role')=='assistant'and(row.get('voice_timing')or{}).get('request_id')==raw['request_id']]
     if len(matches)!=1 or matches[0].get('content')!=result.get('text'):raise ValueError('canonical reply mismatch')
     selected['row']=matches[0]
     return result
    def acquire_custody(rid,pid,digest):
     owner=biggy_realtime.OWNER;session=routes.get_session(target.conversation)
     identity=owner.device_output.identity(target,rid,pid,digest)
     def blocked(*,chief_already_admitted=False):
      from api.chief_gui.native_call import call_active
      return bool((not chief_already_admitted and call_active())or(owner.lease and owner.clock()<owner.lease['expires']and not(owner.lease.get('transport')=='watch_reply'and owner.lease.get('device_identity')==identity))or(owner.physical_intent and owner.clock()<owner.physical_intent['expires'])or session.session_id in owner.native_pending or getattr(session,'active_stream_id',None)or getattr(session,'pending_user_message',None))
     def authorized():
      from api.security_gate.outbound import enrolled
      return os.getenv('BIGGY_REALTIME_ENABLED')=='1'and current_authorized(target)and not enrolled('biggy')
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
    result=render_retained_reply(d,target,acquire_custody=acquire_custody,read_status=read_reply,authorize=current_authorized,
       speaker_for=lambda:biggy_realtime.result_speaker(selected.get('row')),voice_key_for=lambda:biggy_realtime.result_voice_id(selected.get('row')),
       render_audio=lambda text,check:buffer_existing_voice(biggy_realtime.open_existing_speech_audio(text,selected.get('row'),assert_custody=check)))
    send_audio(handler,result)
    return True
   finally:journal.close()
  if op=='prior-status':
   d=json.loads(body)
   if not isinstance(d,dict) or set(d)!={'request_id','enrollment_epoch','audio_sha256','current_epoch'}:raise ValueError('prior status fields')
   with _lock:target=_bindings.get((principal,d['current_epoch'])) or _restore_binding(principal,d['current_epoch'],now)
   if target is None or target.expires_at<=now:return helpers.j(handler,{'error':'Current authorized link required'},status=403)
   ports=bind_existing_routes(local_asr_qualified=lambda:False,production_activation=True)
   journal=ProfileJournal()
   try:
    from .prior_status import read_prior_status
    from .wire_host import receipt_output
    result=read_prior_status(handler,d,target,journal=journal,adapter=ExistingWebUiReuse(journal,ports),authorize=ports.authorize,now=now)
    return helpers.j(handler,receipt_output(d['request_id'],d['enrollment_epoch'],d['audio_sha256'],result))
   finally:journal.close()
  if op in {'conversation-state','conversation-recover'}:
   d=json.loads(body)
   expected={'epoch','session_id','watch_node'}|({'expected_stream'} if op=='conversation-recover' else set())
   if set(d)!=expected:raise ValueError('conversation control fields')
   with _lock:target=_bindings.get((principal,d['epoch'])) or _restore_binding(principal,d['epoch'],now)
   if target is None or target.expires_at<=now or target.owner!=principal or target.profile!=profile or target.conversation!=d['session_id'] or target.peer!=d['watch_node']:
    return helpers.j(handler,{'error':'Existing authorized watch link required'},status=403)
   from api import opencode_recovery,streaming
   from .conversation_controls import observe,apply
   def load():
    session=routes.get_session(target.conversation,metadata_only=True)
    if not routes._session_visible_to_active_profile(session.profile,handler):raise ValueError('conversation unavailable')
    return session
   def native():
    result=opencode_recovery.status(profile,target.conversation)
    from api import biggy_realtime
    with biggy_realtime.OWNER.lock:
     result['voice_busy']=biggy_realtime.OWNER.owns(target.conversation) or target.conversation in biggy_realtime.OWNER.native_pending
    return result
   with routes._get_session_agent_lock(target.conversation):
    if op=='conversation-state':result=observe(target,load(),native())
    else:result=apply(target,d['expected_stream'],load_session=load,native_status=native,cancel=streaming.cancel_stream,reconcile=lambda:opencode_recovery.reconcile(profile,session_id=target.conversation,stop=False))
   return helpers.j(handler,result)
  if op in {'bind','resume','renew','unbind'}:
   d=json.loads(body)
   with _lock:
    for key in list(_bindings):
     if _bindings[key].expires_at<=now:del _bindings[key]
    if op=='resume':
     if set(d)!={'epoch','session_id','watch_node'}:raise ValueError('resume fields')
     target=_bindings.get((principal,d['epoch'])) or _restore_binding(principal,d['epoch'],now)
     if (target is None or target.expires_at<=now or target.profile!='biggy'
          or target.conversation!=d['session_id'] or target.peer!=d['watch_node']):
      return helpers.j(handler,{'error':'Existing link unavailable; explicit renewal required'},status=410)
     session=routes.get_session(target.conversation,metadata_only=True)
     if session.profile!='biggy' or not routes._session_visible_to_active_profile(session.profile,handler):
      return helpers.j(handler,{'error':'Existing conversation unavailable'},status=403)
     return helpers.j(handler,{'owner':target.owner,'profile':'biggy','conversation':target.conversation,
         'epoch':target.epoch,'expires_at_ms':int(target.expires_at.timestamp()*1000),'new_link_created':False})
    if op=='unbind':
     if set(d)!={'epoch'}:raise ValueError('bind fields')
     from .link_leases import revoke
     journal=ProfileJournal()
     try:revoke(journal.db,principal,d['epoch'])
     finally:journal.close()
     _bindings.pop((principal,d['epoch']),None)
     return helpers.j(handler,{'disconnected':True,'cancelled':False})
    expected={'session_id','watch_node','renewal_request_id'} if op=='renew' else {'session_id','watch_node'}
    if set(d)!=expected or not isinstance(d['watch_node'],str) or not 1<=len(d['watch_node'])<=128:raise ValueError('bind fields')
    session=routes.get_session(d['session_id'],metadata_only=True)
    if session.profile!='biggy' or not routes._session_visible_to_active_profile(session.profile,handler):raise ValueError('conversation')
    existing=next((t for (owner,_),t in _bindings.items() if owner==principal and t.peer==d['watch_node'] and t.conversation==session.session_id),None)
    if op=='renew':
     from .link_leases import renew
     journal=ProfileJournal()
     try:
      try:existing=renew(journal.db,principal,session.session_id,d['watch_node'],d['renewal_request_id'],now,existing)
      except LookupError:return helpers.j(handler,{'error':'Renewal expired or revoked; explicit fresh watch action required'},status=410)
     finally:journal.close()
     if len(_bindings)>=100 and (principal,existing.epoch) not in _bindings:raise ValueError('binding capacity')
     _bindings[(principal,existing.epoch)]=existing
    if existing is None:
     if len(_bindings)>=100:raise ValueError('binding capacity')
     existing=Target(principal,'biggy',session.session_id,d['watch_node'],str(uuid.uuid4()),now+timedelta(hours=1));_bindings[(principal,existing.epoch)]=existing
    if op=='bind':
     from .link_leases import remember_bound
     journal=ProfileJournal()
     try:remember_bound(journal.db,existing,now)
     finally:journal.close()
    return helpers.j(handler,{'owner':existing.owner,'profile':'biggy','conversation':existing.conversation,'epoch':existing.epoch,'expires_at_ms':int(existing.expires_at.timestamp()*1000)})
  envelope=decode_audio(body)[0] if op=='submit' else json.loads(body)
  epoch=envelope.get('epoch') if op=='submit' else envelope.get('enrollment_epoch')
  with _lock:target=_bindings.get((principal,epoch)) or _restore_binding(principal,epoch,now)
  if target is None or target.expires_at<=now:return helpers.j(handler,{'error':'Connect this watch to the selected conversation first'},status=403)
  asr=prepare_pinned_existing_asr(production_activation=True)
  ports=bind_existing_routes(local_asr_qualified=asr.ready,transcribe_override=asr,production_activation=True)
  original=ports.authorize
  if op=='submit':
   def still_admitted(h,t):
    with _lock:active=_bindings.get((t.owner,t.epoch))==t
    return active and original(h,t)
   ports=replace(ports,authorize=still_admitted)
  journal=ProfileJournal()
  try:
   result=handle_candidate(handler,op,body,target=target,adapter=ExistingWebUiReuse(journal,ports),now=now)
   if op in {'submit','status','cancel'}:
    from . import presentation
    request_id=envelope.get('request',envelope.get('request_id'))
    state=result.get('state')if isinstance(result,dict)else None
    stage={'complete':'ready','failed':'failed','cancelled':'paused'}.get(state,'processing')
    try:
     if presentation.record(journal.db,target,request_id,0,stage,'request_'+stage):routes._publish_session_list_changed('watch_ptt:'+request_id,profile=target.profile,session_id=target.conversation)
    except (ValueError,TypeError,AttributeError):pass

  finally:journal.close()
  return helpers.j(handler,result)
 except Exception as exc:
  from .ptt_contract.admission import Rejected
  from .reply_audio import AudioRefused
  from .device_output import OutputRefused
  from api.biggy_realtime import Refused as VoiceRefused
  reason=str(exc) if isinstance(exc,(AudioRefused,OutputRefused))and re.fullmatch('[a-z0-9_]{1,96}',str(exc))else exc.code if isinstance(exc,Rejected) and re.fullmatch('[a-z0-9_]{1,96}',exc.code) else 'internal_refusal'
  rid=envelope.get('request',envelope.get('request_id')) if isinstance(envelope,dict) else None
  try:rid=str(uuid.UUID(rid))
  except (ValueError,TypeError,AttributeError):rid='unavailable'
  # Only bounded protocol metadata. No audio, transcript, headers, tokens or exception text.
  logging.getLogger(__name__).warning('Watch PTT refusal op=%s request=%s reason=%s',op if op in {'submit','status','cancel','bind','resume','renew','unbind','conversation-state','conversation-recover','prior-status'} else 'invalid',rid,reason)
  return helpers.j(handler,{'error':'PTT request refused or outcome uncertain; do not resubmit','error_code':reason,'request_id':rid},status=exc.status if isinstance(exc,VoiceRefused)else 409)
