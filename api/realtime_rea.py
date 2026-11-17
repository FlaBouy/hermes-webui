"""Browser Realtime adapter to the existing authenticated website REA workflow.

This adapter grants no capability or permission. The existing HTTP handler owns
profile/auth/CSRF integration, actor binding, URL validation and Core admission.
Only metadata and status notices are added; report prose remains Core-disposed.
"""
from __future__ import annotations
import hashlib
import copy
import threading
import json
import os
import time
import uuid
from pathlib import Path
from types import SimpleNamespace

REQUEST_SCHEMA = {'type':'object','additionalProperties':False,
    'properties': {'kind':{'type':'string','enum':['website']},
        'url':{'type':'string','maxLength':2048,'description':'Exact public website URL supplied by Rick in this conversation; never invent a URL.'},
        'question':{'type':'string','maxLength':2000,'description':'Rick\'s website-analysis objective; retain relevant same-conversation context.'}},
    'required':['kind','url','question']}
CAPABILITY_CONTEXT = '''Current Biggy GUI capability contract (rea-browser-v1).
REA means Re-Engineer Anything. For an explicit request to analyze a public website
with REA, use handoff_to_pa_core with rea_request {kind:"website", url:the exact
owner-supplied URL, question:the owner objective}. Resolve follow-ups from this
saved conversation. Never substitute web_research_read for REA. Omit read_plan
when using rea_request. Ask for a URL only if it is absent from this conversation.
CALLABLE: browser Realtime REA website analysis through the selected writable Biggy conversation,
existing owner authentication and exact Core authorization. It observes public
page structure/bundles and may capture a page image, then saves evidence/report
in this same conversation. A social/video URL does not guarantee access to the
video, its frames, animation, login-only content, or a complete analysis.
GUI_ONLY: REA full software investigation, local-file import, native/device tools,
provider setup and effectful catalog operations are not callable from this voice
lane. Their existing GUI paths and checks remain in effect.
OWNER_APPROVAL_REQUIRED: effects, foreign-code execution and device changes use
existing reviewed GUI confirmations; this tool cannot provide those confirmations.
UNAVAILABLE: no selected writable Biggy conversation, unavailable authentication,
runtime, provider, or denied/unconfirmed Core admission. Do not claim success.
General conversation stays here. Backend work is announced as an ARGUS handoff
by the interface. A handoff receipt is not a completed analysis. Report only the
retained outcome; interruption/uncertainty must never trigger automatic resends.'''
TERMINAL = {'completed','partial','error','cancelled','interrupted','cleanup_uncertain'}


def validate_request(raw, session=None):
    if not isinstance(raw,dict) or set(raw) != {'kind','url','question'} or raw['kind'] != 'website':
        raise ValueError('Only website REA is callable from this conversation.')
    from api.biggy_rea_web import validate_url
    url=validate_url(raw['url'])
    if session is not None:
        import re
        supplied=[]
        for row in session.messages[-80:]:
            if row.get('role')!='user':continue
            for candidate in re.findall(r'https?://[^\s<>"\u201c\u201d]+',str(row.get('content') or '')):
                try:supplied.append(validate_url(candidate.rstrip('.,;)')))
                except ValueError:pass
        if url not in supplied:
            raise ValueError('REA URL must have been supplied by the owner in this conversation.')
    if not isinstance(raw['question'],str) or not 1 <= len(raw['question'].strip()) <= 2000:
        raise ValueError('REA needs the owner website-analysis question (at most 2000 characters).')
    return {'kind':'website','url':url,'question':raw['question'].strip()}


def website_request_id(sid,rid):
    return str(uuid.uuid5(uuid.NAMESPACE_URL,'biggy-realtime-rea:'+sid+':'+rid))


def existing_http(handler,session,operation,data):
    """Re-enter the real existing handler with the original authenticated request."""
    from api.biggy_rea_web_http import handle_http
    from api.routes import get_session,_session_visible_to_active_profile
    from urllib.parse import urlencode
    method='POST' if operation=='start' else 'GET'
    response={}
    def capture(_handler,result,**kwargs):
        response.update(data=result,status=kwargs.get('status',200));return True
    handle_http(handler,SimpleNamespace(path='/api/biggy/rea/website/'+operation,
        query=urlencode(data) if method=='GET' else ''),method,data if method=='POST' else None,
        get_session=get_session,visible=_session_visible_to_active_profile,respond=capture)
    if not response:raise RuntimeError('REA handler returned no disposition.')
    return response


