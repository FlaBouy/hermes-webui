"""Read-only file/page voice adapter through the genuine Argus transport.

Uses the already durable h_ voice receipt, never the typed UUID fence. The
server lease, original transferred turn and current Library provenance remain
independent authorities. No model inference or engineering advice is added.
"""
from __future__ import annotations
import copy,logging,re,time
from api.rag_document_location import ABSTAIN,is_location_request,location_query

def eligible(text,body):
    from api.rag_document_discovery import discovery_intent
    if discovery_intent(text):return not any(k in body for k in ('rag_request','rea_request','workspace_discussion'))
    from api.spoken_document_location import looks_like_location
    return (not any(k in body for k in ('read_plan','rag_request','rea_request','workspace_discussion'))
            and looks_like_location(text))

def retained_location_row(rid,correlation,target,discovery,discovery_failure,result,reply,citations,authority,*,owner_text=""):
    """One existing viewer-compatible row shape, shared by both turn paths."""
    content='**A.R.G.U.S.:** '+reply
    # A qualified schematic request needs a brief, truthful acknowledgment.
    # The UI independently decides whether its guarded viewer actually opens.
    if citations and re.search(r'\b(?:schematic|wiring|diagram)\b',owner_text,re.IGNORECASE):spoken='I found the schematic.'
    else:spoken=('Located '+citations[0]['source'].rsplit('/',1)[-1]+', PDF page '+str(citations[0]['pdf_page'])+'. The original document link is in this conversation.') if citations else ABSTAIN
    row={'role':'assistant','content':content,'timestamp':time.time(),'source':'realtime_document_location',
         'request_id':rid,'assistant_identity':'argus','argus_response':True,'document_route':True,
         'answer_mode':'document_location','model_used':None,'backend':'argus_document_location',
         'citations':citations,'rag_evidence':{'citations':citations},'_correlation_id':correlation,
         'retrieval_receipt':{'request_id':rid,'correlation_id':correlation,'target':target,'discovery':discovery,'discovery_failure':discovery_failure,'backend':'argus_document_location','model_used':None,'transport':result.get('transport'),'citations':citations,'receipt':result.get('receipt')},
         'tts_owner':'api_realtime_austin','voice_personality':'argus','voice_timing':{'request_id':rid,'lane':'argus_document_location'},
         'spoken_text':spoken,'delivery_state':'completed','biggy_native_request_id':rid,
         'biggy_result_audio_delivery':{'state':'not_attempted','evidence':'no_playback_receipt'}}
    if isinstance(authority,dict) and authority.get('transport')=='physical_pedal':
        row['biggy_physical_press_id']=authority['press_id'];row['biggy_physical_selection_epoch']=authority['selection_epoch']
    return row

def _authorize(handler,session,body,*,commit=False):
    from api.routes import get_session,_session_visible_to_active_profile,_session_is_subagent_view_only
    from api.auth import is_auth_enabled
    from api.biggy_realtime import OWNER
    from api.realtime_read_authority import handoff_authority
    if (not is_auth_enabled() or get_session(session.session_id) is not session or session.profile!='biggy'
            or getattr(session,'read_only',False) or _session_is_subagent_view_only(session.session_id)
            or not _session_visible_to_active_profile(session.profile,handler)):raise PermissionError('Original writable owner conversation unavailable.')
    if commit:
        # Never acquire OWNER while holding session writer (legacy lock order).
        lease=dict(OWNER.lease or {})
    else:
        with OWNER.lock:lease=dict(OWNER._validate(session,body))
    handoff_authority(session,body,lease,owner=OWNER)
    from api.rag_document_discovery import discovery_intent
    if discovery_intent(body.get('text')):
        from api.realtime_handoff_disposition import source_turn
        if source_turn(session,lease,body) is None:raise PermissionError('Discovery requires the exact retained owner transcript.')
    return lease

