"""Execute the connected GPT session's validated tool choice, without replanning.

The authenticated PA keeps source access, tools, evidence and final-answer checks.
No classifier, second model planner, or retry after dispatch.
"""
import json,time,os,hashlib
from pathlib import Path

def try_turn(session,message,request_id):
    if getattr(session,'profile',None)!='biggy':return None
    from api.biggy_realtime import is_handoff
    if not request_id or not is_handoff(session.session_id,request_id):return None
    from api.workspace_discussion import WORKSPACE_TURN_ATTR
    if getattr(session,WORKSPACE_TURN_ATTR,None) is not None:return None
    from api.governed_presentation import session_native_planning
    if session_native_planning(session):return None
    from api.biggy_realtime import OWNER
    with OWNER.lock:
        plan=(OWNER.handoff_origins.get((session.session_id,request_id)) or {}).get('read_plan')
    if plan is None:return None
    started=time.monotonic()
    from api.config import STATE_DIR
    root=Path(STATE_DIR)/'realtime-tool-reads';root.mkdir(mode=0o700,parents=True,exist_ok=True)
    receipt=root/(hashlib.sha256((session.session_id+':'+request_id).encode()).hexdigest()+'.json')
    try:
        fd=os.open(receipt,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    except FileExistsError:
        return {'status':'routing_error','routed':{'delivery_state':'delivery_uncertain','error':'This read was already reserved; nothing was resent.'}}
    with os.fdopen(fd,'w') as stream:
        json.dump({'session_id':session.session_id,'request_id':request_id,'state':'reserved_uncertain','input_hash':hashlib.sha256(message.encode()).hexdigest()},stream)
        stream.flush();os.fsync(stream.fileno())
    from api.argus_route import try_argus_pa_core
    # handoff() already owns the durable SID/RID reservation. This call is the
    # sole execution attempt; an uncertain PA result must never fall through.
    try:
        result=try_argus_pa_core(message,session_id=session.session_id,correlation_id='read-'+request_id,realtime_read_plan=plan)
    except Exception:
        result={'ok':False,'error':'Read did not complete; nothing was resent.'}
    ok=result.get('ok') is True
    actor=plan.get('responding_assistant','biggy')
    routed={**result,'reply':result.get('spoken_text') or result.get('reply') or '',
      'backend':'pa_realtime_tool_execution','delivery_state':'completed' if ok else 'delivery_uncertain',
      'voice_personality':actor,'assistant_identity':actor,
      'timing':{'request_id':request_id,'lane':'realtime_selected_read','planning_passes_after_realtime':0,'final_text_ms':round((time.monotonic()-started)*1000,2),'correlation_id':'read-'+request_id}}
    if not ok:routed['error']=result.get('error') or result.get('reply') or 'Read did not return a verified answer; nothing was resent.'
    # Original reservation remains a replay tombstone even if publication fails.
    try:
        with receipt.open('w') as stream:
            json.dump({'session_id':session.session_id,'request_id':request_id,'state':'completed' if ok else 'uncertain','timing':routed['timing'],'citations':routed.get('citations',[])},stream)
            stream.flush();os.fsync(stream.fileno())
    except OSError:pass
    return {'status':'completed' if ok else 'routing_error','routed':routed}