def publish(session,rid,state,message,*,blocking=True):
    """Commit once; read-only status defers instead of waiting on a report writer."""
    from api.routes import _get_session_agent_lock
    lock=_get_session_agent_lock(session.session_id)
    if not lock.acquire(blocking=blocking):return False
    try:return _publish_locked(session,rid,state,message)
    finally:lock.release()


def _publish_locked(session,rid,state,message):
    from api.routes import get_session,_session_is_subagent_view_only
    from api.biggy_realtime import OWNER
    current=get_session(session.session_id)
    if current is not session or current.profile!='biggy' or getattr(current,'read_only',False) or _session_is_subagent_view_only(current.session_id):
        raise PermissionError('Original Biggy conversation is no longer writable.')
    if any(r.get('rea_handoff_request_id')==rid and r.get('rea_status')==state for r in current.messages):return True
    row={'role':'assistant','content':message,'timestamp':int(time.time()),'source':'realtime_rea_status',
        'rea_handoff_request_id':rid,'rea_status':state,'final_answer':False}
    if state in TERMINAL:
        verified=verified_report(current,rid) is not None
        row.update(tts_owner='api_realtime_austin',voice_personality='biggy',
            voice_timing={'request_id':rid,'lane':'rea_terminal_notice'},
            spoken_text=completion_text(state,verified),delivery_state='completed',
            rea_completion={'session_id':current.session_id,'request_id':rid,
                'job_request_id':website_request_id(current.session_id,rid),
                'terminal_state':state,'report_verified':verified},
            biggy_result_audio_delivery={'state':'not_attempted','evidence':'no_playback_receipt'})
    before=list(current.messages)
    context=copy.deepcopy(getattr(current,'context_messages',None))
    current.messages.append(row)
    # Existing report persistence predates compressed Realtime projection.
    # Carry only its exact Core-disposed answer into an active projection.
    report=verified_report(current,rid)
    if state in TERMINAL and getattr(current,'context_messages',None) and report is not None:
        if not any(item.get('role')=='assistant' and item.get('content')==report.get('content') for item in current.context_messages):
            OWNER._context_append(current,report)
    OWNER._context_append(current,row)
    try:current.save()
    except Exception:
        current.messages[:]=before
        if context is not None:current.context_messages=context
        raise
    return True


def start(handler,session,rid,request,*,respond,body=None):
    wid=website_request_id(session.session_id,rid)
    try:
        from api.biggy_realtime import OWNER
        from api.realtime_read_authority import handoff_authority
        with OWNER.lock:lease=dict(OWNER._validate(session,body or {}))
        handoff_authority(session,body or {},lease,owner=OWNER)
        result=existing_http(handler,session,'start',{'session_id':session.session_id,'request_id':wid,
            'url':request['url'],'question':request['question']})
        data=result['data']
        if result['status']>=400:
            message='REA did not start: '+str(data.get('error','The existing workflow refused this request.'))
            publish(session,rid,'refused',message)
            return respond(handler,{'request_id':rid,'rea_request_id':wid,'accepted_request':True,
                'terminal':True,'final_answer':False,'error':message,'auto_resend':False},status=result['status'])
        state=data.get('status')
        publish(session,rid,'accepted','ARGUS received the REA website request for this conversation. This is not a completed analysis.')
        watch(session,rid,wid)
        return respond(handler,{'request_id':rid,'rea_request_id':wid,'accepted_request':True,
            'status':state,'final_answer':False,'auto_resend':False})
    except Exception:
        # A start might have crossed admission. Never claim nothing executed.
        message='REA submission is unconfirmed. Inspect this conversation\'s retained REA analysis; nothing was resent.'
        try:publish(session,rid,'uncertain',message)
        except Exception:pass
        return respond(handler,{'request_id':rid,'accepted_request':True,'final_answer':False,
            'error':message,'auto_resend':False},status=503)


