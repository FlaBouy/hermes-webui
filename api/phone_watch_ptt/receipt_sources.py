"""Concrete existing scoped sources, invoked only after approved host activation.
No runtime imports or actual journal/credential reads occur at module import.
All current tests use synthetic inputs/task-local source stores only.
"""
import fcntl,hashlib,json,re,sqlite3
from .ptt_contract.admission import Rejected
from .ptt_contract.backend import Binding,cancellation_plan,cancellation_ack


def project_run_reply(events,*,request,session,stream,input_hash):
    if not isinstance(events,list) or len(events)>10000:return None
    pieces=[];sequence=0;terminal=None;done=False;size=0
    for e in events:
        if (not isinstance(e,dict) or e.get('session_id')!=session or e.get('run_id')!=stream
                or type(e.get('seq')) is not int or e['seq']<=sequence):return None
        sequence=e['seq']
        if e.get('terminal') is True:terminal=e.get('terminal_state')
        if e.get('event')=='token':
            payload=e.get('payload');text=payload.get('text') if isinstance(payload,dict) else None
            if not isinstance(text,str):return None
            pieces.append(text);size+=len(text.encode())
            if size>10000:return None
        if e.get('event')=='done':done=True
    text=''.join(pieces)
    if not done or terminal!='completed' or not text.strip():return None
    # Only current-run token events, never done.payload.session.messages/history.
    return {'request_id':request,'session_id':session,'stream_id':stream,'input_hash':input_hash,
            'final_answer_recorded':True,'text':text}


