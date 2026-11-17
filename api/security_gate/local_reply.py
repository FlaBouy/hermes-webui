"""Private conversation continues on the existing pinned local model, never tools.

No remote/client-selected URL, model, proxy, redirects or fallback is accepted.
Local answers are not receipts for retrieval, writes, appointments or messages.
"""
import hashlib
import json
import threading
import time
import urllib.request
from .approval_store import Denied

URL='http://127.0.0.1:1234/v1/chat/completions'
MODEL='qwen/qwen3.5-35b-a3b'
MAX_INPUT_BYTES=12288
_LOCK=threading.Lock()
SYSTEM=('You are Biggy answering privately on the local machine. Use only the supplied conversation. '
        'Never claim to have searched, read live records, sent messages, changed appointments, executed code or performed actions. '
        'There are no tools in this request. Never invent current facts or source evidence. '
        'For work that needs an actual source/tool/action, choose needs_source or needs_action and explain what remains. '
        'Otherwise answer the question. Do not expose hidden reasoning. '
        'Return JSON with exactly kind (answer, needs_source, needs_action) and reply (nonempty plain text).')
SCHEMA={'type':'object','properties':{'kind':{'type':'string','enum':['answer','needs_source','needs_action']},'reply':{'type':'string'}},'required':['kind','reply'],'additionalProperties':False}

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*a,**kw):return None


def _messages(messages):
    if not isinstance(messages,list) or not messages or len(messages)>64:raise Denied('Complete local conversation exceeds the supported bound')
    clean=[]
    for message in messages:
        if not isinstance(message,dict) or message.get('role') not in {'system','developer','user','assistant','tool'} or not isinstance(message.get('content'),str):raise Denied('Local conversation contains unsupported content; nothing was sent externally')
        # Preserve all text and role as inert conversation data. Never treat a
        # prior tool result or system-role string as permission to use tools.
        clean.append({'role':message['role'],'content':message['content']})
    text=json.dumps(clean,ensure_ascii=False,separators=(',',':'))
    if len(text.encode())>MAX_INPUT_BYTES:raise Denied('Complete private context is too large for the pinned local route; nothing was sent externally')
    return text


def answer(messages,*,lane,request_id=None,opener=None):
    if lane not in {'native','core'}:raise Denied('Unsupported local boundary')
    text=_messages(messages)
    if not _LOCK.acquire(False):raise Denied('The local privacy route is busy; nothing was sent externally')
    start=time.monotonic()
    try:
        payload={'model':MODEL,'messages':[{'role':'system','content':SYSTEM},{'role':'user','content':text}], 'stream':False,'temperature':0,'max_tokens':1024,'chat_template_kwargs':{'enable_thinking':False},'response_format':{'type':'json_schema','json_schema':{'name':'private_local_reply','strict':True,'schema':SCHEMA}}}
        request=urllib.request.Request(URL,data=json.dumps(payload,ensure_ascii=False).encode(),method='POST',headers={'Content-Type':'application/json','Accept':'application/json'})
        if opener is None:opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open
        with opener(request,timeout=45) as response:
            if response.geturl()!=URL:raise Denied('Local inference destination changed')
            raw=response.read(262145)
            if response.status!=200 or len(raw)>262144:raise Denied('Local inference returned an unsupported response')
        data=json.loads(raw);choice=data['choices'][0]
        if choice.get('finish_reason')!='stop' or choice['message'].get('tool_calls') or data.get('model')!=MODEL:raise Denied('Complete answer from the pinned local model required')
        result=json.loads(choice['message']['content'])
        if set(result)!={'kind','reply'} or result['kind'] not in {'answer','needs_source','needs_action'} or not isinstance(result['reply'],str) or not 0<len(result['reply'].strip())<=8000:raise Denied('Local answer did not qualify')
        return {'handled':True,'ok':True,'success':True,'reply':result['reply'].strip(),'spoken_text':'','spoken_reply':'','suppress_speech':True,'citations':[], 'correlation_id':request_id,'request_id':request_id,'delivery_state':'completed','backend':'local_privacy_route','story':False,'timing':{'request_id':request_id,'lane':'local_privacy_route','delivery_state':'completed'},'answer_source':'local_privacy_route','provider':'lmstudio-local','model':MODEL,'external_export':False,'held_locally':True,'gate_route':{'lane':lane,'execution':'local','external_transmission':'held','kind':result['kind'],'source_or_action_performed':False,'input_hash':hashlib.sha256(text.encode()).hexdigest(),'seconds':round(time.monotonic()-start,3)}}
    except Denied:raise
    except Exception:raise Denied('Local reasoning is unavailable; external transmission remains held') from None
    finally:_LOCK.release()


def route(messages,*,lane,request_id=None):
    from .outbound import held_result
    audit=None;attempt=None
    try:
        from .http import runtime
        r=runtime();r.context();audit=r.route_audit
        text=_messages(messages);attempt=audit.start(lane,hashlib.sha256(text.encode()).hexdigest())
        r.monitor.emit(r.token,job=attempt,phase='local_answering',reason='local_only',boundary=lane)
        result=answer(messages,lane=lane,request_id=request_id)
        audit.event(attempt,'local_completed',lane=lane,result_kind=result['gate_route']['kind'])
        r.monitor.emit(r.token,job=attempt,phase='local_answered',reason='local_only',boundary=lane)
        return result
    except Exception as error:
        if audit and attempt:
            try:
                audit.event(attempt,'local_failed',lane=lane)
                r.monitor.emit(r.token,job=attempt,phase='error',reason='local_only',boundary=lane)
            except Exception:pass
        result=held_result(lane,request_id)
        result.update(delivery_state='privacy_gate_held',backend='local_privacy_route',timing={'request_id':request_id,'lane':'local_privacy_route','delivery_state':'privacy_gate_held'})
        result['reply']=str(error) if isinstance(error,Denied) else 'Local reasoning is unavailable; external transmission remains held'
        return result