def status(handler,session,body,*,respond):
    from api.config import STATE_DIR
    rid=body.get('request_id')
    if not isinstance(rid,str) or not 1<=len(rid)<=32:
        return respond(handler,{'error':'Invalid REA request identity.','auto_resend':False},status=400)
    key=hashlib.sha256((session.session_id+':'+rid).encode()).hexdigest()
    try:
        receipt=json.loads((Path(STATE_DIR)/'biggy-realtime-handoffs'/(key+'.json')).read_text())
        if receipt.get('session_id')!=session.session_id or receipt.get('request_id')!=rid or not receipt.get('rea_request'):
            raise ValueError('Unknown REA handoff.')
        result=existing_http(handler,session,'status',{'session_id':session.session_id,
            'request_id':website_request_id(session.session_id,rid)})
        if result['status']>=400:return respond(handler,result['data'],status=result['status'])
        data=result['data'];state=data.get('status');terminal=state in TERMINAL
        message='';ready=False
        if terminal:
            if state=='completed':message='REA website analysis completed. Its report is retained in this conversation.'
            else:message='REA website analysis '+str(state)+'. '+str(data.get('error') or 'The result is incomplete; inspect retained evidence.')
            # The existing manager publishes any verified report. This status is
            # lifecycle evidence only, never a substitute model answer.
            ready=publish(session,rid,state,message,blocking=False)
        return respond(handler,{'request_id':rid,'rea_request_id':data.get('request_id'),
            'session_id':session.session_id,'status':state,'terminal':terminal,
            'notification_ready':ready,'completion_delivery':delivery_state(session.session_id,rid),
            'message':message,'final_answer':False,'auto_resend':False})
    except (OSError,ValueError,KeyError):
        return respond(handler,{'error':'Original REA request is unavailable. Nothing was resent.','auto_resend':False},status=409)
    except Exception:
        return respond(handler,{'error':'REA status is unconfirmed. Nothing was resent.','auto_resend':False},status=503)


def terminal_message(state,error=None):
    if state=='completed':return 'REA website analysis completed. Its report is retained in this conversation.'
    return 'REA website analysis '+str(state)+'. '+str(error or 'The result is incomplete; inspect retained evidence.')


def watch(session,rid,wid):
    """Retain terminal failures even when the browser changes conversations.

    No inference, HTTP, retries or execution occurs here. The existing Manager
    owns the job; this observes only its already-admitted lifecycle metadata.
    """
    from api.config import STATE_DIR
    from api.biggy_rea_web import _MANAGERS,_LOCK
    from api.profiles import profile_scope_for_detached_worker
    root=str(Path(STATE_DIR))
    def run():
        with profile_scope_for_detached_worker('biggy',purpose='REA conversation status'):
            for _ in range(420):
                with _LOCK:
                    manager=_MANAGERS.get(root)
                    job=manager.jobs.get(wid) if manager else None
                    if not job or job.get('session_id')!=session.session_id:return
                    state,error=job.get('status'),job.get('error')
                if state in TERMINAL:
                    try:publish(session,rid,state,terminal_message(state,error))
                    except Exception:pass  # Source job remains authoritative; never replay.
                    return
                threading.Event().wait(1)
    threading.Thread(target=run,name='rea-conversation-status',daemon=True).start()


def verified_report(session,rid):
    expected='rea-report-'+website_request_id(session.session_id,rid)
    for row in reversed(session.messages):
        receipt=row.get('core_disposition_receipt') or {}
        if (row.get('role')=='assistant' and row.get('source')=='rea_website'
                and row.get('rea_website_request_id')==expected
                and receipt.get('status')=='COMPLETED' and receipt.get('permitted') is True
                and receipt.get('final_answer') is True and receipt.get('decision_kind')=='conversation'
                and receipt.get('conversation_reply')==row.get('content')
                and receipt.get('session_id')==session.session_id and receipt.get('request_id')==expected):
            return row
    return None


def completion_text(state,verified=False):
    if state=='completed':
        return ('The REA website analysis has finished. Its report is ready in this conversation, including its limitations.' if verified
            else 'The REA website analysis has finished, but a verified report was not confirmed. Its retained status is available here.')
    if state=='partial':
        return ('The REA website analysis returned partial evidence. Review the retained report and its limitations.' if verified
            else 'The REA website analysis returned partial evidence, but a verified report was not confirmed. Review the retained status.')
    return {
        'error':'The REA website analysis did not complete. Its status and any retained evidence are available here.',
        'cancelled':'The REA website analysis was cancelled. Any retained evidence may be partial.',
        'interrupted':'The REA website analysis was interrupted. It was not automatically rerun.',
        'cleanup_uncertain':'The REA website analysis ended with unconfirmed cleanup. Review the retained status before another analysis.',
    }[state]


def _delivery_path(sid,rid):
    from api.config import STATE_DIR
    return Path(STATE_DIR)/'realtime-rea-delivery'/(hashlib.sha256((sid+':'+rid).encode()).hexdigest()+'.json')


