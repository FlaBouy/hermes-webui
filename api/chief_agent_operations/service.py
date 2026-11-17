"""Host composition point; invoked only by the authenticated canonical relay.

This is not an HTTP route. Qualification and deadline authorization are installed
by the lifecycle owner, never selected by request JSON. Session cache owns RPC
resources only; the canonical activity journal remains the sole durable record.
"""
import threading
from .canonical_fence import CanonicalFenceAuthority
from .codex_adapter import CodexTaskAdapter
from .codex_observations import native_observation
from .exact_task_adapter import Refused
from .journal_bridge import JournalBridge
from .source_attestation import sign_journal_call, sign_source
from .qualification import RetainedQualification, qualify_existing_call
from .canonical_fence import read_existing_request
from .exact_task_adapter import digest
import json
import time
from urllib.request import Request

WORKSPACE = '/Users/rick/hermes-webui/work/agent-operations-codex-acceptance'
_SERVICE = None
_SERVICE_LOCK = threading.RLock()


def _native_source(observation,outcome):
    return dict(provider='codex',native_task_id=observation['native_task_id'],
        native_run_id=observation['native_run_id'],outcome=outcome,
        termination_confirmed=observation['termination_confirmed'],native_execution=observation)


class _BiggyCodexAdapter(CodexTaskAdapter):
    def _deadline(self, context, thread_id, turn_id):
        # Timer owns a dedicated thread. Carry the admitted fixed Biggy source
        # context through both authorization and interrupt, then release it.
        from api.profiles import set_request_profile, clear_request_profile
        set_request_profile('biggy')
        try: return super()._deadline(context,thread_id,turn_id)
        finally: clear_request_profile()


def _workspace_post(path, packet):
    from api.biggy_workspace_embed import load_upstream_origin, _owner_session_token, _upstream_opener
    origin=load_upstream_origin()
    if not origin: raise Refused('canonical_bridge_unavailable')
    request=Request(origin+path,data=json.dumps(packet,ensure_ascii=False,allow_nan=False).encode('utf-8'),
        headers={'Cookie':'biggy_owner_session='+_owner_session_token(),'Content-Type':'application/json','Origin':origin})
    with _upstream_opener().open(request,timeout=8) as response:
        raw=response.read(2_500_001)
        if response.status!=200 or len(raw)>2_500_000:raise Refused('bounded_canonical_response_required')
    return json.loads(raw)


def _deadline_authorization(context, thread_id, turn_id):
    call=dict(request_id=context['request_id'],dispatch_operation_id=context['operation_id'],
        operation_id='timeout-'+digest([context['operation_id'],thread_id,turn_id])[:48],
        native_task_id=thread_id,native_run_id=turn_id)
    receipt=sign_source('execution_journal',call,dict(provider='codex',source_action='timeout_cancel',
        dispatch_context_hash=digest(context),native_task_id=thread_id,native_run_id=turn_id))
    result=_workspace_post('/api/v1/chief-coordination/'+context['request_id']+'/timeout-cancel',
        {'call':call,'source_receipt':receipt})
    if result.get('already_terminal'): raise Refused('native_already_terminal_observe_only')
    return result['cancel_context']


