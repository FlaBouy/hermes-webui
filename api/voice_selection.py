"""Durable explicit routing selection, separate from transient audio ownership.

Only the authenticated Biggy HTTP boundary writes this receipt. It contains no
credentials, audio, provider token or lease. Selection never admits audio/work.
"""
from __future__ import annotations
import json,os,re,stat,threading,time,uuid,fcntl
from contextlib import contextmanager
from pathlib import Path

MAX_SELECTION_AGE_S=12*60*60
_ID=re.compile(r'[A-Za-z0-9][A-Za-z0-9._-]{0,127}\Z')
_EPOCH=re.compile(r'[a-f0-9]{32}\Z')
class SelectionRefused(ValueError):pass
class SelectionStore:
    def __init__(self,path,*,clock=time.time,validate=lambda sid:False,prepare=lambda sid:None):
        self.path=Path(path);self.clock=clock;self.validate=validate;self.prepare=prepare;self.lock=threading.RLock()
    def _load(self):
        try:
            fd=os.open(self.path,os.O_RDONLY|os.O_NOFOLLOW)
        except FileNotFoundError:return None
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_size>2048 or st.st_uid!=os.getuid() or st.st_mode&0o077:raise SelectionRefused('Selection receipt custody is unavailable.')
            with os.fdopen(fd) as f:fd=None;value=json.load(f)
        finally:
            if fd is not None:os.close(fd)
        required={'version','epoch','state','session_id','client_id','selected_at','expires_at','last_seen_at'}
        if (not isinstance(value,dict) or set(value)!=required or value['version']!=1
                or not _EPOCH.fullmatch(str(value['epoch'])) or value['state'] not in {'selected','revoked'}
                or any(not isinstance(value[k],str) or not _ID.fullmatch(value[k]) for k in ('session_id','client_id'))
                or any(type(value[k]) not in (int,float) for k in ('selected_at','expires_at','last_seen_at'))
                or value['expires_at']!=value['selected_at']+MAX_SELECTION_AGE_S):
            raise SelectionRefused('Selection receipt is invalid; explicitly select again after repair.')
        return value
    @contextmanager
    def _writer(self):
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        fd=os.open(str(self.path)+'.lock',os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077:raise SelectionRefused('Selection writer custody is unavailable.')
            deadline=time.monotonic()+.5
            while True:
                try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
                except BlockingIOError:
                    if time.monotonic()>=deadline:raise SelectionRefused('Selection writer is busy. Select explicitly again.')
                    time.sleep(.01)
            yield
        finally:
            fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)
    def _save(self,value):
        self.path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        tmp=self.path.with_name(self.path.name+'.'+uuid.uuid4().hex+'.tmp')
        fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,'w') as f:
                json.dump(value,f,sort_keys=True);f.flush();os.fsync(f.fileno())
            os.replace(tmp,self.path)
            directory=os.open(self.path.parent,os.O_RDONLY)
            try:os.fsync(directory)
            finally:os.close(directory)
        finally:
            try:tmp.unlink()
            except FileNotFoundError:pass
    def read(self):
        with self.lock:
            r=self._load()
            if r is None:return {'selected':False,'epoch':None,'reason':'no_explicit_selection'}
            reason='selected'
            if r['state']!='selected':reason='explicitly_disconnected'
            elif self.clock()<r['selected_at'] or self.clock()>=r['expires_at']:reason='selection_expired'
            elif not self.validate(r['session_id']):reason='selected_conversation_unavailable'
            return {'selected':reason=='selected','epoch':r['epoch'],'session_id':r['session_id'],
                    'client_id':r['client_id'],'expires_at':r['expires_at'],'reason':reason}
    def mutate(self,operation,body):
        allowed={'session_id','client_id','expected_epoch'}
        if not isinstance(body,dict) or set(body)!=allowed or operation not in {'select','renew','disconnect'}:raise SelectionRefused('Exact selection operation required.')
        sid,client,epoch=(body[k] for k in ('session_id','client_id','expected_epoch'))
        if any(not isinstance(v,str) or not _ID.fullmatch(v) for v in (sid,client)):raise SelectionRefused('Invalid selection identity.')
        if epoch is not None and (not isinstance(epoch,str) or not _EPOCH.fullmatch(epoch)):raise SelectionRefused('Invalid selection epoch.')
        with self.lock,self._writer():
            old=self._load()
            if epoch!=(old['epoch'] if old else None):raise SelectionRefused('Selection changed. No automatic reclaim is permitted.')
            if operation!='disconnect' and not self.validate(sid):raise SelectionRefused('Selected writable Biggy conversation is unavailable.')
            now=self.clock()
            if operation=='select':
                # An explicitly linked, otherwise-empty session must survive a
                # server restart before its durable selection can be useful.
                # Prepare before publishing the receipt; no audio is admitted.
                try:self.prepare(sid)
                except Exception:raise SelectionRefused('Selected conversation could not be secured.') from None
                r={'version':1,'epoch':uuid.uuid4().hex,'state':'selected','session_id':sid,'client_id':client,'selected_at':now,'expires_at':now+MAX_SELECTION_AGE_S,'last_seen_at':now}
            else:
                if not old or old['state']!='selected' or old['session_id']!=sid or old['client_id']!=client or (operation!='disconnect' and not old['selected_at']<=now<old['expires_at']):raise SelectionRefused('Selection identity expired or changed. Explicit selection required.')
                r=dict(old);r['last_seen_at']=now
                if operation=='disconnect':r.update(state='revoked',epoch=uuid.uuid4().hex)
            self._save(r)
            return {**self.read(),'accepted':True}
    def require(self,sid,epoch):
        value=self.read()
        if value.get('selected') is not True or value.get('session_id')!=sid or value.get('epoch')!=epoch:raise SelectionRefused('Explicit Biggy selection changed or expired. Audio/work was not admitted.')
        return value

