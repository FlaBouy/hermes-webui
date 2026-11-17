"""Explicit owner-process startup for the staged voice coordinator.

No database, configuration or credential is created here. This is disabled
unless a private, reviewed config explicitly selects this process. The external
Core/RAG credential boundary and full release procedure still require review.
"""
import contextlib,copy,json,logging,os,re,stat,threading,time,urllib.parse,urllib.request
from pathlib import Path

class VoiceStartupRefused(ValueError):pass

def _unique_pairs(pairs):
    value={}
    for key,item in pairs:
        if key in value:raise VoiceStartupRefused('configuration_invalid')
        value[key]=item
    return value

def _read_config(path):
    if not isinstance(path,str) or not os.path.isabs(path):raise VoiceStartupRefused('configuration_unavailable')
    parent=Path(path).parent.lstat()
    if not stat.S_ISDIR(parent.st_mode) or parent.st_uid!=os.getuid() or parent.st_mode&0o077:raise VoiceStartupRefused('configuration_unavailable')
    fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    try:
        st=os.fstat(fd)
        if not stat.S_ISREG(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode&0o077 or st.st_nlink!=1 or not 1<=st.st_size<=16384:raise VoiceStartupRefused('configuration_unavailable')
        raw=os.read(fd,16385)
    finally:os.close(fd)
    try:value=json.loads(raw,object_pairs_hook=_unique_pairs)
    except Exception:raise VoiceStartupRefused('configuration_unavailable') from None
    keys={'version','port','state_dir','secrets','n8n_peer_ips'}
    if not isinstance(value,dict) or type(value.get('version')) is not int or value['version'] not in (1,2):raise VoiceStartupRefused('configuration_invalid')
    if set(value)!=(keys|({'wake_private_key_file'} if value['version']==2 else set())) or type(value['port']) is not int or value['port']!=8790:raise VoiceStartupRefused('configuration_invalid')
    if not isinstance(value['state_dir'],str) or not os.path.isabs(value['state_dir']):raise VoiceStartupRefused('configuration_invalid')
    state=Path(value['state_dir']);info=state.lstat()
    from api.voice_shared_config import _local_apfs
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077
        or state.resolve(strict=True)!=state or not _local_apfs(state) or Path(path).parent!=state
        or (state/'PREPARING').exists()):raise VoiceStartupRefused('configuration_invalid')
    if not isinstance(value['secrets'],dict) or set(value['secrets'])!={'claim','pull','rag','phase','policy'}:raise VoiceStartupRefused('configuration_invalid')
    if (any(not isinstance(v,str) or not os.path.isabs(v) or Path(v).parent!=state for v in value['secrets'].values())
        or len(set(value['secrets'].values()))!=5):raise VoiceStartupRefused('configuration_invalid')
    if not isinstance(value['n8n_peer_ips'],list) or not value['n8n_peer_ips']:raise VoiceStartupRefused('configuration_invalid')
    if value['version']==2:
        wake=value['wake_private_key_file']
        if not isinstance(wake,str) or not os.path.isabs(wake) or Path(wake).parent!=state or wake in value['secrets'].values():raise VoiceStartupRefused('configuration_invalid')
    return value

def _validate_db(connection,table,columns,*,unique=()):
    try:
        if connection.execute('PRAGMA quick_check').fetchone()!=('ok',):raise VoiceStartupRefused('journal_invalid')
        info=connection.execute('PRAGMA table_info('+table+')').fetchall();actual=[row[1] for row in info]
        if actual!=columns:raise VoiceStartupRefused('journal_schema_invalid')
        if not info or info[0][5]!=1 or any(row[5] for row in info[1:]):raise VoiceStartupRefused('journal_schema_invalid')
        unique_indexes=set()
        for index in connection.execute('PRAGMA index_list('+table+')'):
            if index[2]!=1:continue
            name=index[1]
            if not re.fullmatch(r'[A-Za-z0-9_]+',name):raise VoiceStartupRefused('journal_schema_invalid')
            unique_indexes.add(tuple(row[2] for row in connection.execute('PRAGMA index_info('+name+')')))
        if any(tuple(columns_) not in unique_indexes for columns_ in unique):raise VoiceStartupRefused('journal_schema_invalid')
    finally:connection.close()

class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):raise VoiceStartupRefused('core_redirect_refused')