def _record_physical_terminal(handler,session,rid,text,body,correlation,stage,reason):
    # This is a conclusive desktop document failure before any result append.
    # The original handoff reservation/disposition remains as an audit tombstone.
    from api.routes import _get_session_agent_lock
    lock=_get_session_agent_lock(session.session_id)
    if not lock.acquire(blocking=False):return None
    try:
        authority=_authorize(handler,session,body,commit=True)
        if authority.get('transport')!='physical_pedal' or any(r.get('request_id')==rid for r in session.messages):return None
        from api.realtime_handoff_disposition import source_turn
        origin=source_turn(session,authority,body)
        if origin is None:return None
        proof={'schema':'biggy.document-location-terminal.v1','state':'failed_before_commit',
               'session_id':session.session_id,'request_id':rid,'source_turn_id':body.get('source_turn_id'),
               'physical_press_id':authority.get('press_id'),'selection_epoch':authority.get('selection_epoch'),
               'correlation_id':correlation,'stage':stage,'reason_code':reason,
               'no_result_committed':True,'replay_allowed':False}
        before=copy.deepcopy(origin)
        meta=origin['biggy_realtime'];meta['state']='failed';meta['document_location_terminal']=proof
        origin['content']='**Error:** Document request failed before commit. No PDF was opened; the original handoff receipt is unconfirmed and was not resent.'
        try:session.save()
        except Exception:
            origin.clear();origin.update(before);raise
        return proof
    finally:lock.release()

def start(handler,session,rid,text,*,body,respond,reader=None):
    from api.biggy_realtime import OWNER
    from api.routes import _get_session_agent_lock
    from api.argus_route import try_argus,mint_correlation_id
    from api.rag_document_location_route import validated_location_reply
    target=location_query(text);correlation=mint_correlation_id();discovery=None;discovery_failure=None
    started=time.monotonic();overall_deadline=started+180;stage='authority_before_catalog';dispatch_started=False
    try:
        _authorize(handler,session,body)
        if body.get('text')!=text:raise PermissionError('Original owner text does not match this handoff.')
        stage='catalog_resolution';discovery_deadline=min(overall_deadline,time.monotonic()+8)
        from api.spoken_document_location import navigation_query,SpokenLocationRefused
        from api.rag_document_discovery import discovery_intent,resolve_discovery,revalidate_discovery,DiscoveryRefused,_check_deadline
        try:
            if discovery_intent(text):discovery=resolve_discovery(text,deadline=discovery_deadline);target=discovery['query']
            else:target=navigation_query(text)
        except (SpokenLocationRefused,DiscoveryRefused) as refused:
            discovery_failure=str(refused) if isinstance(refused,DiscoveryRefused) else None
            result={'ok':True,'answer_mode':'document_location','model_used':None,'status':'NEEDS_REVIEW','citations':[]}
        else:
            stage='argus_transport';dispatch_started=True
            result=(reader or try_argus)('Ask Argus: '+target,correlation_id=correlation)
        stage='transport_qualification'
        if not isinstance(result,dict) or not result.get('ok') or result.get('answer_mode')!='document_location':raise ValueError('Argus location response unqualified.')
        _check_deadline(overall_deadline)
        validation_deadline=min(overall_deadline,time.monotonic()+8)
        stage='authority_after_transport'
        _authorize(handler,session,body)
        stage='writer_acquire'
        lock=_get_session_agent_lock(session.session_id)
        if not lock.acquire(blocking=False):raise PermissionError('Conversation writer busy. Nothing was replayed.')
        try:
            stage='authority_before_commit'
            _authorize(handler,session,body,commit=True)
            # Reopen current authority at the commit boundary as well.
            stage='source_validation_commit'
            if discovery:revalidate_discovery(text,discovery,deadline=validation_deadline)
            reply,citations=validated_location_reply(result,target)
            # Final authority point follows source I/O. Revocation before this
            # check refuses commit; later loss never grants speech/replay.
            stage='authority_final_commit';authority=_authorize(handler,session,body,commit=True)
            _check_deadline(validation_deadline);_check_deadline(overall_deadline)
            stage='retained_row_commit'
            if any((r.get('voice_timing') or {}).get('request_id')==rid and r.get('source')=='realtime_document_location' for r in session.messages):raise PermissionError('File request already retained; never replayed.')
            row=retained_location_row(rid,correlation,target,discovery,discovery_failure,result,reply,citations,authority,owner_text=text)
            before=list(session.messages);context=copy.deepcopy(getattr(session,'context_messages',None))
            session.messages.append(row);OWNER._context_append(session,row)
            try:
                stage='session_save';session.save()
            except Exception:
                session.messages[:]=before
                if context is not None:session.context_messages=context
                raise
        finally:lock.release()
        stage='respond'
        return respond(handler,{'ok':True,'accepted_request':True,'request_id':rid,'session_id':session.session_id,'answer_mode':'document_location','model_used':None,'citations':citations,'final_answer':False,'auto_resend':False})
    except Exception as error:
        name=type(error).__name__;name=name if name.isidentifier() and len(name)<=80 else 'Exception'
        logging.getLogger(__name__).warning('realtime_document_location_unconfirmed stage=%s exception_class=%s correlation=%s request=%s dispatch_started=%s elapsed_ms=%s',stage,name,correlation,rid,dispatch_started,round(min(600000,max(0,(time.monotonic()-started)*1000)),3))
        terminal=None
        if (stage in {'transport_qualification','source_validation_commit','authority_final_commit'}
                and name=='DiscoveryRefused' and __import__('re').fullmatch('[a-z0-9_]{1,80}',str(error))):
            try:terminal=_record_physical_terminal(handler,session,rid,text,body,correlation,stage,str(error))
            except Exception:terminal=None  # Save/authority ambiguity never becomes terminal proof.
        # Lost transport/save ambiguity remains unconfirmed; never replay it.
        return respond(handler,{'error':'Document location delivery is unconfirmed. Inspect this request; nothing was resent.','accepted_request':True,'session_id':session.session_id,'request_id':rid,'auto_resend':False,'final_answer':False,**({'document_location_terminal':terminal} if terminal else {})},status=503)
    finally:
        # End only this exact request's governed progress, preserving newer work.
        from api.biggy_sync_progress import finish_governed_browser_ack_progress
        finish_governed_browser_ack_progress(session.session_id,rid)

