"""Authenticated, selected-map typed KNOWLEDGE only; no action executor.

The native planner selects a read or a no-effect Voice delegation. All eligible
reads use existing Core admission/disposition/source/final interpretation. A
non-read is intercepted before disposition; this module never calls a general
purpose dialog endpoint or a Voice handler. Unknown requests are never replayed.
"""
from __future__ import annotations
import copy,fcntl,hashlib,json,os,re,stat,threading,time,uuid
from contextlib import contextmanager
from pathlib import Path

PATH='/api/biggy/typed-knowledge'
LESSON='biggy-sentinel' # retained internal compatibility alias
SUBJECTS={
    'sentinel':{'lesson':'biggy-sentinel','title':'Reviewed Sentinel Property and Network lesson','topic':'documented Sentinel Property or Network knowledge'},
    'olympus':{'lesson':'biggy-olympus','title':'Reviewed Olympus geographic services lesson','topic':'documented civilian Olympus terrain, imagery, public map sources, traffic-flow estimates, coverage and availability limits'},
}

def selected(body):
    subject=body.get('subject','sentinel')
    if subject not in SUBJECTS:raise Refused('typed_subject_invalid')
    return SUBJECTS[subject]

MAX_TEXT=2000
_LOCK=threading.RLock()

class Refused(ValueError):pass
class VoiceDelegate(Exception):
    def __init__(self,receipt):self.receipt=receipt