def build_bundle(config):
    """Compose actual server authorities; no HTTP call or database creation."""
    from api import argus_route,biggy_realtime,models,routes
    from api.chief_gui.native_call import call_active
    from api.profiles import profile_scope_for_detached_worker
    from api.realtime_read_authority import physical_current
    from api.security_gate.outbound import enrolled
    from api.workspace_realtime_context import context_items
    from api.voice_pedal_stop_config import boot_identifier,credential_from_file
    from api.voice_coordinator_factory import build
    from api.voice_core_attestation import CorePhaseAttestor
    from api.voice_realtime_core_journal import Journal as CoreJournal
    from api.voice_realtime_core_transport import build as core_transport
    from api.voice_realtime_core import RealtimeCoreTurns
    from api.voice_pull_bridge import PullBridge
    from api.voice_internal_rag_exchange import RagExchange
    from api.voice_selected_policy import SelectedPolicy
    from api.voice_core_adapter import SelectedReadCoreAdapter
    from api.voice_capability_registry import CapabilityRegistry
    from api.voice_document_location_adapter import DocumentLocationAdapter
    from api.voice_document_commit import commit_document
    from api.rag_document_location_route import validated_location_reply
    from api import rag_document_discovery
    from api.voice_executor_http import Executor
    from api.voice_turn_ledger import Ledger
    from api.voice_quotation_contract import QuotationAdapter,spoken_summary
    from api.voice_quotation_source_verifier import make_verifier
    from api.voice_quotation_source_binding import make_installed_verifier
    from api.voice_source_scope import source_capability
    from api.voice_quotation_commit import commit as commit_quotation
    from api.retained_output import output_metadata
    from api.input_capture import metadata as capture_metadata

    state=Path(config['state_dir']);secrets={k:credential_from_file(v) for k,v in config['secrets'].items()}
    if len(set(secrets.values()))!=len(secrets):raise VoiceStartupRefused('credential_scopes_not_distinct')
    boot_identifier()  # Refuse startup if exact same-boot Stop ordering is unavailable.
    url=urllib.parse.urlsplit(argus_route._PA_CORE_WEBHOOK_URL)
    if url.scheme!='http' or url.hostname not in {'127.0.0.1','localhost','::1'} or url.port!=5680 or url.username or url.password or url.query or url.fragment or not url.path.startswith('/webhook/'):
        raise VoiceStartupRefused('core_endpoint_invalid')
    if not argus_route._pa_core_token():raise VoiceStartupRefused('core_credential_unavailable')
    owner=biggy_realtime.OWNER
    if (getattr(owner,'_shared_audio_startup_state',None)!='ready'
        or getattr(getattr(owner,'managed_audio',None),'store',None) is None or owner.managed_audio.store.schema!=4
        or getattr(owner,'shared_owner_pid',None)!=os.getpid()):raise VoiceStartupRefused('owner_authority_unavailable')
    if output_metadata().read().get('active') is not None or capture_metadata().read().get('active') is not None:
        raise VoiceStartupRefused('legacy_capture_or_output_unsettled')
    turn_path=state/'voice-turns.sqlite3';core_path=state/'voice-realtime-core.sqlite3';pull_path=state/'voice-pull.sqlite3';rag_path=state/'voice-rag.sqlite3'
    _validate_db(Ledger(turn_path)._connection(),'turns',['request_id','session_id','turn_id','input_sha256','source','admit_sha256','claim_sha256','state','decision','receipt_sha256'],unique=(('session_id','turn_id'),))
    journal=CoreJournal(core_path)
    _validate_db(journal.connect(),'phases',['request_id','session_id','turn_id','context_sha256','state','admission_sha256','provider_response_id','output_sha256','disposition_sha256'],unique=(('session_id','turn_id'),))
    slot={};opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),_NoRedirect())
    def gate_factory(verifier,authorize):
        def authorize_phase(sid,tid,rid,context):authorize(models.get_session(sid),tid,rid,context)
        attestor=CorePhaseAttestor(secret=secrets['phase'],peers=config['n8n_peer_ips'],journal=journal,authorize=authorize_phase);slot['attestor']=attestor
        transport=core_transport(opener=opener.open,token_provider=argus_route._pa_core_token,deadline=lambda:time.time()+30,attestor=attestor)
        return RealtimeCoreTurns(journal=journal,provider=verifier,admission=transport['admission'],disposition=transport['disposition'],authorize=authorize,selected_read_policy=lambda *args:slot['policy'].verify(*args))
    def pa_request(session,tid,rid,text,result):
        args=result.get('tool_arguments') if isinstance(result,dict) else None
        if not isinstance(args,dict):raise VoiceStartupRefused('tool_request_unavailable')
        from api.biggy_pa_ownership import mixed_exact_document
        if mixed_exact_document(text):
            raise VoiceStartupRefused('document_pa_separate_requests')
        request={'session_id':session.session_id,'objective':text,'correlation_id':rid,'idempotency_key':rid,'authority':'owner_local_biggy_chat'}
        if 'olympus_request' in args:
            from api.olympus_control import validate_action_for_owner
            from api.workspace_discussion import WORKSPACE_TURN_ATTR
            if set(args)!={'olympus_request'} or getattr(session,WORKSPACE_TURN_ATTR,None) is not None:
                raise VoiceStartupRefused('olympus_voice_scope_invalid')
            row=runtime.admission.pending.get(tid) or {}
            request['olympus_request']=validate_action_for_owner(args['olympus_request'],text,receiver=row.get('olympus_receiver'))
        return request
    voice_tool=biggy_realtime.coordinated_handoff_tool()
    runtime=build(owner=owner,ledger_path=turn_path,claim_secret=secrets['claim'],session_getter=models.get_session,session_lock=routes._get_session_agent_lock,
        physical_current=physical_current,chief_active=call_active,profile_compatible=lambda s:getattr(s,'profile',None)=='biggy',privacy_enrolled=enrolled,
        context_for=biggy_realtime.context_for,context_items=context_items,core_handoff_tool=voice_tool,pa_request_factory=pa_request,
        deadline_policy=lambda *args:int(time.time()*1000)+30000,core_callable=argus_route.try_argus_pa_core,invoke_coordinator=lambda tid:slot['pull'].invoke(tid),
        voice_id=biggy_realtime.AUSTIN,realtime_core_gate_factory=gate_factory,worker_scope=lambda:profile_scope_for_detached_worker('biggy',purpose='voice coordinator'))
    if config['version']==2:
        from api.voice_jwt_wake import Wake
        wake=Wake(config['wake_private_key_file'],'http://127.0.0.1:5680/webhook/biggy-voice-wake-v1')
    else:wake=None
    pull=PullBridge(pull_path,runtime.admission,secrets['pull'],wake=wake);rag=RagExchange(rag_path,runtime.admission,models.get_session,secrets['rag'])
    _validate_db(pull._db(),'pulls',['turn_ref','owner_instance','state','claim_hash','result_hash','created_ms'])
    _validate_db(rag._db(),'rag_exchange',['ref_hash','call_hash','state','result_hash'],unique=(('call_hash',),))
    slot['pull']=pull;policy=SelectedPolicy(secret=secrets['policy'],authorize=runtime.admission.authorize_tool_dispatch);slot['policy']=policy
    local=threading.local()
    def internal_transport(message,*,correlation_id):
        result=rag.exchange(local.call,message,correlation_id)
        if result.get('ok') is not True or result.get('correlation_id')!=correlation_id or result.get('answer_mode')!='document_location':raise VoiceStartupRefused('rag_response_unconfirmed')
        reply,citations=validated_location_reply(result,message)
        return {'handled':True,'ok':True,'reply':'**A.R.G.U.S.:** '+reply,'spoken_text':'','spoken_reply':'','suppress_speech':True,'answer_mode':'document_location','model_used':None,'status':result.get('status'),'links':result.get('links') or [],'citations':citations,'correlation_id':correlation_id,'receipt':result.get('receipt'),'transport':'argus_rag'}
    document=DocumentLocationAdapter(session_getter=models.get_session,authorize=runtime.admission.authorize_tool_dispatch,transport=internal_transport,correlation_factory=argus_route.mint_correlation_id,discover=rag_document_discovery.resolve_discovery,revalidate=rag_document_discovery.revalidate_discovery)
    def document_dispatch(call):
        local.call=call
        try:return document(call)
        finally:local.call=None
    def policy_register(call):
        with runtime.admission.lock:
            matches=[(tid,row['session']) for tid,row in runtime.admission.pending.items() if row['args'][2]==call.get('correlation_id')]
        if len(matches)!=1:raise VoiceStartupRefused('policy_turn_unavailable')
        tid,session=matches[0];return policy.register(session,tid,call['correlation_id'],call)
    verifier_lock=threading.Lock();verifier_slot={}
    def verify_quote(citation):
        with verifier_lock:
            if 'verify' not in verifier_slot:verifier_slot['verify']=make_installed_verifier(make_verifier=make_verifier)
            verifier=verifier_slot['verify']
        return verifier(citation)
    quotation=QuotationAdapter(session_getter=models.get_session,authorize=runtime.admission.authorize_tool_dispatch,
        transport=lambda call,query:rag.exchange(call,query,call['correlation_id']),verify_citation=verify_quote)
    from api.voice_olympus_control import CAPABILITY as OLYMPUS, execute as execute_olympus
    def olympus_dispatch(call):
        with runtime.admission.lock:
            matches=[(tid,row['session']) for tid,row in runtime.admission.pending.items() if row.get('core_call')==call]
        if len(matches)!=1:
            raise VoiceStartupRefused('olympus_voice_turn_unavailable')
        tid,session=matches[0]
        return execute_olympus(runtime.admission,session,tid,call)
    runtime.admission.core_adapter=CapabilityRegistry({
        ('rag.document.location',1):document_dispatch,('rag.qualified.quotation',1):quotation,
        ('pa.core.turn',1):SelectedReadCoreAdapter(argus_route.try_argus_pa_core,policy_register=policy_register),
        (OLYMPUS,1):olympus_dispatch,
    })
    def capability(session,tid,rid,result,inp):
        args=result.get('tool_arguments') or {}
        selected=source_capability(session,tid,rid,result,inp)
        if selected is not None:return selected
        if 'read_plan' in args:return ('pa.core.turn',1)
        if 'olympus_request' in inp:return (OLYMPUS,1)
        shape='empty' if not args else 'rag_request' if set(args)=={'rag_request'} else 'rea_request' if set(args)=={'rea_request'} else 'other'
        logging.getLogger('biggy.voice.diagnostic').warning('voice_capability stage=selector reason=unsupported arg_shape=%s',shape)
        raise VoiceStartupRefused('unsupported_tool_capability')
    runtime.admission.capability_selector=capability
    def document_commit(session,tid,rid,call,decision):
        runtime.admission.authorize_tool_dispatch(session,call);gate=runtime.admission.realtime_core_gate
        gate.authorize_document(session,tid,rid,call,decision)
        return commit_document(admission=runtime.admission,adapter=document,session=session,turn_id=tid,request_id=rid,call=call,coordinator=decision,core_authority=gate.verify_document)
    runtime.admission.tool_committer=document_commit
    def quotation_commit(session,tid,rid,call,decision):
        runtime.admission.authorize_tool_dispatch(session,call);gate=runtime.admission.realtime_core_gate
        gate.authorize_quotation(session,tid,rid,call,decision)
        return commit_quotation(admission=runtime.admission,adapter=quotation,session=session,turn_id=tid,request_id=rid,call=call,coordinator=decision,core_authority=gate.verify_quotation)
    runtime.admission.quotation_committer=quotation_commit
    def verify_quotation_delivery(session,tid,rid,result):
        with runtime.admission.lock:
            pending=runtime.admission.pending.get(tid)
            if not pending or pending.get('session') is not session or pending.get('stage')!='decided' or pending.get('args',())[:3]!=(session.session_id,tid,rid):return False
            call=copy.deepcopy(pending.get('core_call'))
        if not isinstance(call,dict) or call.get('capability_id')!='rag.qualified.quotation':return False
        try:
            evidence=quotation.revalidate_for_commit(session,rid,call)
            spoken=spoken_summary(evidence,call.get('input',{}).get('objective'))
            return isinstance(result,dict) and result.get('request_id')==rid and result.get('text')==spoken
        except Exception:return False
    runtime.verify_quotation_delivery=verify_quotation_delivery
    runtime.forget_quotation_content=quotation.forget_verified_content
    return runtime,Executor(pull=pull,rag=rag,core=slot['attestor']),policy

