"""Owner-requested, two-turn coordinator trial. Local routing never dispatches.

The existing native/Core path remains the single execution owner. This measures
whether a local router is ready sooner without duplicating reads or owner audio.
"""
import concurrent.futures
import json
from pathlib import Path
import threading
import time
import urllib.request

PREFIX='[GPT Codex coordinator] [parallel trial]'
SID='2b2f43a33884'
_lock=threading.Lock()
_used=0
_pool=concurrent.futures.ThreadPoolExecutor(max_workers=2,thread_name_prefix='pa-route-trial')

def eligible(session,message):
    global _used
    if getattr(session,'session_id','')!=SID or not message.startswith(PREFIX):return False
    with _lock:
        if _used>=2:return False
        _used+=1
    return True

def route_local(message,context,*,model="qwen/qwen3.5-9b"):
    schema={'type':'object','additionalProperties':False,'properties':{
        'lane':{'type':'string','enum':['travel','conversation','needs_reasoning','action_review']},
        'tools':{'type':'array','items':{'type':'string','enum':['maps','lodging','research','calendar_read']}},
        'followup':{'type':'boolean'},'needs_clarification':{'type':'boolean'},
        'destination':{'type':'string'},'guests':{'type':['integer','null']},
        'arrival':{'type':'string'},'nights':{'type':['integer','null']}},
        'required':['lane','tools','followup','needs_clarification','destination','guests','arrival','nights']}
    payload={'model':model,'temperature':0,'max_tokens':240,
        'reasoning_effort':'none','chat_template_kwargs':{'enable_thinking':False},
        'response_format':{'type':'json_schema','json_schema':{'name':'pa_route_trial','strict':True,'schema':schema}},
        'messages':[{'role':'system','content':'You route requests for a personal assistant. Use supplied retained context for follow-ups. Today is October 17, 2026. Return a routing candidate only; never execute or claim results. Unknown slots are empty or null. A read-only map and hotel search uses travel with maps, lodging and research. A comparison follow-up uses travel and research. Booking or other writes require action_review; do not treat finding hotels as booking.'},
                    {'role':'user','content':json.dumps({'request':message.removeprefix(PREFIX).strip(),'retained_context':context})}]}
    start=time.monotonic()
    req=urllib.request.Request('http://127.0.0.1:1234/v1/chat/completions',data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(req,timeout=4) as response:raw=json.load(response)
        result=json.loads(raw['choices'][0]['message']['content'])
        if set(result)!=set(schema['required']):raise ValueError('router fields invalid')
        if result['lane'] not in schema['properties']['lane']['enum']:raise ValueError('router lane invalid')
        if not isinstance(result['tools'],list) or any(t not in ['maps','lodging','research','calendar_read'] for t in result['tools']):raise ValueError('router tool invalid')
        return {'ok':True,'seconds':round(time.monotonic()-start,3),'candidate':result,'execution_authority':False}
    except Exception as exc:return {'ok':False,'seconds':round(time.monotonic()-start,3),'error':type(exc).__name__,'execution_authority':False}

def run(message,context,native):
    start=time.monotonic()
    local=_pool.submit(route_local,message,context)
    result=native()
    native_seconds=round(time.monotonic()-start,3)
    try:local_result=local.result(timeout=0)
    except concurrent.futures.TimeoutError:local_result={'ok':False,'error':'not_ready_at_native_completion','execution_authority':False}
    metrics={'local':local_result,'native_gate_seconds':native_seconds,'single_dispatch_owner':'existing_native_pa_core','early_tool_dispatch':False,'end_to_end_gain_proven':False}
    result=dict(result);result['parallel_route_trial']=metrics
    from api.config import STATE_DIR
    folder=STATE_DIR/'parallel-route-trial';folder.mkdir(mode=0o700,exist_ok=True)
    path=folder/(str(time.time_ns())+'.json');path.write_text(json.dumps(metrics));path.chmod(0o600)
    return result
