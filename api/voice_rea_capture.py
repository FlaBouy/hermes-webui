"""Explicit production-shaped REA capture; no automatic installation.

Only password/session-cookie authentication is supported. Trusted-proxy and
local-only authority require separately reviewed revalidation. The REA manager
is initialized lazily only if the verified provider actually selects REA.
"""
from pathlib import Path
from api.voice_rea_principal import ReaVoicePrincipal
from api.voice_rea_auth_fast import current_info

class ReaCaptureRefused(ValueError):pass

def build(*,admission,runtime_getter,session_getter,session_current_fast,profile_current_fast,visible,deadline_factory):
 if not all(callable(x) for x in (runtime_getter,session_getter,session_current_fast,profile_current_fast,visible,deadline_factory)):raise ReaCaptureRefused('capture_configuration_invalid')
 def capture(handler,session,turn_id,request_id):
  from api import auth,models,profiles
  from api.config import STATE_DIR
  from api.biggy_rea_web import digest
  home=Path(profiles.get_hermes_home_for_profile('biggy'));expected_state=home/'webui-state'
  if not visible('biggy',handler) or home!=Path(profiles.get_active_hermes_home()) or Path(STATE_DIR)!=expected_state:raise ReaCaptureRefused('capture_profile_unavailable')
  cookie=auth.parse_cookie(handler);initial=auth.get_session_info(cookie) if cookie else None
  if not isinstance(initial,dict) or initial.get('auth_type')=='trusted':raise ReaCaptureRefused('capture_auth_unavailable')
  info=auth.ensure_trusted_auth_session(handler)
  if not isinstance(info,dict) or info.get('token')!=initial.get('token') or not auth.trusted_session_allows_active_profile(info):raise ReaCaptureRefused('capture_auth_unavailable')
  actor=digest({'server_session':info['token'],'profile':'biggy'});owner={'actor_hash':actor,'qualified':True,'auth_type':'biggy_session','expires_at':int(info['expiry'])}
  class LazyManager:
   def get(self):
    from api.biggy_rea_web import Manager,_MANAGERS,_LOCK
    if Path(STATE_DIR)!=expected_state or Path(profiles.get_active_hermes_home())!=home:raise ReaCaptureRefused('capture_profile_changed')
    with _LOCK:
     manager=_MANAGERS.setdefault(str(STATE_DIR),None)
     if manager is None:
      manager=_MANAGERS[str(STATE_DIR)]=Manager(expected_state/'rea-websites',Path(__file__).with_name('biggy-rea-browser.mjs'))
     return manager
   def start_internal(self,**kw):return self.get().start_internal(**kw)
   def owned(self,*a):return self.get().owned(*a)
   def internal_session(self,*a):return self.get().internal_session(*a)
  manager=LazyManager()
  def authorize(operation,actual,tid,rid,request):
   if actual is not session or tid!=turn_id or rid!=request_id:raise ReaCaptureRefused('capture_binding_changed')
   if operation in {'capture','bind'}:
    from api.voice_session_lock import voice_session_locks
    with voice_session_locks(admission.owner.lock,admission.session_lock(session.session_id)),admission.lock:
     row=admission.pending.get(tid)
     if not row or row['session'] is not session or row['args'][:3]!=(session.session_id,tid,rid) or row['stage']!='reserved' or admission.session_getter(session.session_id) is not session:raise ReaCaptureRefused('capture_turn_changed')
     text=admission._check(session,tid,row['lease_hash'],row['press'],row['selection'],row['transport'])
     if operation=='bind':
      result=admission.verifier.get_verified_result(session.session_id,tid)
      if not row.get('provider_completed') or not isinstance(result,dict) or result.get('kind')!='tool' or result.get('tool_arguments',{}).get('rea_request')!=request:raise ReaCaptureRefused('capture_provider_choice_changed')
     if not isinstance(text,str) or not text.strip():raise ReaCaptureRefused('capture_turn_changed')
   elif operation=='start':
    with admission.lock:row=admission.pending.get(tid);call=row.get('core_call') if row else None
    admission.authorize_tool_dispatch(session,call)
    if not isinstance(call,dict) or call.get('capability_id')!='rea.website.start' or (call.get('input') or {}).get('rea_request')!=request:raise ReaCaptureRefused('capture_dispatch_changed')
   elif operation=='observe':
    runtime=runtime_getter()
    if runtime.rea_principal(session,tid,rid) is None or session_getter(session.session_id) is not session:raise ReaCaptureRefused('capture_session_changed')
   else:raise ReaCaptureRefused('capture_operation_invalid')
  return ReaVoicePrincipal(session=session,turn_id=turn_id,request_id=request_id,deadline=deadline_factory(session,turn_id,request_id),handler=handler,read_owner=lambda _: (manager,actor,owner),read_cookie=auth.parse_cookie,read_auth=auth.get_session_info,session_getter=session_getter,profile_current=lambda:Path(STATE_DIR)==expected_state and Path(profiles.get_active_hermes_home())==home,authorize=authorize,read_auth_fast=current_info,profile_current_fast=profile_current_fast,session_current_fast=session_current_fast)
 return capture