def execute_existing_operation(request_id, operation_id, action='dispatch'):
    """Only selectors cross this boundary; context comes from canonical storage."""
    from .journal_bridge import ID
    if (not isinstance(request_id,str) or not ID.fullmatch(request_id) or
            not isinstance(operation_id,str) or not ID.fullmatch(operation_id) or
            action not in {'dispatch','observe','cancel'}): raise Refused('exact_operation_selectors_required')
    state=read_existing_request(request_id)
    operation=state.get('operations',{}).get(operation_id)
    if not operation or operation.get('kind')!=('cancel' if action=='cancel' else 'dispatch'):
        raise Refused('canonical_execution_operation_required')
    context=operation['envelope']
    from .paperclip_current_service import is_current_state, current_service
    if is_current_state(state):
        service=current_service(_deadline_authorization)
    else:
        global _SERVICE
        with _SERVICE_LOCK:
            if _SERVICE is None: _SERVICE=CodexSourceService(RetainedQualification(),_deadline_authorization)
            service=_SERVICE
    if action=='observe':
        result=service.observe(context)
        if (result.get('observation') or {}).get('cancellation_observation')=='cancellation_confirmed':
            current=read_existing_request(request_id)
            for cancel_id,cancel in current['operations'].items():
                data=cancel.get('envelope',{}).get('data',{})
                if cancel.get('kind')=='cancel' and cancel.get('status')=='uncertain' and data.get('dispatch_operation_id')==operation_id:
                    receipt=sign_source('cancel_receipt',cancel['envelope'],_native_source(result['observation'],'cancellation_confirmed'))
                    result['canonical_result']=_submit_native_receipt(cancel['envelope'],receipt,result['journal'])
        return result
    result=(service.cancel_once if action=='cancel' else service.dispatch_once)(context,context['deadline_ms'])
    if result.get('source_receipt'):
        result['canonical_result']=_submit_native_receipt(context,result['source_receipt'],result['journal'])
    return result


def _submit_native_receipt(context,receipt,journal):
    """Durably retain callback bytes before I/O; uncertain callbacks never resend."""
    request_id,operation_id=context['request_id'],context['operation_id']
    current=read_existing_request(request_id)['operations'][operation_id]
    if current['status']=='receipted':return {'already_receipted':True}
    event_id='native-receipt-attempt-'+operation_id
    if any(e['event_id']==event_id for e in journal['events']):
        return {'submission':'retained_uncertain_no_resend','operation_id':operation_id}
    bridge=JournalBridge(request_id,sign_journal_call)
    bridge.record(journal['operation_id'],journal['context_hash'],dict(event_id=event_id,kind='observation',
        provider='codex',observed_at_ms=time.time_ns()//1_000_000,
        payload=dict(native_receipt_submission=dict(operation_id=operation_id,receipt=receipt))))
    return _workspace_post('/api/v1/chief-coordination/'+request_id+'/native-receipt',
        {'operation_id':operation_id,'receipt':receipt})


class CodexSourceService:
    def __init__(self, qualification, deadline_handler, *, rpc_factory=None):
        if not callable(getattr(qualification, 'verify', None)) or not callable(deadline_handler):
            raise Refused('host_qualification_and_deadline_authorization_required')
        self.authority = CanonicalFenceAuthority(qualification)
        self.deadline_handler = deadline_handler
        self.rpc_factory = rpc_factory
        self.adapters = {}
        self.lock = threading.RLock()

    def _adapter(self, context):
        request_id = context['request_id']
        with self.lock:
            if request_id not in self.adapters:
                if self.rpc_factory is None:
                    from api.biggy_gpt_rpc import Rpc
                    factory = Rpc
                else: factory = self.rpc_factory
                self.adapters[request_id] = _BiggyCodexAdapter(self.authority,
                    JournalBridge(request_id, sign_journal_call), factory, WORKSPACE,
                    deadline_handler=self.deadline_handler)
            return self.adapters[request_id]

    def dispatch_once(self, context, deadline_ms):
        if context.get('deadline_ms') != deadline_ms: raise Refused('canonical_deadline_mismatch')
        state = self._adapter(context).dispatch(context)
        observation = native_observation(state)
        receipt = None
        if observation['native_run_id'] and any(e['kind'] == 'turn_started' for e in state['events']):
            receipt = sign_source('dispatch_receipt', context, _native_source(observation,'native_turn_started'))
        return dict(journal=state, observation=observation, source_receipt=receipt)

    def observe(self, context):
        state = self._adapter(context).observe(context)
        return dict(journal=state, observation=native_observation(state) if state else None)

    def cancel_once(self, context, deadline_ms):
        if context.get('deadline_ms') != deadline_ms: raise Refused('canonical_deadline_mismatch')
        state = self._adapter(context).cancel(context)
        observation = native_observation(state)
        receipt = None
        if observation['cancellation_observation'] == 'cancellation_confirmed':
            receipt = sign_source('cancel_receipt', context, _native_source(observation,'cancellation_confirmed'))
        return dict(journal=state, observation=observation, source_receipt=receipt)