class ExistingReceiptSources:
    def _session(self,handler,target):
        from api import routes
        session=routes.get_session(target.conversation,metadata_only=True)
        if session.profile!=target.profile or not routes._session_visible_to_active_profile(session.profile,handler):
            raise Rejected('profile_visibility')
        return session
    def _runtime(self,session):
        if getattr(session,'agent_runtime','hermes')=='opencode':return 'opencode'
        from api.biggy_gpt import enabled
        if enabled():return 'native'
        raise Rejected('actual_runtime_not_supported')
    def _native_store(self,request_id=None):
        from api.biggy_gpt import _state_dir_path
        root=_state_dir_path(None)
        # Existing lock only, shared/nonblocking; no mkdir/create/write/recovery.
        with (root/'conversation.lock').open('rb') as lock:
            fcntl.flock(lock,fcntl.LOCK_SH|fcntl.LOCK_NB)
            try:
                from api.native_journal_store import snapshot_unlocked
                store=snapshot_unlocked(root/'conversation.json',request_ids=[request_id] if request_id is not None else None,max_bytes=128*1024**2)
                if not isinstance(store.get('requests'),dict) or not isinstance(store.get('admissions'),dict):raise Rejected('native_source_schema')
                return store
            finally:fcntl.flock(lock,fcntl.LOCK_UN)
    def _opencode_row(self,target,rid):
        from api.profiles import _resolve_profile_home_for_name
        path=_resolve_profile_home_for_name(target.profile)/'webui'/'opencode-start-fence'/'admission.sqlite3'
        if path.is_symlink() or not path.is_file():raise Rejected('existing_reservation_store_unavailable')
        # Reuse existing store read-only. Do not call store()/StartFence constructor,
        # whose initialization can create directories/schema or change modes.
        with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True,timeout=1) as db:
            db.execute('PRAGMA query_only=ON');db.row_factory=sqlite3.Row
            row=db.execute('SELECT * FROM reservations WHERE profile=? AND request_id=?',(target.profile,rid)).fetchone()
        result=dict(row) if row else None
        if result and result.get('session_id')!=target.conversation:raise Rejected('reservation_conversation')
        return result
    def request_unused(self,handler,target,rid):
        uuid_ok=re.fullmatch(r'[0-9a-f-]{36}',rid)
        if not uuid_ok:return False
        runtime=self._runtime(self._session(handler,target))
        if runtime=='opencode':return self._opencode_row(target,rid) is None
        return rid not in self._native_store(rid)['requests']
    def observe(self,handler,target,rid,chat_digest):
        runtime=self._runtime(self._session(handler,target))
        if runtime=='native':
            store=self._native_store(rid);row=store['requests'].get(rid)
            scope=hashlib.sha256((target.profile+':'+target.conversation).encode()).hexdigest()
            if not isinstance(row,dict) or row.get('scope_hash')!=scope or row.get('request_id')!=rid:raise Rejected('native_scope')
            if isinstance(row,dict)and row.get('conversation_direct')is True:
                from api import routes
                from api.biggy_gpt_native_plan import final_requires_governed_plan
                from .direct_conversation_receipt import qualify_direct_receipt
                original=routes.get_session(target.conversation,metadata_only=False)
                with routes.LOCK:messages=list(getattr(original,'messages',[]))
                if len(messages)>10000:raise Rejected('bounded_direct_history')
                matches=[i for i,item in enumerate(messages)if isinstance(item,dict)and isinstance(item.get('voice_timing'),dict)and item['voice_timing'].get('request_id')==rid]
                if len(matches)!=1 or matches[0]==0:raise Rejected('direct_history_identity_missing')
                i=matches[0]
                proof=qualify_direct_receipt(target,rid,chat_digest,row,messages[i-1],messages[i],requires_plan=final_requires_governed_plan)
                return {'runtime':'native_direct','input_hash':row.get('input_hash'),'row':row,'direct_receipt':proof}
            from api.biggy_gpt import workspace_discussion_receipt
            disposition=workspace_discussion_receipt(rid,target.profile+':'+target.conversation)
            result={'runtime':runtime,'input_hash':row.get('input_hash'),'row':row,
                    'admission':store['admissions'].get(rid),'disposition':disposition}
            if ((row.get('core_disposition') or {}).get('receipt') or {}).get('clock_evidence') is not None:
                from api import routes
                from .clock_reply import saved_clock_reply
                original=routes.get_session(target.conversation,metadata_only=False)
                if original.profile!=target.profile:raise Rejected('clock_reply_profile')
                with routes.LOCK:messages=list(getattr(original,'messages',[]))
                reply=saved_clock_reply(target,rid,result,messages)
                if reply is not None:
                    result['reply']=reply
                    result['disposition']={'request_id':rid,'status':'discussion_completed',
                                           'submission_accepted':True,'final_answer_recorded':True}
            phase=row.get('core_disposition')
            if isinstance(phase,dict) and (phase.get('receipt') or {}).get('status') in {'NO_VERIFIED_EVIDENCE','UNSUPPORTED_SOURCE'}:
                from api import routes
                original=routes.get_session(target.conversation,metadata_only=False)
                if original.profile!=target.profile:raise Rejected('negative_read_profile')
                with routes.LOCK:messages=list(getattr(original,'messages',[]))
                if len(messages)>10000:raise Rejected('bounded_negative_history')
                notices=[item for item in messages if isinstance(item,dict) and item.get('request_id')==rid
                         and item.get('role')=='assistant' and item.get('_governed_read_notice') is True]
                if len(notices)==1:
                    result['negative_read_notice']={key:notices[0].get(key) for key in
                        ('request_id','role','_governed_read_notice','final_answer')}
                result['has_final_reply']=any(isinstance(item,dict) and item.get('role')=='assistant'
                    and (item.get('request_id')==rid or (isinstance(item.get('voice_timing'),dict)
                         and item['voice_timing'].get('request_id')==rid))
                    and (item.get('final_answer') is True or (item.get('_governed_read_notice') is not True
                         and bool(item.get('content')))) for item in messages)
            if disposition.get('final_answer_recorded') is True and isinstance(disposition.get('reply'),str):
                result['reply']={'request_id':rid,'session_id':target.conversation,'input_hash':row.get('input_hash'),
                                 'final_answer_recorded':True,'text':disposition['reply']}
            return result
        row=self._opencode_row(target,rid)
        if row is None:return {'runtime':'opencode','row':None,'input_hash':chat_digest}
        if row.get('payload_digest')!=chat_digest:raise Rejected('immutable_chat_digest_conflict')
        stream=row.get('stream_id');result={'runtime':runtime,'row':row,'input_hash':chat_digest}
        if stream=='argus-location-'+rid:
            from api import routes
            from .document_location_receipt import qualify
            original=routes.get_session(target.conversation,metadata_only=False)
            if original.profile!=target.profile:raise Rejected('document_location_profile')
            with routes.LOCK:messages=list(getattr(original,'messages',[]))
            if len(messages)>10000:raise Rejected('bounded_document_history')
            proof=qualify(target,rid,chat_digest,row,messages)
            return {**result,'runtime':'document_location','document_location_receipt':proof}

        if not stream:return result
        from api.run_journal import latest_run_summary,read_run_events
        summary=latest_run_summary(target.conversation,stream);result['journal']=summary
        if summary.get('terminal') is True and summary.get('terminal_state')=='completed':
            packet=read_run_events(target.conversation,stream)
            if packet.get('malformed'):raise Rejected('malformed_run_journal')
            result['reply']=project_run_reply(packet.get('events'),request=rid,session=target.conversation,stream=stream,input_hash=chat_digest)
        return result
    def cancel(self,handler,target,rid,chat_digest):
        if self._runtime(self._session(handler,target))!='opencode':
            return {'state':'uncertain','reason':'native_uuid_cancellation_not_qualified','undo_claimed':False}
        row=self._opencode_row(target,rid);binding=Binding(target.owner,target.profile,target.conversation,rid,chat_digest)
        plan=cancellation_plan(binding,target.owner,'opencode',row)
        if row is None:
            # Exact owner/profile/request is already authenticated by the PTT adapter.
            # Existing cancel endpoint tombstones before any delayed prepare can arrive.
            plan={'action':'review_prestart_cancel','route':'/api/opencode/start-cancel',
                  'body':{'session_id':target.conversation,'request_id':rid}}
        if plan['action']=='already_cancelled':return {'state':'cancelled','undo_claimed':False}
        # Source wiring reuses the exact existing guarded HTTP handlers in process;
        # this is not a new HTTP request, route, credential, or server listener.
        from api import routes
        from .existing_webui import CaptureHandler
        from urllib.parse import urlparse,urlencode
        if plan['action']=='review_prestart_cancel':
            body=json.dumps(plan['body']).encode();capture=CaptureHandler(handler,body=body,content_type='application/json')
            capture.path=plan['route'];capture.command='POST';routes.handle_post(capture,urlparse(capture.path))
        elif plan['action']=='review_stream_cancel':
            capture=CaptureHandler(handler);capture.path=plan['route']+'?'+urlencode(plan['query']);capture.command='GET'
            routes.handle_get(capture,urlparse(capture.path))
        else:return {'state':'uncertain','reason':'exact_cancel_unavailable','undo_claimed':False}
        code,packet=capture.json()
        if code!=200:return {'state':'uncertain','reason':'existing_cancel_refused','undo_claimed':False}
        if row is None:
            tombstone=self._opencode_row(target,rid)
            if (not isinstance(tombstone,dict) or any(tombstone.get(k)!=v for k,v in
                    {'profile':target.profile,'session_id':target.conversation,'request_id':rid,
                     'payload_digest':'0'*64,'state':'cancelled','stream_id':None}.items())
                    or packet.get('session_id')!=target.conversation or packet.get('request_id')!=rid
                    or packet.get('state')!='cancelled'):
                return {'state':'uncertain','reason':'prestart_tombstone_not_verified','undo_claimed':False}
            return {'state':'cancelled','scope':'prestart_only','undo_claimed':False}
        return cancellation_ack(binding,target.owner,row,packet)