def _read_delivery(sid,rid):
    path=_delivery_path(sid,rid)
    try:
        fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    except FileNotFoundError:return None
    with os.fdopen(fd) as stream:
        value=json.load(stream)
    if value.get('session_id')!=sid or value.get('request_id')!=rid or value.get('job_request_id')!=website_request_id(sid,rid):
        raise ValueError('Completion delivery identity is unqualified.')
    return value


def delivery_state(sid,rid):
    try:
        value=_read_delivery(sid,rid)
        return {'state':value['state'],'evidence':value.get('evidence','no_playback_receipt')} if value else {'state':'not_attempted','evidence':'no_playback_receipt'}
    except (OSError,ValueError,KeyError):
        return {'state':'unknown','evidence':'delivery_journal_unavailable'}


def reserve_completion(handler,session,body,row):
    """Durable at-most-once reservation before the existing Austin boundary.

    A lost response, interrupted stream, process restart or reconnect must not
    turn this reservation into permission for another synthesis/playback attempt.
    """
    from api.biggy_realtime import OWNER,Refused
    rid=body.get('request_id');notice=row.get('rea_completion') or {}
    with OWNER.lock:
        lease=OWNER._validate(session,body)
        from api.realtime_read_authority import result_authority
        result_authority(session,body,lease,owner=OWNER)
    wid=website_request_id(session.session_id,rid)
    source=existing_http(handler,session,'status',{'session_id':session.session_id,'request_id':wid})
    data=source.get('data') or {}
    if (source.get('status')!=200 or data.get('session_id')!=session.session_id or data.get('request_id')!=wid
            or data.get('status') not in TERMINAL or data.get('status')!=notice.get('terminal_state')
            or notice.get('session_id')!=session.session_id or notice.get('request_id')!=rid
            or notice.get('job_request_id')!=wid
            or row.get('spoken_text')!=completion_text(data['status'],notice.get('report_verified') is True)
            or notice.get('report_verified') is not (verified_report(session,rid) is not None)):
        raise Refused('REA completion source/owner binding is unconfirmed; no speech was requested.')
    with OWNER.lock:
        lease=OWNER._validate(session,body)
        if lease.get('handoff')!=rid:raise Refused('REA completion ownership changed.')
        path=_delivery_path(session.session_id,rid);path.parent.mkdir(parents=True,exist_ok=True,mode=0o700)
        value={'session_id':session.session_id,'request_id':rid,'job_request_id':wid,
            'state':'attempted_unknown','evidence':'no_playback_receipt','terminal_state':data['status'],
            'notice_sha256':hashlib.sha256(row['spoken_text'].encode()).hexdigest(),'attempted_at':time.time()}
        try:fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        except FileExistsError:raise Refused('REA completion delivery was already attempted; it was not replayed.') from None
        with os.fdopen(fd,'w') as stream:
            json.dump(value,stream);stream.flush();os.fsync(stream.fileno())
        OWNER.result_attempts.add((session.session_id,rid))


def finish_completion(session,body,row,state):
    """Store only the client's playback disposition, never physical audibility."""
    from api.biggy_realtime import Refused,OWNER
    from api.biggy_rea_web import _save
    rid=body['request_id'];notice=row['rea_completion'];prior=_read_delivery(session.session_id,rid)
    if prior and prior.get('notice_sha256')!=hashlib.sha256(row['spoken_text'].encode()).hexdigest():
        raise Refused('Completion receipt does not match the reserved notice.')
    if state=='completed' and prior is None:
        raise Refused('Completion playback cannot be confirmed without its reserved attempt.',400)
    if prior and prior.get('state') in {'completed','interrupted','muted','unknown'}:
        if prior['state']!=state:raise Refused('Completion delivery already has a different terminal receipt.')
        return
    value=prior or {'session_id':session.session_id,'request_id':rid,'job_request_id':notice['job_request_id'],
        'notice_sha256':hashlib.sha256(row['spoken_text'].encode()).hexdigest()}
    physical=(OWNER.handoff_origins.get((session.session_id,body['request_id'])) or {}).get('transport')=='physical_pedal'
    value.update(state=state,evidence=('physical_playback_process_completed_only' if physical else 'browser_audio_ended_only') if state=='completed' else
        'delivery_not_requested' if state=='muted' else ('physical_playback_interrupted' if physical else 'browser_playback_interrupted') if state=='interrupted' else 'no_playback_receipt',
        reported_at=time.time())
    _save(_delivery_path(session.session_id,rid),value)