_STORE=None
def store():
    global _STORE
    if _STORE is None:
        from api.config import STATE_DIR
        from api.routes import get_session,_session_is_subagent_view_only,_get_session_agent_lock
        def validate(sid):
            try:
                s=get_session(sid)
                return s.profile=='biggy' and not getattr(s,'read_only',False) and not _session_is_subagent_view_only(sid)
            except (KeyError,ValueError,TypeError):return False
        def prepare(sid):
            session=get_session(sid)
            if session.path.exists():return
            lock=_get_session_agent_lock(sid)
            if not lock.acquire(blocking=False):raise SelectionRefused('Conversation writer is busy.')
            try:
                current=get_session(sid)
                if current is not session or not validate(sid):raise SelectionRefused('Selected conversation changed.')
                if current.path.exists():return
                if (current.messages or getattr(current,'active_stream_id',None)
                        or getattr(current,'pending_user_message',None) or getattr(current,'is_streaming',False)):
                    raise SelectionRefused('Unsaved conversation is not empty.')
                current.save(touch_updated_at=False)
                if not current.path.is_file():raise SelectionRefused('Conversation persistence is unconfirmed.')
            finally:lock.release()
        _STORE=SelectionStore(Path(STATE_DIR)/'biggy-voice-selection.json',validate=validate,prepare=prepare)
    return _STORE

