"""Pinned loopback-only SDK clients for enrolled Biggy, including auxiliary work."""
import functools
import importlib
import threading
from .approval_store import Denied

BASE='http://127.0.0.1:1234/v1'
_LOCK=threading.Lock()


def client():
    import httpx
    from openai import OpenAI
    def check(request):
        url=request.url
        if url.scheme!='http' or url.host!='127.0.0.1' or url.port!=1234 or url.path not in {'/v1/chat/completions','/v1/models'} or url.query or url.userinfo:raise Denied('Local inference transport changed; external transmission held')
    transport=httpx.Client(trust_env=False,follow_redirects=False,timeout=45,event_hooks={'request':[check]})
    return OpenAI(api_key='local-only',base_url=BASE,http_client=transport,max_retries=0)


def install(runtime_helpers=None,auxiliary=None):
    from .outbound import enrolled,require_local_model
    if not enrolled():return
    runtime_helpers=runtime_helpers or importlib.import_module('agent.agent_runtime_helpers')
    auxiliary=auxiliary or importlib.import_module('agent.auxiliary_client')
    with _LOCK:
        if not getattr(runtime_helpers.create_openai_client,'_biggy_gate_wrapped',False):
            original=runtime_helpers.create_openai_client
            @functools.wraps(original)
            def primary(agent,client_kwargs,**kw):
                if not enrolled():return original(agent,client_kwargs,**kw)
                require_local_model(str(client_kwargs.get('base_url',getattr(agent,'base_url',''))))
                if getattr(agent,'api_mode',None)!='chat_completions':raise Denied('Unreviewed inference mode remains held')
                return client()
            primary._biggy_gate_wrapped=True;runtime_helpers.create_openai_client=primary
        # Wrap the public entry BEFORE relay decorators and provider/fallback
        # selection. No auxiliary auto chain receives conversation data.
        if not getattr(auxiliary.call_llm,'_biggy_gate_wrapped',False):
            original_sync=auxiliary.call_llm;original_async=auxiliary.async_call_llm
            @functools.wraps(original_sync)
            def local_aux(*args,**kw):
                if not enrolled():return original_sync(*args,**kw)
                messages=kw.get('messages')
                if not isinstance(messages,list):raise Denied('Complete local auxiliary input required')
                import json
                if len(json.dumps(messages,ensure_ascii=False).encode())>12288:raise Denied('Auxiliary context exceeds the pinned local budget')
                from .local_reply import MODEL
                owned=client()
                params={'model':MODEL,'messages':messages,'max_tokens':min(1024,kw.get('max_tokens') or 1024),'temperature':0,'stream':bool(kw.get('stream')),'extra_body':{'chat_template_kwargs':{'enable_thinking':False}}}
                # Tools/extra_body/headers/provider credentials never cross this
                # side-task lane. It produces text, not action permission.
                info=kw.get('route_info')
                if isinstance(info,dict):info.update(provider='lmstudio-local',model=MODEL,base_url=BASE)
                try:result=owned.chat.completions.create(**params)
                except BaseException:owned.close();raise
                if params['stream']:
                    def stream():
                        try:yield from result
                        finally:owned.close()
                    return stream()
                owned.close();return result
            @functools.wraps(original_async)
            async def local_aux_async(*args,**kw):
                if not enrolled():return await original_async(*args,**kw)
                import asyncio
                if kw.get('stream'):raise Denied('Streaming auxiliary work requires the qualified local sync lane')
                return await asyncio.to_thread(local_aux,*args,**kw)
            local_aux._biggy_gate_wrapped=True;local_aux_async._biggy_gate_wrapped=True
            auxiliary.call_llm=local_aux;auxiliary.async_call_llm=local_aux_async
            # Previously imported aliases still resolve these module globals.
            auxiliary._call_llm_impl=local_aux;auxiliary._async_call_llm_impl=local_aux_async
