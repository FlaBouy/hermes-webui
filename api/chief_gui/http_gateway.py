"""Staged WebUI handler. No process, browser or listener starts on import."""
import atexit
import json
import threading
import time
import uuid
from pathlib import Path
if __package__:
    from .local_runtime import Runtime
    from .core_submission import authorize_submission
    from .proxy import owner_context, dispatch
else:
    from local_runtime import Runtime
    from core_submission import authorize_submission
    from proxy import owner_context, dispatch

_runtime = None
_guard = threading.Lock()
CONFIG = Path.home()/'.hermes/webui/chief-gui/runtime.json'

def _get_runtime():
    global _runtime
    with _guard:
        if _runtime is None:
            config=json.loads(CONFIG.read_text(encoding='utf-8'))
            _runtime=Runtime(config,CONFIG.with_name('receipts.json'), submission_authorizer=authorize_submission)
            from .recovery_control import ControlService
            _runtime.control_service=ControlService(_runtime)
            from .startup_connect import ConnectService
            _runtime.connect_service=ConnectService(_runtime)
        return _runtime

def _reply(handler,value,status):
    body=json.dumps(value,separators=(',',':')).encode()
    handler.send_response(status)
    handler.send_header('Content-Type','application/json')
    handler.send_header('Cache-Control','no-store')
    handler.send_header('Content-Length',str(len(body)))
    if handler.close_connection: handler.send_header('Connection','close')
    handler.end_headers()
    handler.wfile.write(body)