def install_bundle(bundle):
    """Install all callback and runtime authorities before serving requests."""
    from api import voice_coordinator_http as coordinator,voice_executor_http as executor,voice_selected_policy_http as selected
    runtime,exec_authority,policy=bundle;owner=runtime.admission.owner
    names=('coordinator_begin_authority','coordinator_ack_check','coordinator_output_check')
    with coordinator._lock,executor._lock,selected._lock,owner.lock:
        if coordinator._runtime is not None or executor._executor is not None or selected._policy is not None:raise VoiceStartupRefused('startup_already_installed')
        old={name:getattr(owner,name,None) for name in names}
        try:
            executor.install(exec_authority);selected.install(policy);coordinator.install_runtime(runtime)
        except BaseException:
            coordinator._runtime=None;executor._executor=None;selected._policy=None
            for name,value in old.items():setattr(owner,name,value)
            raise

def start_if_configured(port):
    path=os.environ.get('BIGGY_VOICE_COORDINATOR_CONFIG_FILE','')
    from api.biggy_realtime import OWNER
    shared=getattr(getattr(getattr(OWNER,'managed_audio',None),'store',None),'schema',None)==4
    with OWNER.lock:OWNER.coordinator_required=bool(path) or shared
    if not path:return 'disabled'
    config=_read_config(path)
    if port!=config['port']:raise VoiceStartupRefused('owner_port_mismatch')
    from api.profiles import get_active_profile_name
    if get_active_profile_name()!='biggy':raise VoiceStartupRefused('owner_profile_mismatch')
    install_bundle(build_bundle(config));return 'ready'
