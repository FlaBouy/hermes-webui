"""Staged authenticated-router extension: manual passive preview, no dispatch.

The existing server authenticates GET/POST; registration puts POST after its
existing CSRF guard. No public route, provider writer or scheduler is added.
Mail collection reuses the existing profile-scoped authorized read client.
"""
from dataclasses import dataclass
from pathlib import Path
import asyncio
import fcntl
import html
import hashlib
import json
import logging
import os
import sqlite3
from urllib.parse import parse_qs
import uuid

from .pa_brief_preview import PassiveBriefStore, PassiveAdapter
from .pa_daily_brief import Clock

LEGACY_ROUTINE='manual-daily-brief-preview:v1'
ROUTINE=LEGACY_ROUTINE
COMPLETED_ROUTINE='daily-brief-source-complete:v2'
BASE='/api/biggy/pa/daily-brief'
SCRIPT='pa_daily_brief_preview.js'
STYLE='pa_daily_brief_preview.css'


def asset_url(name):
    # Static serving uses this repository's static directory. Recompute on each
    # view so a static publication never reuses an immutable content URL.
    path = Path(__file__).resolve().parent.parent / 'static' / name
    url = '/static/' + name
    try:
        version = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return url  # Missing assets remain ordinary 404s, never stale fingerprints.
    return url + '?v=' + version


def no_symlinks(path):
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts:raise ValueError('absolute qualified path required')
    if any(p.is_symlink() for p in (path,*path.parents)):
        raise ValueError('symlink state rejected')
    return path


def request_identity(value):
    if not isinstance(value,str) or str(uuid.UUID(value))!=value:
        raise ValueError('canonical request UUID required')
    return value


@dataclass(frozen=True)
class PreviewConfig:
    profile_home: Path
    state_root: Path
    profile: str='biggy'
    routine_id: str=ROUTINE

    def validate(self):
        home=no_symlinks(self.profile_home);root=no_symlinks(self.state_root)
        if self.profile!='biggy' or self.routine_id not in {LEGACY_ROUTINE,COMPLETED_ROUTINE} or root!=home/'webui-state':
            raise ValueError('qualified Biggy manual preview authority required')
        if not home.is_dir() or not root.is_dir():raise ValueError('existing profile state required')
        no_symlinks(self.directory);no_symlinks(self.journal);no_symlinks(self.marker)
        return self

    @property
    def directory(self):
        return self.state_root/('daily-brief-source-complete-v2' if self.routine_id==COMPLETED_ROUTINE else 'daily-brief-preview')
    @property
    def journal(self):return self.directory/'snapshots.sqlite'
    @property
    def marker(self):return self.directory/'enrollment.json'
    @property
    def pin(self):return {'schema':1,'profile':self.profile,'routine_id':self.routine_id,'journal':'snapshots.sqlite'}


def active_config():
    from api.profiles import get_active_hermes_home,get_active_profile_name
    home=Path(get_active_hermes_home())
    root=Path(os.environ.get('HERMES_WEBUI_STATE_DIR',str(home/'webui-state')))
    return PreviewConfig(home,root,get_active_profile_name(),COMPLETED_ROUTINE).validate()