def handle_http(handler, parsed, method):
    call_actions={f'/api/chief-gui/call/{name}':name for name in ('request','wake','status','return','end','recover')}
    actions={'/api/chief-gui/ensure':'ensure','/api/chief-gui/read':'read','/api/chief-gui/submit':'submit'}
    control_actions={'/api/chief-gui/recovery/request':'request','/api/chief-gui/recovery/status':'status'}
    connect_actions={'/api/chief-gui/connect':'request','/api/chief-gui/connect/status':'status'}
    reconcile_path='/api/chief-gui/reconcile-prequeue'
    armory_paths={'/api/chief-gui/armory-read','/api/chief-gui/armory-result'}
    coordination_path='/api/chief-gui/coordination-command'
    if parsed.path != coordination_path and parsed.path != reconcile_path and parsed.path not in actions and parsed.path not in call_actions and parsed.path not in control_actions and parsed.path not in connect_actions and parsed.path not in armory_paths:return False
    if method!='POST':
        _reply(handler,{'error':'method_not_allowed','auto_resend':False},405);return True
    body_unread=True
    try:
        principal=owner_context(handler)
        length=int(handler.headers.get('Content-Length','0'))
        if not 0<length<=32768:raise ValueError('body_size')
        raw=handler.rfile.read(length)
        if len(raw)!=length: raise ValueError('incomplete_body')
        body_unread=False
        data=json.loads(raw)
        clock_probe=None
        if isinstance(data,dict) and 'clock_probe_id' in data:
            clock_probe=data['clock_probe_id']
            if not isinstance(clock_probe,str) or str(uuid.UUID(clock_probe))!=clock_probe:
                raise ValueError('Invalid clock probe identity')
            data={key:value for key,value in data.items() if key!='clock_probe_id'}
        if parsed.path == coordination_path:
            from .local_runtime import ROOM
            import re
            if (not isinstance(data,dict) or set(data)!={'schema','room','transport_request_id','reply_message_id','command_sha256'}
                    or data['schema']!='chief.gui-coordination-command.v1' or data['room']!=ROOM
                    or not isinstance(data['command_sha256'],str) or not re.fullmatch('[a-f0-9]{64}',data['command_sha256'])):
                raise ValueError('Invalid exact coordination lookup')
            from .coordination_relay import invoke_existing_command
            result=invoke_existing_command(data['transport_request_id'],data['reply_message_id'],data['command_sha256'])
        elif parsed.path in armory_paths:
            from .local_runtime import ROOM
            import re
            expected={'schema','room','command_sha256'}
            if parsed.path.endswith('armory-read'):expected|={'transport_request_id','reply_message_id'}
            if (not isinstance(data,dict)or set(data)!=expected or data['schema']!='chief.gui-armory-read.v1'
                    or data['room']!=ROOM or not isinstance(data['command_sha256'],str)
                    or not re.fullmatch('[a-f0-9]{64}',data['command_sha256'])):raise ValueError('Invalid exact Armory lookup')
            from api.coordinator_armory_observed import invoke_existing_command,lookup_existing_result
            if parsed.path.endswith('armory-read'):
                witness=lookup_existing_command(data['transport_request_id'],data['reply_message_id'],data['command_sha256'])
                if witness is None or witness['command']['action']!='armory_read':raise PermissionError('Fresh actual Chief command required')
                result=invoke_existing_command(data['transport_request_id'],data['reply_message_id'],data['command_sha256'])
            else:result=lookup_existing_result(data['command_sha256'])
        elif parsed.path in connect_actions:
            service=_get_runtime().connect_service
            if connect_actions[parsed.path]=='status':
                if data!={}:raise ValueError('Invalid connection status')
                result=service.status()
            else:result=service.request(data)
        elif parsed.path==reconcile_path:
            from .prequeue_reconciliation import append_exact_proof,REQUEST_IDS
            if not isinstance(data,dict) or set(data)!={'request_id'} or data['request_id']not in REQUEST_IDS:raise ValueError('Invalid historical reconciliation')
            runtime=_get_runtime()
            with runtime.lock:
                if runtime.relay is None:raise ValueError('Existing Chief runtime required; nothing started')
                result=append_exact_proof(runtime.relay,data['request_id'])
        elif parsed.path in control_actions:
            from .recovery_control import ControlService
            runtime=_get_runtime()
            with runtime.lock:
                service=getattr(runtime,'control_service',None)
                if service is None:service=runtime.control_service=ControlService(runtime)
                if runtime.relay is not None:runtime.relay.control_service=service
            if control_actions[parsed.path]=='status':
                if data!={}:raise ValueError('Invalid recovery status')
                result=service.status()
            else:result=service.request(data)
        elif parsed.path in call_actions:
            from .native_call import CallService
            runtime=_get_runtime()
            with runtime.lock:
                service=getattr(runtime,'native_call_service',None)
                if service is None:service=runtime.native_call_service=CallService(runtime)
            try:result=service.handle(call_actions[parsed.path],data)
            except RuntimeError as error:
                if call_actions[parsed.path]!='recover':raise
                _reply(handler,{'error':str(error)[:200],'auto_resend':False},409);return True
        else:result=dispatch(_get_runtime(),actions[parsed.path],data,principal=principal,origin=handler.headers.get('Origin',''),csrf_verified=True)
        if clock_probe is not None:
            # Authenticated response-time evidence, separate from unchanged
            # action/source timestamps and exact business payload semantics.
            from .local_runtime import ROOM
            result={**result,'clock_receipt':{'schema':'chief.clock-receipt.v1',
                'nonce':clock_probe,'room':ROOM,'observed_at_ms':int(time.time()*1000)}}
        _reply(handler,result,200)
    except PermissionError:
        if body_unread: handler.close_connection=True
        _reply(handler,{'error':'chief_owner_admission_required','auto_resend':False},403)
    except (ValueError,TypeError,KeyError):
        if body_unread: handler.close_connection=True
        _reply(handler,{'error':'invalid_chief_request','auto_resend':False},400)
    except (OSError,RuntimeError):
        if body_unread: handler.close_connection=True
        _reply(handler,{'error':'chief_local_runtime_unavailable','auto_resend':False},503)
    return True

def lookup_existing_command(transport_request_id,reply_message_id,command_sha256):
    """Private in-process read-only witness. Never starts or reconnects Chief.

    Authenticated service code may preserve this evidence; it still cannot replace
    canonical approval, policy checks, execution receipts or output verification.
    Not registered as a browser-selected actor or arbitrary HTTP mutation route.
    """
    from .lifecycle_command import lookup_command
    import time
    runtime=_runtime
    if runtime is None:return None
    with runtime.lock:
        relay=runtime.relay
        if relay is None:return None
        with relay.lock:
            return lookup_command(relay,transport_request_id,reply_message_id,command_sha256,
                now_ms=time.time_ns()//1000000)


def close_runtime():
    global _runtime
    with _guard:
        if _runtime is not None:
            _runtime.close();_runtime=None
atexit.register(close_runtime)
