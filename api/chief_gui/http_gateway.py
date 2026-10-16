"""Staged WebUI handler. No process, browser or listener starts on import."""
import atexit
import json
import threading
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
        return _runtime

def _reply(handler,value,status):
    body=json.dumps(value,separators=(',',':')).encode()
    handler.send_response(status)
    handler.send_header('Content-Type','application/json')
    handler.send_header('Cache-Control','no-store')
    handler.send_header('Content-Length',str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)

def handle_http(handler, parsed, method):
    call_actions={f'/api/chief-gui/call/{name}':name for name in ('request','wake','status','return','end')}
    actions={'/api/chief-gui/ensure':'ensure','/api/chief-gui/read':'read','/api/chief-gui/submit':'submit'}
    control_actions={'/api/chief-gui/recovery/request':'request','/api/chief-gui/recovery/status':'status'}
    reconcile_path='/api/chief-gui/reconcile-prequeue'
    if parsed.path != reconcile_path and parsed.path not in actions and parsed.path not in call_actions and parsed.path not in control_actions:return False
    if method!='POST':
        _reply(handler,{'error':'method_not_allowed','auto_resend':False},405);return True
    try:
        principal=owner_context(handler)
        length=int(handler.headers.get('Content-Length','0'))
        if not 0<length<=32768:raise ValueError('body_size')
        data=json.loads(handler.rfile.read(length))
        if parsed.path==reconcile_path:
            from .prequeue_reconciliation import append_exact_proof,REQUEST_ID
            if data!={'request_id':REQUEST_ID}:raise ValueError('Invalid historical reconciliation')
            runtime=_get_runtime()
            with runtime.lock:
                if runtime.relay is None:raise ValueError('Existing Chief runtime required; nothing started')
                result=append_exact_proof(runtime.relay,REQUEST_ID)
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
            result=service.handle(call_actions[parsed.path],data)
        else:result=dispatch(_get_runtime(),actions[parsed.path],data,principal=principal,origin=handler.headers.get('Origin',''),csrf_verified=True)
        _reply(handler,result,200)
    except PermissionError:
        _reply(handler,{'error':'chief_owner_admission_required','auto_resend':False},403)
    except (ValueError,TypeError,KeyError):
        _reply(handler,{'error':'invalid_chief_request','auto_resend':False},400)
    except (OSError,RuntimeError):
        _reply(handler,{'error':'chief_local_runtime_unavailable','auto_resend':False},503)
    return True

def close_runtime():
    global _runtime
    with _guard:
        if _runtime is not None:
            _runtime.close();_runtime=None
atexit.register(close_runtime)