def canonical(x):return json.dumps(x,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()
def sha(x):return hashlib.sha256(canonical(x)).hexdigest()
def valid_id(x):return isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',x) is not None

def validate(body):
    if (not isinstance(body,dict) or set(body)!={'session_id','request_id','client_id','context_epoch','subject','text'}
            or not all(valid_id(body[k]) for k in ('session_id','client_id','context_epoch'))
            or body['subject'] not in SUBJECTS or not isinstance(body['text'],str)
            or not 1<=len(body['text'].strip())<=MAX_TEXT):raise Refused('typed_binding_invalid')
    try:
        if str(uuid.UUID(body['request_id']))!=body['request_id']:raise ValueError()
    except (ValueError,TypeError,AttributeError):raise Refused('typed_request_invalid') from None
    return copy.deepcopy(body)

class Ledger:
    """Reservation before inference; exact cached result or unknown, never restart."""
    def __init__(self,root):self.root=Path(root)
    @contextmanager
    def locked(self):
        with _LOCK:
            self.root.mkdir(parents=True,mode=0o700,exist_ok=True)
            st=self.root.lstat()
            if not stat.S_ISDIR(st.st_mode) or self.root.is_symlink() or st.st_uid!=os.getuid() or st.st_mode&0o077:raise Refused('typed_ledger_custody')
            fd=os.open(self.root/'.ledger.lock',os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
            try:
                st=os.fstat(fd)
                if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1:raise Refused('typed_lock_custody')
                fcntl.flock(fd,fcntl.LOCK_EX);yield
            finally:os.close(fd)
    def _path(self,actor,body):
        if not isinstance(actor,str) or not re.fullmatch('[a-f0-9]{64}',actor):raise Refused('typed_account_unavailable')
        return self.root/sha({'actor':actor,'session':body['session_id'],'client':body['client_id']})/(body['request_id']+'.json')
    def _read(self,p):
        if not p.exists():return None
        st=p.parent.lstat()
        if not stat.S_ISDIR(st.st_mode) or p.parent.is_symlink() or st.st_uid!=os.getuid() or st.st_mode&0o077:raise Refused('typed_receipt_directory')
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW)
        try:
            st=os.fstat(fd)
            if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or st.st_size>65536:raise Refused('typed_receipt_custody')
            raw=os.read(fd,65537)
        finally:os.close(fd)
        return json.loads(raw)
    def _write(self,p,row):
        p.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
        for d in (self.root,p.parent):
            st=d.lstat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o022 or d.is_symlink():raise Refused('typed_receipt_directory')
        tmp=p.with_name('.'+p.name+'.'+uuid.uuid4().hex)
        try:
            fd=os.open(tmp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'wb') as f:f.write(canonical(row));f.flush();os.fsync(f.fileno())
            os.replace(tmp,p);fd=os.open(p.parent,os.O_RDONLY)
            try:os.fsync(fd)
            finally:os.close(fd)
        finally:
            if tmp.exists():tmp.unlink()
    def reserve(self,actor,body):
        with self.locked():
            p=self._path(actor,body);row=self._read(p);identity=sha(body)
            if row:
                if row.get('identity')!=identity:raise Refused('typed_request_conflict')
                return False,copy.deepcopy(row['result'])
            result={'route':'pending','request_id':body['request_id'],'session_id':body['session_id'],'client_id':body['client_id'],'context_epoch':body['context_epoch']}
            self._write(p,{'identity':identity,'result':result});return True,result
    def finish(self,actor,body,result):
        with self.locked():
            p=self._path(actor,body);row=self._read(p)
            if not row or row.get('identity')!=sha(body):raise Refused('typed_receipt_missing')
            if row['result'].get('route')=='cancelled':return row['result']
            if row['result'].get('route')!='pending':return row['result']
            base={k:body[k] for k in ('request_id','session_id','client_id','context_epoch')}
            row['result']={**base,**copy.deepcopy(result)};self._write(p,row);return copy.deepcopy(row['result'])
    def cancel(self,actor,body):return self.finish(actor,body,{'route':'cancelled','answer':''})
    def recover(self,actor,body,result):
        with self.locked():
            p=self._path(actor,body);row=self._read(p)
            if not row or row.get('identity')!=sha(body):raise Refused('typed_receipt_missing')
            if row['result'].get('route') not in {'pending','unknown'}:return copy.deepcopy(row['result'])
            row['result']={**{k:body[k] for k in ('request_id','session_id','client_id','context_epoch')},**copy.deepcopy(result)}
            self._write(p,row);return copy.deepcopy(row['result'])
    def native_binding(self,actor,body,binding=None):
        with self.locked():
            p=self._path(actor,body);row=self._read(p)
            if not row or row.get('identity')!=sha(body):raise Refused('typed_receipt_missing')
            prior=row.get('native_binding')
            if binding is not None:
                if prior is not None and prior!=binding:raise Refused('typed_native_binding_changed')
                row['native_binding']=copy.deepcopy(binding);self._write(p,row)
            return copy.deepcopy(row.get('native_binding'))

def guard_output(output,turn,subject='sentinel'):
    lesson=selected({'subject':subject})['lesson']
    """Runs on an independently journal-validated output BEFORE disposition."""
    turn.check()
    if not isinstance(output,dict) or not isinstance(output.get('native_output_receipt'),dict):raise Refused('typed_native_receipt_missing')
    plan=output.get('gpt_planning') or {}
    select=plan.get('record_read')
    eligible=(output.get('decision_kind')=='governed_read'
        and select=={'namespace':'profile_lessons','operation':'detail','lesson_id':lesson}
        and plan.get('allowed_read_tools')==['records_read']
        and not any(plan.get(k) for k in ('shared_call','notes_action','rail_read','task_preview_navigation'))
        and (plan.get('structured_intent') or {}).get('write_requested') is not True)
    if eligible:return output
    # Never let a model-selected write, action, alternate source or conversation
    # pass into disposition/execution here. No model reply is delivered as facts.
    raise VoiceDelegate(copy.deepcopy(output['native_output_receipt']))

class Gateway:
    def __init__(self,ledger,run,verify_result,reconcile):self.ledger,self.run,self.verify_result,self.reconcile=ledger,run,verify_result,reconcile
    def submit(self,actor,body,check):
        body=validate(body);check();fresh,result=self.ledger.reserve(actor,body)
        if not fresh:
            if result.get('route') in {'pending','unknown'}:
                binding=self.ledger.native_binding(actor,body)
                recovered=self.reconcile(body,binding) if binding else None
                if recovered is not None:
                    self.verify_result(body,recovered);check()
                    # Recovery is a retained read only; no model/Core dispatch.
                    result=self.ledger.recover(actor,body,recovered)
            if result.get('route')=='native':self.verify_result(body,result);check()
            verify_local(body,result);check()
            return result
        started=time.monotonic()
        try:
            result=self.run(body,check,lambda binding:self.ledger.native_binding(actor,body,binding));check()
        except VoiceDelegate as e:
            check();result={'route':'voice','native_no_effect_receipt':e.receipt}
        except Refused as exc:
            if str(exc)!='typed_owner_procedure_unavailable':
                result={'route':'unknown','answer':'The reviewed-knowledge request needs reconciliation. Your draft is preserved; nothing was resent.'}
            else:result={'route':'not_started','no_effect':True,'error_code':str(exc),'answer':'The local owner-approved procedure is not currently eligible. No Voice turn, cloud request or pane command was sent. Your draft is retained.'}
        except Exception:result={'route':'unknown','answer':'The reviewed-knowledge request needs reconciliation. Your draft is preserved; nothing was resent.'}
        if result.get('route')=='native':self.verify_result(body,result);check()
        verify_local(body,result);check()
        result['routing_seconds']=round(time.monotonic()-started,3)
        return self.ledger.finish(actor,body,result)

SENTINEL_ROUTING_NOTE=(
    'This is a READ-ONLY typed knowledge branch while Sentinel is the selected module. '
    'The only source it can read is the admitted reviewed Sentinel profile lesson. '
    'For an unambiguous question about documented Sentinel Property or Network knowledge, select its exact detail read. '
    'Live telemetry is not provided by the lesson. Do not claim a fresh device observation. '
    'For pane commands, device/state changes, assignments, mixed action-and-knowledge requests, unrelated topics or pure conversation, '
    'choose conversation with the single reply DELEGATE_VOICE. This is a routing decision only: do not perform, promise or approve an action. '
    'The original request goes unchanged to the existing Voice route only after a verified no-effect delegation. '
    'The source read still requires real Core disposition and exact current source evidence. Never invent source approval.')

def routing_note(body):
    if body['subject']=='sentinel':return SENTINEL_ROUTING_NOTE
    spec=selected(body)
    return (
        'This is a READ-ONLY typed knowledge branch while '+body['subject']+' is the selected visible map. '
        'Its only readable source is the admitted reviewed profile lesson '+spec['lesson']+'. '
        'For an unambiguous question about '+spec['topic']+', select the exact profile_lessons detail read with lesson_id '+spec['lesson']+'. '
        'The lesson is documented knowledge, not a fresh provider/device observation. '
        'For pane commands, device/state changes, assignments, mixed action-and-knowledge requests, unrelated topics or pure conversation, '
        'choose conversation with the single reply DELEGATE_VOICE. Do not execute, promise or approve an action. '
        'The original input may reach the existing Voice route only after verified no-effect delegation. '
        'The source read still needs real Core disposition and exact current evidence. Never invent source approval.')

def local_procedure(body):
    if body['subject']!='olympus':return None
    from api.typed_owner_procedure import select
    try:return select(body['text'])
    except Exception:raise Refused('typed_owner_procedure_unavailable') from None

def verify_local(body,result):
    if result.get('local_procedure') and local_procedure(body)!=result['local_procedure']:
        raise Refused('typed_owner_procedure_changed')

def runtime_run(handler,session,body,check,observe):
    """Only real installed callbacks; no verifier or model transport from HTTP."""
    procedure=local_procedure(body)
    if procedure is not None:
        check();return {'route':'owner_procedure_v2','local_procedure':procedure}
    lesson=selected(body)['lesson']
    from api.lesson_route import bind_turn
    from api.config import STATE_DIR
    from api.profile_lesson_source import LessonSource,capability,validate_packet
    from api.core_record_runtime import RuntimeRecordSources
    from api.core_native_governance import build_core_governance
    from api.native_gpt_entry import run_core_admitted_native_call
    from api.biggy_gpt import request_gpt_reply,get_scoped_gpt_request_row,enabled
    from api.biggy_voice_route import SYSTEM_PROMPTS,WORKSPACE_AGENT_HANDOFF_RULE
    from api.core_source_contract import canonical_hash
    from api.argus_route import _pa_core_token
    from urllib.request import urlopen
    from api.security_gate.outbound import enrolled
    if not enabled() or enrolled('biggy'):raise Refused('typed_native_unavailable')
    sid=body['session_id'];rid=body['request_id'];scope='biggy:'+sid
    turn=bind_turn(handler,session,{'dialog_operation':'dialog_message','request_id':rid},rid)
    if turn is None:raise Refused('typed_lesson_binding_unavailable')
    original_access_check=turn._check_access
    def admitted_access_check():
        check();original_access_check()
    turn._check_access=admitted_access_check
    try:
        turn.check();check()
        def factory(*,binding,admitted_core_capabilities):
            turn.select();turn.check_binding({'request_id':rid,'session_id':sid,'conversation_scope_hash':hashlib.sha256(scope.encode()).hexdigest(),'module_context':None})
            return LessonSource(binding,access=turn.access)
        class LessonOnly(RuntimeRecordSources):
            def read(self,request,**kwargs):
                if {k:request.get(k) for k in ('namespace','operation','lesson_id')}!={'namespace':'profile_lessons','operation':'detail','lesson_id':lesson}:raise Refused('typed_source_not_allowed')
                return super().read(request,**kwargs)
        home=Path(turn.access.home)
        if STATE_DIR!=home/'webui-state':raise Refused('typed_profile_state_mismatch')
        sources=LessonOnly(profile='biggy',session_id=sid,profile_home=home,state_root=STATE_DIR,lesson_factory=factory)
        sources.bindings={};sources.capabilities=[capability('biggy',sid)]
        gov=build_core_governance(session,request_id=rid,conversation_scope=scope,opener=urlopen,token_provider=_pa_core_token,
            state_dir=STATE_DIR/'biggy-gpt',runtime_sources=sources,durable_phases=True,lesson_turn=turn)
        if gov['module_context'] is not None:raise Refused('typed_conflicting_module')
        def call(messages,admit):
            check();turn.check()
            observe({'input_hash':hashlib.sha256(json.dumps(messages,sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
                'scope_hash':hashlib.sha256(scope.encode()).hexdigest()})
            return request_gpt_reply(messages,request_id=rid,conversation_scope=scope,on_delta=None,core_admission=admit,
                expect_governed_plan=True,require_native_governed_plan=True,conversation_first=True,state_dir=STATE_DIR/'biggy-gpt')
        def output(primary,binding):
            check();turn.check()
            return guard_output(gov['native_output'](primary,binding),turn,body['subject'])
        result=run_core_admitted_native_call([{'role':'system','content':SYSTEM_PROMPTS['biggy']+'\n'+WORKSPACE_AGENT_HANDOFF_RULE+'\n'+routing_note(body)},{'role':'user','content':body['text']}],
            request_id=rid,conversation_scope=scope,module_context=None,native_call=call,
            admission=gov['admission'],disposition=gov['disposition'],native_output=output,
            journal_owned_admission=True,conversation_first=True,source_capabilities=sources.capabilities,finish_read=gov['finish_read'])
        check();turn.check_evidence()
        verified=verified_result(body,result)
        check();turn.check_evidence()
        return verified
    finally:turn.close()

def verified_result(body,result):
        spec=selected(body);lesson=spec['lesson']
        from api.config import STATE_DIR
        from api.biggy_gpt import get_scoped_gpt_request_row
        from api.profile_lesson_source import validate_packet,capability
        from api.core_source_contract import canonical_hash
        sid=body['session_id'];rid=body['request_id'];scope='biggy:'+sid
        if (result.get('final_answer') is not True or result.get('delivery_state')!='completed' or not isinstance(result.get('reply'),str)
            or not 1<=len(result['reply'])<=9500
            or result.get('request_id')!=rid or result.get('session_id')!=sid):raise Refused('typed_no_verified_answer')
        row=get_scoped_gpt_request_row(rid,conversation_scope=scope,state_dir=STATE_DIR/'biggy-gpt');read=row.get('record_source_read') or {};packet=read.get('packet')
        if read.get('state')!='completed' or not isinstance(packet,dict):raise Refused('typed_no_source_receipt')
        validate_packet(packet,read['request'],[capability('biggy',sid)])
        if (packet['request_id']!=rid or packet['session_id']!=sid or packet['gaps'] or not packet['complete']
                or read['packet_hash']!=canonical_hash(packet) or result.get('source_packet_hash')!=read['packet_hash']
                or result.get('operation_id')!=packet['operation_id']
                or packet['selection']!={'namespace':'profile_lessons','operation':'detail','lesson_id':lesson}):raise Refused('typed_source_receipt_mismatch')
        selected_row=packet['rows'][0]
        if selected_row.get('availability')!='available':raise Refused('typed_source_unavailable')
        return {'route':'native','answer':result['reply'],'evidence':{'title':spec['title'],'read_at':packet['source_observed_at'],
            'lesson_revision':selected_row['reviewed_revision'],'content_sha256':selected_row['content_sha256'],'packet_sha256':read['packet_hash'],
            'native_thread_id':row['native_thread_id'],'native_turn_id':row['native_turn_id'],'source_gaps':packet['gaps'],'current_material_pins':True}}

def reconcile_retained(body,binding):
    from api.config import STATE_DIR
    from api.biggy_gpt import get_scoped_gpt_request_row
    from api.core_record_orchestration import retained_record_result
    sid=body['session_id'];rid=body['request_id'];scope='biggy:'+sid
    try:
        row=get_scoped_gpt_request_row(rid,conversation_scope=scope,state_dir=STATE_DIR/'biggy-gpt')
        if row.get('input_hash')!=binding.get('input_hash') or row.get('scope_hash')!=binding.get('scope_hash'):raise Refused('typed_recovery_binding_mismatch')
        result=retained_record_result(rid,scope,state_dir=STATE_DIR/'biggy-gpt')
        return verified_result(body,result) if result is not None else None
    except (KeyError,ValueError):return None

def verify_current(body,result,home):
    lesson=selected(body)['lesson']
    from api.biggy_gpt import get_scoped_gpt_request_row
    from api.profile_lesson_source import validate_packet,capability,load_reviews,material_versions
    from api import profile_lesson_source as ps
    from api.biggy_lesson_memory import read_note,digest
    from api.core_source_contract import canonical_hash
    from api.config import STATE_DIR
    sid=body['session_id'];rid=body['request_id'];e=result.get('evidence') or {}
    record=get_scoped_gpt_request_row(rid,conversation_scope='biggy:'+sid,state_dir=STATE_DIR/'biggy-gpt')
    read=record.get('record_source_read') or {};packet=read.get('packet')
    if not isinstance(packet,dict) or read.get('state')!='completed':raise Refused('typed_retained_source_missing')
    validate_packet(packet,read['request'],[capability('biggy',sid)])
    if (packet['request_id']!=rid or packet['session_id']!=sid or packet['gaps']
        or packet['selection']!={'namespace':'profile_lessons','operation':'detail','lesson_id':lesson}
        or read['packet_hash']!=e.get('packet_sha256') or read['packet_hash']!=canonical_hash(packet)):raise Refused('typed_retained_source_mismatch')
    review=next((x for x in load_reviews()['lessons'] if x['lesson_id']==lesson),None)
    note=read_note(home,lesson)
    if (not review or review['status']!='accepted' or not note
        or review['revision']!=note['revision'] or note['revision']!=e.get('lesson_revision')
        or digest(note['provenance'])!=review['provenance_sha256']
        or material_versions(review,Path(ps.__file__).resolve().parents[1])!=review['material_sources']):raise Refused('typed_current_source_changed')

def canary_status(handler,parsed):
    """Compatibility status: normal authenticated writable Biggy eligibility."""
    from urllib.parse import parse_qs
    from api.paperclip_attention_notifications import account_scope
    from api.models import get_session
    from api.profile_lesson_source import bind
    from api.olympus_control import _biggy_browser_allowed
    from api.helpers import j
    enabled=False;binding=None
    try:
        q=parse_qs(parsed.query,strict_parsing=True)
        if set(q)!={'session_id','client_id'} or any(len(v)!=1 for v in q.values()):raise Refused('typed_status_binding')
        sid=q['session_id'][0];client=q['client_id'][0]
        if not valid_id(sid) or not valid_id(client) or not _biggy_browser_allowed(handler):raise Refused('typed_status_auth')
        actor=account_scope(handler);session=get_session(sid);access=bind(handler,session)
        if not actor or access is None or session.profile!='biggy' or getattr(session,'read_only',False):raise Refused('typed_status_auth')
        access.check();binding={'actor_sha256':actor,'session_id':sid,'client_id':client};enabled=True
    except (ValueError,KeyError,TypeError,OSError):pass
    raw=canonical({'enabled':enabled,'binding':binding});handler.send_response(200);handler.send_header('Content-Type','application/json');handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length',str(len(raw)));handler.end_headers();handler.wfile.write(raw);return True


def handle(handler,parsed,method,*,ledger_root=None):
    """Registered only behind the WebUI's existing auth/CSRF checks."""
    from api.paperclip_attention_notifications import account_scope
    from api.models import get_session
    from api.profile_lesson_source import bind
    from api.olympus_control import _biggy_browser_allowed
    from api.config import STATE_DIR
    def send(status,data):
        raw=canonical(data);handler.send_response(status);handler.send_header('Content-Type','application/json');handler.send_header('Cache-Control','no-store');handler.send_header('Content-Length',str(len(raw)));handler.end_headers();handler.wfile.write(raw);return True
    try:
        if method!='POST' or parsed.query:raise Refused('typed_method_invalid')
        if not _biggy_browser_allowed(handler):raise Refused('typed_same_origin_csrf_required')
        n=int(handler.headers.get('Content-Length','0'))
        if not 0<n<12000:raise Refused('typed_body_bound')
        body=validate(json.loads(handler.rfile.read(n)))
        actor=account_scope(handler)
        if not actor:raise Refused('typed_account_unavailable')
        session=get_session(body['session_id'])
        if session.profile!='biggy' or getattr(session,'read_only',False):raise Refused('typed_session_unavailable')
        access=bind(handler,session)
        if access is None:raise Refused('typed_authenticated_session_required')
        original_check=access.check
        def check():
            original_check()
            if account_scope(handler)!=actor or session.session_id!=body['session_id'] or session.profile!='biggy' or getattr(session,'read_only',False):raise Refused('typed_account_or_session_changed')
        check()
        gateway=Gateway(Ledger(ledger_root or STATE_DIR/'typed-sentinel-learning'),lambda req,guard,observe:runtime_run(handler,session,req,guard,observe),
            lambda req,result:verify_current(req,result,Path(access.home)),reconcile_retained)
        result=gateway.submit(actor,body,check)
        check()
        return send(200,result)
    except (Refused,ValueError,KeyError,TypeError,OSError) as exc:
        code=str(exc) if isinstance(exc,Refused) and re.fullmatch(r'[a-z_]{5,80}',str(exc)) else 'typed_request_unavailable'
        return send(409,{'route':'unavailable','error_code':code,'answer':'Reviewed knowledge is unavailable for this authenticated context. Your draft is preserved.'})