# One current authenticated controller stream. A GET subscribes to metadata only;
# it never selects a target, acknowledges a press, or admits audio/provider work.
import queue,secrets
class ControllerHub:
    def __init__(self):self.lock=threading.Lock();self.current=None
    def subscribe(self,selection,*,authorized=lambda:False):
        if not authorized():raise SelectionRefused('Authenticated selecting controller unavailable.')
        with self.lock:
            if self.current:
                try:self.current['queue'].put_nowait(None)
                except queue.Full:pass
            record={k:selection[k] for k in ('session_id','client_id','epoch')}
            record.update(authorized=authorized,controller_id=secrets.token_urlsafe(24),queue=queue.Queue(maxsize=1),press_nonce=None,deadline=time.monotonic()+max(0,selection['expires_at']-time.time()))
            self.current=record;return record
    def unsubscribe(self,record):
        with self.lock:
            if self.current is record:self.current=None
    def publish(self,selection,event):
        with self.lock:
            record=self.current
            if not record or time.monotonic()>=record['deadline'] or not record['authorized']() or any(record.get(k)!=selection.get(k) for k in ('session_id','client_id','epoch')):raise SelectionRefused('Selecting Biggy browser controller is unavailable. Open it and explicitly link this conversation.')
            record['press_nonce']=event['press_nonce']
            payload={**event,'controller_id':record['controller_id']}
            try:record['queue'].put_nowait(payload)
            except queue.Full:raise SelectionRefused('Selecting browser has not received the prior press. Nothing was uploaded.') from None
            return record['controller_id']
    def require_ack(self,selection,body):
        with self.lock:
            record=self.current
            if (not record or time.monotonic()>=record['deadline'] or not record['authorized']() or any(record.get(k)!=selection.get(k) for k in ('session_id','client_id','epoch'))
                    or not isinstance(body.get('controller_id'),str) or not isinstance(body.get('press_nonce'),str) or not body['press_nonce']
                    or body['controller_id']!=record['controller_id'] or body['press_nonce']!=record['press_nonce']):raise SelectionRefused('Physical acknowledgment belongs to a stale or absent browser controller.')
            return True
    def snapshot(self,selection):
        with self.lock:
            r=self.current
            valid=bool(r and time.monotonic()<r['deadline'] and r['authorized']() and all(r.get(k)==selection.get(k) for k in ('session_id','client_id','epoch')))
            return {'controller_connected':valid,'controller_id':r['controller_id'] if valid else None}
CONTROLLERS=ControllerHub()

def stream(handler,parsed,*,respond):
    """Reuse authenticated WebUI SSE infrastructure; no session polling/rebind."""
    from urllib.parse import parse_qs
    from api.routes import end_sse_headers,_sse,_sse_set_write_deadline,_CLIENT_DISCONNECT_ERRORS
    from api.fleet_nats.http import auth_context
    from api.routes import _check_same_origin_browser_request,_session_visible_to_active_profile
    principal,profile,_=auth_context(handler)
    def authorized():
        current,current_profile,_=auth_context(handler)
        return bool(principal and current==principal and current_profile=='biggy' and _check_same_origin_browser_request(handler,require_provenance=True) and _session_visible_to_active_profile('biggy',handler))
    if not authorized():return respond(handler,{'error':'Existing authenticated Biggy controller scope required.'},status=403)
    params=parse_qs(parsed.query,keep_blank_values=True)
    if set(params)!={'client_id','epoch'} or any(len(v)!=1 for v in params.values()):return respond(handler,{'error':'Exact selected controller identity required.'},status=400)
    try:
        selection=store().read()
        if (selection.get('selected') is not True or selection.get('client_id')!=params['client_id'][0]
                or selection.get('epoch')!=params['epoch'][0]):raise SelectionRefused('Explicit selected controller identity changed.')
        record=CONTROLLERS.subscribe(selection,authorized=authorized)
    except (SelectionRefused,OSError,ValueError):return respond(handler,{'error':'Explicit selection is unavailable; stream did not select a target.'},status=409)
    try:
        handler.send_response(200);handler.send_header('Content-Type','text/event-stream; charset=utf-8');handler.send_header('Cache-Control','no-cache');handler.send_header('X-Accel-Buffering','no')
        end_sse_headers(handler);_sse_set_write_deadline(handler)
        _sse(handler,'controller_ready',{'session_id':selection['session_id'],'selection_epoch':selection['epoch'],'client_id':selection['client_id'],'controller_id':record['controller_id']})
        while time.monotonic()<record['deadline']:
            if not authorized():break
            try:event=record['queue'].get(timeout=min(15,max(.01,record['deadline']-time.monotonic())))
            except queue.Empty:event={}
            if event is None:break
            current=store().require(selection['session_id'],selection['epoch'])
            if current.get('client_id')!=selection['client_id']:break
            with CONTROLLERS.lock:
                if CONTROLLERS.current is not record:break
            if not authorized():break
            if event:_sse(handler,event.get('event','biggy_physical_intent'),event)
            else:handler.wfile.write(b': keepalive\n\n');handler.wfile.flush()
    except (*_CLIENT_DISCONNECT_ERRORS,SelectionRefused,OSError,ValueError):pass
    finally:
        CONTROLLERS.unsubscribe(record)
        handler.close_connection=True
    return True
