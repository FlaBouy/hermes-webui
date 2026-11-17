"""Direct dispatch holds for enrolled Biggy. No public/cloud grant exists yet.

Unknown provenance stays private. A model score or caller-supplied public label
cannot grant transmission. Local review records are never outbound approvals.
"""
import functools
import importlib
import json
from pathlib import Path
import threading
import uuid
from .approval_store import Denied

MESSAGE='Security gate kept this request local. Its outbound destination and complete payload have not been approved.'
_LOCK=threading.Lock()

# Quarantined pending explicit owner approval of an isolated, complete gate.
# Local review/overlay access does not authorize production interception.
PRODUCTION_OUTBOUND_ENABLED = False


def enrolled(bound_profile=None):
    if not PRODUCTION_OUTBOUND_ENABLED:
        return False
    from api import profiles
    try:
        active=profiles.get_active_profile_name()
        profile=bound_profile or active
        if profile!='biggy':return False
        home=profiles.get_active_hermes_home() if active=='biggy' else profiles.get_hermes_home_for_profile('biggy')
        root=Path(home)/'webui-state/security-gate'
        # Do not parse a permissive flag from untrusted request/source content.
        try:root.lstat();return True
        except FileNotFoundError:return False
    except Exception:
        raise Denied('Security gate profile cannot be verified') from None


def _decision(lane):
    # Telemetry failure never changes the hold. Never pass source text or IDs.
    try:
        from .http import _instance
        if _instance is not None:
            job='outbound-'+uuid.uuid4().hex
            _instance.monitor.emit(_instance.token,job=job,phase='scanning',boundary=lane)
            _instance.monitor.emit(_instance.token,job=job,phase='blocked',reason='local_only',boundary=lane)
    except Exception:pass


def held_result(lane,correlation_id=None):
    _decision(lane)
    return {'handled':True,'ok':False,'success':False,'error':'privacy_gate_held','reply':MESSAGE,
            'spoken_text':'','spoken_reply':'','suppress_speech':True,'citations':[],
            'correlation_id':correlation_id,'external_export':False,'held_locally':True}


def require_outbound(lane):
    if lane not in {'native','core','web','model'}:raise Denied('Unknown outbound boundary')
    if enrolled('biggy' if lane in {'native','core'} else None):
        _decision(lane)
        raise Denied(MESSAGE)


def require_local_model(base_url):
    if not enrolled():return
    # This qualifies the existing loopback LM Studio transport, not arbitrary
    # LAN hosts, proxy URLs, credentials in URLs, redirects or remote fallbacks.
    if base_url not in {'http://127.0.0.1:1234/v1','http://localhost:1234/v1'}:
        require_outbound('model')


def install_web_guard(module=None):
    if not enrolled():return
    # Registry handlers resolve these module globals at dispatch time. Wrapping
    # happens before provider selection, query logging, cache or rescue paths.
    with _LOCK:
        module=module or importlib.import_module('tools.web_tools')
        if getattr(module.web_search_tool,'_biggy_gate_wrapped',False):return
        search=module.web_search_tool;extract=module.web_extract_tool
        @functools.wraps(search)
        def guarded_search(*args,**kwargs):
            if enrolled():return json.dumps(held_result('web'))
            return search(*args,**kwargs)
        @functools.wraps(extract)
        async def guarded_extract(*args,**kwargs):
            if enrolled():return json.dumps(held_result('web'))
            return await extract(*args,**kwargs)
        guarded_search._biggy_gate_wrapped=True
        guarded_extract._biggy_gate_wrapped=True
        module.web_search_tool=guarded_search;module.web_extract_tool=guarded_extract


def install_model_guards(module=None):
    """Guard the installed main-loop dispatchers on every retry/fallback."""
    if not enrolled():return
    with _LOCK:
        module=module or importlib.import_module('agent.chat_completion_helpers')
        for name in ('_dispatch_nonstreaming_api_request','interruptible_streaming_api_call','handle_max_iterations'):
            original=getattr(module,name)
            if getattr(original,'_biggy_gate_wrapped',False):continue
            def wrap(fn):
                @functools.wraps(fn)
                def guarded(agent,*args,**kwargs):
                    if enrolled():
                        if getattr(agent,'api_mode',None)!='chat_completions' or getattr(agent,'provider',None) in {'moa','bedrock','anthropic','openai-codex'}:require_outbound('model')
                        require_local_model(str(getattr(agent,'base_url','')))
                    return fn(agent,*args,**kwargs)
                guarded._biggy_gate_wrapped=True
                return guarded
            setattr(module,name,wrap(original))