class PreviewService:
    def __init__(self,config,adapter_factory,clock=Clock()):
        self.config=config.validate();self.adapter_factory=adapter_factory;self.clock=clock

    def empty(self,request):
        return {'schema':'pa.brief.preview.v1','profile':self.config.profile,
                'routine_id':self.config.routine_id,'request_id':request,'state':'not_collected',
                'accepted':False,'execution':'not_started','delivery':'not_started','snapshot':None}

    def _enrolled(self):
        c=self.config.validate()
        if not c.marker.is_file():raise ValueError('storage enrollment unavailable')
        if c.directory.stat().st_mode & 0o077:raise ValueError('private directory required')
        if c.marker.stat().st_mode & 0o077:raise ValueError('private enrollment required')
        if c.marker.stat().st_size>2048 or json.loads(c.marker.read_text())!=c.pin:
            raise ValueError('storage enrollment drift')
        if not c.journal.is_file():raise ValueError('enrolled journal missing; review required')
        if c.journal.stat().st_mode & 0o077:raise ValueError('private journal required')
        with c.journal.open('rb') as file:header=file.read(100)
        if len(header)>=20 and header[18:20]!=b'\x01\x01':
            raise ValueError('WAL or unknown journal requires review')
        return PassiveBriefStore.open_existing(c.journal,c.profile,c.routine_id,self.clock)

    def _legacy_result(self,request):
        if self.config.routine_id!=COMPLETED_ROUTINE:return None
        legacy=PreviewConfig(self.config.profile_home,self.config.state_root,
                             self.config.profile,LEGACY_ROUTINE).validate()
        if not legacy.directory.exists():return None
        if not legacy.marker.exists() and not legacy.journal.exists():
            # Source journal can predate any manual preview enrollment. Do not
            # initialize a preview just to recover a source-only directory.
            source_files={'usps-source-v2.enrollment.json','usps-source-v2.sqlite','usps-source-v2.lock'}
            if {p.name for p in legacy.directory.iterdir()}<=source_files:return None
        # Never adopt, initialize or repair a legacy journal during recovery.
        result=PreviewService(legacy,self.adapter_factory,self.clock)._enrolled().get_preview(request)
        return result if result.get('accepted') is True else None

    def preview(self,request):
        from api.smedley_brief_display import compose
        original=self._saved_preview(request)
        try:return compose(original,self.config.profile_home,now=self.clock.now(),refresh_tasks=True)
        except (ValueError,OSError,sqlite3.Error):
            return dict(original,smedley_contribution_gap='Dated contribution unavailable; saved collection retained')

    def _saved_preview(self,request):
        request_identity(request);c=self.config.validate()
        from api.pa_brief_auto_prepare import attach_auto_prepare_metadata
        from api.pa_brief_current_refresh import lookup_current_refresh
        current=lookup_current_refresh(c,request)
        if current is not None:
            if current.get('state')=='collection_uncertain':
                # Read an existing exact Core final without recollection, commit or ACK.
                from api.core_record_orchestration import retained_record_result
                try:
                    final=retained_record_result(request,c.profile+':'+current['session_id'],state_dir=c.state_root/'biggy-gpt')
                except FileNotFoundError:
                    final=None
                except ValueError as exc:
                    if str(exc)!='request_receipt_missing':raise
                    final=None
                if final is not None:
                    from api.pa_brief_current_refresh import project_retained_current_refresh
                    return project_retained_current_refresh(c,request,final)
                from api.biggy_gpt_readiness import scope_readiness
                readiness=scope_readiness(c.profile+':'+current['session_id'],request,state_dir=c.state_root/'biggy-gpt')
                current['native_readiness']={key:readiness[key] for key in ('clean','reason','request_absent')}
            return attach_auto_prepare_metadata(current,c,self.clock)
        legacy=self._legacy_result(request)
        if legacy is not None:return attach_auto_prepare_metadata(legacy,c,self.clock)
        # Page entry and recovery do not create even a lock file or directory.
        if not c.directory.exists():return attach_auto_prepare_metadata(self.empty(request),c,self.clock)
        return attach_auto_prepare_metadata(self._enrolled().get_preview(request),c,self.clock)

    def current_request(self):
        """Read the first existing v2 day request; never collect/register on GET."""
        from api.pa_brief_current_refresh import current_refresh_request
        current=current_refresh_request(self.config)
        if current is not None:return current
        return self.saved_request()

    def saved_request(self):
        """Today's prepared current refresh when committed; else legacy day binding."""
        from api.pa_brief_current_refresh import current_refresh_request
        committed=current_refresh_request(self.config,committed_only=True)
        if committed is not None:return committed
        from api.pa_brief_auto_prepare import prepared_request_id
        prepared=prepared_request_id(self.config,self.clock)
        if prepared is not None:
            return prepared
        if self.config.routine_id!=COMPLETED_ROUTINE or not self.config.directory.exists():return None
        from .pa_daily_brief import ZONE
        day=self.clock.now().astimezone(ZONE).date().isoformat()
        store=self._enrolled()
        with store._db(readonly=True) as db:
            row=db.execute('SELECT id FROM requests WHERE day=? ORDER BY rowid LIMIT 1',(day,)).fetchone()
        return request_identity(row[0]) if row else None

    def view_requests(self):
        """Keep current operational custody separate from latest committed facts."""
        return self.current_request(), self.saved_request()

    def _storage_for_collect(self):
        c=self.config.validate()
        c.directory.mkdir(mode=0o700,exist_ok=True)
        c.validate()
        if c.directory.stat().st_mode & 0o077:raise ValueError('private directory required')
        lock=c.directory/'initialization.lock';no_symlinks(lock)
        fd=os.open(lock,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX)
            c.validate()
            if c.marker.exists():return self._enrolled()
            if set(p.name for p in c.directory.iterdir())!={'initialization.lock'}:
                raise ValueError('unregistered storage requires review')
            # Enrollment commits before database creation. A crash/lost database
            # must not silently reset the once-per-day collection reservation.
            marker_fd=os.open(c.marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(marker_fd,'w') as f:
                json.dump(c.pin,f,sort_keys=True);f.flush();os.fsync(f.fileno())
            db_fd=os.open(c.journal,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            os.close(db_fd)
            return PassiveBriefStore(c.journal,c.profile,c.routine_id,self.clock)
        finally:
            fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)

    async def collect(self,request):
        request_identity(request)
        legacy=self._legacy_result(request)
        if legacy is not None:return legacy
        store=self._storage_for_collect()
        adapters=tuple(self.adapter_factory(self.config))
        return await store.collect(request,adapters)


def passive_sources(config, *, captured_mail=None, mail_evidence=None,
                    calendar_context=None, owner_feed_evidence=None):
    # Planner is a local source authority, read only on explicit collection.
    # HAL collector envelopes cannot yet establish source-age provenance.
    from .pa_planner_passive_cache import read_passive_cache, project_brief_planner_cache
    from .pa_passive_composition import cached_adapter
    cache=read_passive_cache(config.state_root/'office-planner/tasks.sqlite',
                             profile_root=config.profile_home,state_root=config.state_root,
                             profile_id=config.profile,qualified=True)
    cache=project_brief_planner_cache(cache,profile_id=config.profile)
    planner=cached_adapter(config.profile,'planner','planner-passive-v1',cache)
    from .pa_projects_passive_cache import read_projects_cache
    projects_cache=read_projects_cache(config.state_root/'projects.json',
                                     state_root=config.state_root,profile_id=config.profile,
                                     qualified=True)
    projects=cached_adapter(config.profile,'projects_gui','projects-passive-v1',projects_cache)
    if getattr(config,'routine_id',LEGACY_ROUTINE)==COMPLETED_ROUTINE:
        from .pa_project_progress_read import progress_adapter
        projects=progress_adapter(config)
    # Evidence comes only from qualified server-side callers, never request
    # bodies. Missing source clocks stay unavailable rather than using a HAL
    # heartbeat or replaying a historical qualification receipt as live data.
    from .pa_source_factory_evidence import source_evidence_adapters
    source_adapters=source_evidence_adapters(config,calendar_context=calendar_context,
                                           owner_feed_evidence=owner_feed_evidence)
    hal_oura=PassiveAdapter('oura',config.profile,'private-restricted-v1')
    if getattr(config,'routine_id',LEGACY_ROUTINE)==COMPLETED_ROUTINE and owner_feed_evidence is None:
        from .pa_public_source_reads import public_adapters
        from .pa_existing_calendar_read import calendar_adapter
        from .pa_hal_dashboard_brief import hal_owner_feed_adapters
        hal_silver,hal_oura=hal_owner_feed_adapters(config.profile)
        source_adapters=tuple(
            a for a in source_adapters
            if a.source_id not in {'weather','weather_alerts','calendar','football','silver'}
        )+public_adapters(config.profile)+(calendar_adapter(config),hal_silver)
    mail=()
    if captured_mail is not None or mail_evidence is not None:
        from .pa_usps_mail_composition import classify_mail_thread,usps_mail_adapter
        if not isinstance(mail_evidence,dict) or set(mail_evidence)!={'message_id','observed_at','sender_qualified','digest_date'}:
            raise ValueError('exact trusted captured-mail evidence required')
        if mail_evidence['sender_qualified'] is not True:
            raise ValueError('authenticated sender evidence required')
        digest=classify_mail_thread(config.profile,captured_mail,**mail_evidence)
        mail=(usps_mail_adapter(config.profile,digest),)
    else:
        from .pa_usps_ingestion import automatic_mail_adapter
        mail_config=(PreviewConfig(config.profile_home,config.state_root,config.profile,LEGACY_ROUTINE)
                     if getattr(config,'routine_id',LEGACY_ROUTINE)==COMPLETED_ROUTINE else config)
        if getattr(config,'routine_id',LEGACY_ROUTINE)==COMPLETED_ROUTINE:
            from .pa_existing_mail_read import combined_mail_adapter
            mail=(combined_mail_adapter(config,mail_config),)
        else:mail=(automatic_mail_adapter(mail_config),)
    return (planner,projects,*source_adapters,*mail,hal_oura)


def collect_current_refresh(config, data, *, session_loader=None, core_voice=None, commit=None, reserve=None):
    """Authenticated explicit refresh through the ordinary native/Core path.

    No adapters are constructed here. Their sole read happens behind retained
    SOURCE_REQUESTED and the fsynced Brief source reservation. The endpoint never
    synthesizes a native plan, Core receipt, source packet or assistant answer.
    """
    from datetime import datetime
    from zoneinfo import ZoneInfo
    from api.profiles import get_active_profile_name
    from api.native_gpt_entry import conversation_scope_for
    if (not isinstance(data,dict) or set(data) not in ({'request_id','session_id','mode'}, {'request_id','session_id','mode','prior_request_id'})
            or data.get('mode')!='current_refresh' or config.profile!='biggy'
            or get_active_profile_name()!='biggy'):
        raise ValueError('Brief refresh scope invalid')
    rid=request_identity(data['request_id']);sid=data['session_id']
    if not isinstance(sid,str) or not sid or len(sid)>128:
        raise ValueError('Brief refresh session invalid')
    if session_loader is None:
        from api.models import get_session
        session_loader=get_session
    session=session_loader(sid)
    if (getattr(session,'session_id',None)!=sid or getattr(session,'profile',None)!='biggy'
            or getattr(session,'readonly',False) or getattr(session,'parent_session_id',None)):
        raise ValueError('Brief refresh session unqualified')
    if getattr(session,'active_stream_id',None) or getattr(session,'pending_user_message',None):
        raise ValueError('Brief refresh session busy')
    scope=conversation_scope_for(session)
    from api.core_record_orchestration import retained_record_result
    def retained():
        try:return retained_record_result(rid,scope,state_dir=config.state_root/'biggy-gpt')
        except FileNotFoundError:return None
        except ValueError as exc:
            if str(exc)=='request_receipt_missing':return None
            raise
    def uncertain():
        return {'schema':'pa.brief.preview.v1','profile':'biggy','routine_id':config.routine_id,
                'request_id':rid,'session_id':sid,'current_refresh_id':rid,'view_kind':'current_refresh',
                'state':'collection_uncertain','accepted':True,'execution':'unknown','delivery':'not_started',
                'snapshot':None,'source_complete':False,'final_answer':False}
    result=retained()
    if result is None:
        if reserve is None:
            from api.pa_brief_current_refresh import reserve_current_refresh
            reserve=reserve_current_refresh
        # Once reserved, a lost or unknown outcome is not permission to invoke
        # native/Core again. GET/final reconstruction is the recovery path.
        reservation=reserve(config,rid,sid,prior_request_id=data['prior_request_id']) if 'prior_request_id' in data else reserve(config,rid,sid)
        if isinstance(reservation,dict) and 'independent_required' in reservation:
            pending=reservation['independent_required']
            if (reservation.get('owned') is not False or reservation.get('intent') is not None
                    or pending.get('profile')!=config.profile or pending.get('view_kind')!='current_refresh'
                    or pending.get('request_id')==rid or not isinstance(pending.get('session_id'),str)):
                raise ValueError('Brief independent refusal unqualified')
            return {'schema':'pa.brief.preview.v1','profile':config.profile,'routine_id':config.routine_id,
                    'request_id':rid,'session_id':sid,'view_kind':'current_refresh',
                    'state':'collection_failed','execution':'not_started','delivery':'not_started',
                    'snapshot':None,'final_answer':False,'replay_allowed':False,
                    'pre_admission_refusal':'independent_refresh_required','intent_reserved':False,
                    'no_effect':True,'attempted_request':dict(data),'independent_requirement':pending}
        if isinstance(reservation,dict) and 'refused' in reservation:
            from api.pa_brief_current_refresh import preadmission_refusal
            return preadmission_refusal(config,rid,sid,reservation['refused']['reason'])
        if not isinstance(reservation,dict) or type(reservation.get('owned')) is not bool:
            raise ValueError('Brief refresh reservation unqualified')
        intent=reservation.get('intent')
        if (not isinstance(intent,dict) or intent.get('request_id')!=rid
                or intent.get('session_id')!=sid or intent.get('profile')!='biggy'):
            raise ValueError('Brief refresh reservation scope mismatch')
        from api.core_brief_source import valid_day
        day=intent.get('local_date')
        if not valid_day(day):raise ValueError('Brief refresh date unqualified')
        if reservation['owned'] is not True:
            pending=reservation.get('pending')
            if isinstance(pending,dict) and pending.get('execution')=='not_started' and pending.get('request_id')==rid and pending.get('session_id')==sid:
                return pending
            if (isinstance(pending,dict) and pending.get('terminal_attested') is True
                    and pending.get('state')=='collection_failed' and pending.get('request_id')==rid
                    and pending.get('session_id')==sid and pending.get('profile')=='biggy'
                    and pending.get('final_answer') is False and pending.get('replay_allowed') is False):
                return pending
            return uncertain()
        if core_voice is None:
            from api.routes import _request_core_voice
            core_voice=_request_core_voice
        objective=('Collect a current Daily Brief refresh for Chicago local date '+day+'. '
            'Use admitted daily_brief records_read with request_id and refresh_id '+rid+'. '
            'Preserve every section and truthful individual source clocks, gaps and restrictions. '
            'Oura may include only the admitted HAL cache wellness summary, with unknown metric sample clocks; otherwise keep it restricted. YouTube includes only newest public uploads from current subscriptions through the admitted media contract; missing connection and partial coverage remain explicit. No messages, scheduling or source writes.')
        generation=getattr(session,'_home_generation',0)
        try:
            result=core_voice(session,objective,history=getattr(session,'messages',None),
                personality='biggy',system_context='Daily Brief current_refresh '+day+'; original request UUID '+rid,
                conversation_request_id=rid,conversation_scope=scope,structured_native_governed_plan=True,
                _daily_brief_refresh=(rid,sid))
        except (ValueError,TypeError,KeyError,OverflowError) as exc:
            from api.pa_brief_current_refresh import record_start_failure
            try:
                failure=record_start_failure(config,rid,sid,exc)
            except (ValueError,OSError):
                # Some native state may exist. Preserve uncertainty and do not replay.
                logging.getLogger(__name__).warning('Brief native entry failed after reservation; request=%s type=%s outcome=uncertain',rid,type(exc).__name__)
                return uncertain()
            logging.getLogger(__name__).warning('Brief native entry rejected; request=%s type=%s code=%s',rid,failure['error_type'],failure['error_code'])
            return failure
        if (getattr(session,'session_id',None)!=sid or getattr(session,'profile',None)!='biggy'
                or getattr(session,'_home_generation',0)!=generation):
            raise ValueError('Brief refresh session changed')
    if isinstance(result,dict) and result.get('delivery_state')=='history_reconciliation_required':
        from api.pa_brief_current_refresh import record_preadmission_refusal
        return record_preadmission_refusal(config,rid,sid,result)
    if isinstance(result,dict) and result.get('delivery_state') in {'pending','delivery_uncertain','submitting','submitted','in_progress','awaiting_governed_handoff'}:
        return uncertain()
    if isinstance(result,dict) and result.get('backend')=='gpt' and result.get('delivery_state') not in (None,'completed'):
        from api.pa_brief_current_refresh import record_start_failure
        # A returned routing refusal used to be converted into a generic HTTP 400.
        # Never infer failure from a routing label if the native journal contains this request.
        reason=result.get('brief_error_code') or result.get('delivery_state')
        try:
            failure=record_start_failure(config,rid,sid,ValueError(str(reason)))
        except (ValueError,OSError):
            return uncertain()
        logging.getLogger(__name__).warning('Brief native start refused; request=%s code=%s',rid,failure['error_code'])
        return failure
    if not isinstance(result,dict):raise ValueError('Brief refresh result missing')
    receipt=result.get('core_disposition_receipt');packet=result.get('source_packet')
    if (not isinstance(receipt,dict) or receipt.get('phase')!='final_disposition'
            or receipt.get('request_id')!=rid or receipt.get('session_id')!=sid
            or receipt.get('conversation_scope_hash')!=hashlib.sha256(scope.encode()).hexdigest()
            or receipt.get('namespace')!='daily_brief' or receipt.get('profile')!='biggy'
            or receipt.get('answer_scope')!='qualified_daily_brief_sources_only'
            or receipt.get('permitted') is not True
            or receipt.get('status') not in {'COMPLETED','PARTIAL_EVIDENCE'}
            or not isinstance(packet,dict) or packet.get('namespace')!='daily_brief'
            or packet.get('refresh_id')!=rid or packet.get('request_id')!=rid
            or packet.get('session_id')!=sid or packet.get('profile')!='biggy'
            or type(packet.get('complete')) is not bool
            or receipt.get('status')!=('COMPLETED' if packet['complete'] else 'PARTIAL_EVIDENCE')
            or receipt.get('final_answer') is not packet.get('complete')):
        raise ValueError('Brief refresh final scope unqualified')
    # Persist only the reconstructed exact saved journal receipt. A caller dict
    # alone cannot be promoted as an authenticated outcome.
    saved=retained()
    if saved is None or saved.get('core_disposition_receipt')!=receipt or saved.get('source_packet')!=packet:
        raise ValueError('Brief refresh final not retained')
    if commit is None:
        from api.pa_brief_current_refresh import commit_current_refresh
        commit=commit_current_refresh
    committed=commit(config,saved,rid)
    from api.biggy_gpt import acknowledge_history
    acknowledge_history(rid)  # Durable Brief receipt, not an invented assistant answer.
    return committed


def session_csrf_token(handler):
    # Existing index-shell session derivation; no new auth material or policy.
    from api.auth import csrf_token_for_session,is_auth_enabled,parse_cookie,verify_session
    if not is_auth_enabled():return ''
    cookie=getattr(handler,'_trusted_auth_session_cookie_value',None) or parse_cookie(handler)
    return (csrf_token_for_session(cookie) or '') if cookie and verify_session(cookie) else ''


def view_shell(config,csrf_token='',request=None,saved_request=None,prepared_request=None):
    request=request_identity(request) if request is not None else str(uuid.uuid4())
    saved=request_identity(saved_request) if saved_request is not None else ''
    prepared=''
    if prepared_request is not None:
        prepared=request_identity(prepared_request)
    return ('<!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">'
            '<title>Daily Brief preview</title><link rel="stylesheet" href="'+asset_url(STYLE)+'"></head><body>'
            '<main id="daily-brief-preview" data-request-id="'+request+'" data-saved-request-id="'+saved+'" data-prepared-request-id="'+prepared+'" data-profile="'+html.escape(config.profile,quote=True)+
            '" data-routine-id="'+html.escape(config.routine_id,quote=True)+'" data-csrf-token="'+html.escape(csrf_token,quote=True)+'"></main><script src="'+asset_url('pa_brief_workflow.js')+'" defer></script><script src="'+asset_url(SCRIPT)+'" defer></script></body></html>')


def handle(handler,parsed,post=False,*,service=None,responder=None,csrf_resolver=None):
    """Called only by existing authenticated router; POST after CSRF guard."""
    paths={BASE+'/collect'} if post else {BASE+'/preview',BASE+'/view'}
    if parsed.path not in paths:return False
    if responder is None:
        from api.helpers import j
        responder=j
    try:
        service=service or PreviewService(active_config(),passive_sources)
        query=parse_qs(parsed.query,keep_blank_values=True)
        if post:
            if query:raise ValueError('query overrides rejected')
            length=int(handler.headers.get('Content-Length','0'))
            if not 0<length<=512:raise ValueError('bounded request required')
            if handler.headers.get('Content-Type','').split(';')[0]!='application/json':raise ValueError('JSON required')
            data=json.loads(handler.rfile.read(length))
            if isinstance(data,dict) and data.get('mode')=='current_refresh':
                result=collect_current_refresh(service.config,data)
            else:
                if not isinstance(data,dict) or set(data)!={'request_id'}:raise ValueError('exact request contract required')
                # Legacy unscoped POST is READY readback only; never starts collection.
                result=service.preview(data['request_id'])
                if (result.get('accepted') is not True or result.get('state')!='ready'
                        or not isinstance(result.get('snapshot'),dict)):
                    raise ValueError('current_refresh scope required; no legacy collection started')
            return responder(handler,result,status=202 if result.get('state')=='collection_uncertain' else 200,extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/preview' and query=={'workers':['1']}:
            from api.auth import ensure_trusted_auth_session, trusted_session_allows_active_profile
            principal=ensure_trusted_auth_session(handler)
            if (not principal or principal.get('auth_type') not in {None,'password','trusted'}
                    or not trusted_session_allows_active_profile(principal) or service.config.profile!='biggy'):
                return responder(handler,{'error':'Signed-in Biggy owner required'},status=403,extra_headers={'Cache-Control':'no-store'})
            from api.biggy_worker_awareness import Read, observe
            # Explicit authenticated owner click only; saved-view opening never calls this.
            packet=observe(Read(('paperclip','temporal'),'queue'))
            return responder(handler,dict(packet,schema='pa.brief.worker-observation.v1'),extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/preview' and query=={'auburn':['1']}:
            from api.pa_brief_auburn_display import read_auburn_display
            return responder(handler,read_auburn_display(service.config),extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/preview' and query=={'inbox':['1']}:
            from api.pa_brief_inbox_display import read_inbox_display
            return responder(handler,read_inbox_display(service.config),extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/preview' and query=={'mail_watch':['1']}:
            from .pa_existing_mail_read import read_mail_watch_display
            return responder(handler,read_mail_watch_display(service.config),extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/preview' and query=={'owner_captures':['1']}:
            from api.pa_brief_owner_captures import read_owner_captures
            return responder(handler,read_owner_captures(service.config),extra_headers={'Cache-Control':'no-store'})
        if parsed.path==BASE+'/view':
            if query:raise ValueError('view query overrides rejected')
            req,saved=service.view_requests()
            body=view_shell(service.config,(csrf_resolver or session_csrf_token)(handler),req,saved,prepared_request=saved if saved else None).encode()
            handler.send_response(200)
            handler.send_header('Content-Type','text/html; charset=utf-8')
            handler.send_header('Content-Length',str(len(body)))
            handler.send_header('Cache-Control','no-store')
            handler.send_header('Content-Security-Policy',"default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'; form-action 'none'")
            handler.end_headers();handler.wfile.write(body);return True
        if set(query)!={'request_id'} or len(query['request_id'])!=1:raise ValueError('exact request query required')
        return responder(handler,service.preview(query['request_id'][0]),extra_headers={'Cache-Control':'no-store'})
    except (ValueError,TypeError,KeyError,OverflowError):
        return responder(handler,{'error':'Daily Brief request or storage binding rejected'},status=400,extra_headers={'Cache-Control':'no-store'})
    except (OSError,sqlite3.Error):
        return responder(handler,{'error':'Daily Brief storage unavailable; review required'},status=409,extra_headers={'Cache-Control':'no-store'})