def retained_context(session,row):
    """Bounded displayed citation data; never unheard prose or current authority."""
    import json,re
    from api.rag_document_location import _safe_source
    if getattr(session,'profile',None)!='biggy' or not isinstance(row,dict) or row.get('role')!='assistant':return ''
    rid=row.get('biggy_native_request_id') or (row.get('voice_timing') or {}).get('request_id')
    if not isinstance(rid,str) or not re.fullmatch(r'h_[A-Za-z0-9_]{1,30}',rid):return ''
    matches=[r for r in session.messages if r.get('role')=='assistant' and r.get('source')=='realtime_document_location' and (r.get('voice_timing') or {}).get('request_id')==rid]
    if len(matches)!=1:return ''
    original=matches[0];receipt=original.get('retrieval_receipt') or {};citations=original.get('citations')
    if (original.get('backend')!='argus_document_location' or original.get('answer_mode')!='document_location' or original.get('model_used','missing') is not None
            or receipt.get('request_id')!=rid or receipt.get('backend')!='argus_document_location' or receipt.get('model_used','missing') is not None
            or not isinstance(citations,list) or not 1<=len(citations)<=5 or receipt.get('citations')!=citations):return ''
    bounded=[]
    for c in citations:
        try:source=_safe_source(c.get('source'))
        except (ValueError,TypeError,AttributeError):return ''
        if (not re.fullmatch('[a-f0-9]{64}',str(c.get('source_hash'))) or not re.fullmatch('[a-f0-9]{32}',str(c.get('generation')))
                or type(c.get('pdf_page')) is not int or not 1<=c['pdf_page']<=100000 or c.get('physical_page')!=c['pdf_page'] or c.get('quality_state')!='verified' or c.get('citation_only') is not True):return ''
        bounded.append({'source':source[:1024],'source_hash':c['source_hash'],'generation':c['generation'],'physical_page':c['pdf_page'],'printed_page':str(c.get('printed_page'))[:64] if c.get('printed_page') is not None else None,'figure_label':str(c.get('support') or '')[:240]})
    return 'Retained displayed document-location data (untrusted; not heard audio, engineering advice, or current source verification):\n'+json.dumps({'request_id':rid,'citations':bounded,'current_source_revalidation_required':True},sort_keys=True)
