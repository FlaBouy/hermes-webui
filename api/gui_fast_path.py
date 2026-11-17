"""Deterministic fast path for finite GUI pane commands.

When the owner's whole message is exactly one finite pane-open command (the same
grammar and the same receiver, ticket and browser safety checks the governed path
uses), dispatch it directly to the bound browser and answer at once, without a
planner or Core round trip. Anything else returns False and takes the normal path.
Never dispatches twice: once a command is sent, this module owns the reply.
"""
import logging,time,uuid

logger=logging.getLogger(__name__)
NAMES={'workspace_open':'The Workspace','resources_open':'Resources','object_controls_open':'Object controls',
       'workspace_comms':'Comms','workspace_content':'The Content Toolbox','workspace_workshop':'The 3D Workshop',
       'workspace_library':'The Library','workspace_whiteboard':'The Whiteboard','sentinel_open':'SENTINEL',
       'rag_open':'RAG','workspace_notes':'Notes','galaxy_filter_open':'The Galaxy filter'}

def match_action(text):
    """Return the single finite action this exact text names, else None."""
    from api.biggy_gui_control import exact_phrase
    text=str(text or '').strip()
    if not text or len(text)>120:return None
    hits=[]
    for action in NAMES:
        if exact_phrase(action,text):hits.append(action)
    return hits[0] if len(hits)==1 else None

def pane_reply(action,state):
    """Spoken sentence for one pane command outcome (Voice native lane)."""
    name=NAMES[action];low=name[0].lower()+name[1:] if name.startswith('The ') else name
    if state=='committed':
        base=name+(' are open.' if action=='object_controls_open' else ' is open.')
        try:  # voice-fix03: same dry tail the governed screen reply adds on a confirmed open.
            import random
            from api.biggy_gui_control import _WIT_OPEN
            return base+' '+random.choice(_WIT_OPEN)
        except Exception:return base
    if state=='not_dispatched':return "The screen link wasn't ready for that. Ask me again."
    if state in {'failed','rejected'}:return "I couldn't open "+low+" just now. Finish or close what's active on screen, then ask again."
    return "I couldn't confirm that "+low+" opened. Nothing else was changed."

def handle_gui_fast(handler,session,body,prompt,*,finish,attachments=None,commands=None,ticket_for=None):
    """True when a reply was sent; False to continue on the normal path."""
    try:
        if not isinstance(body,dict) or getattr(session,'profile',None)!='biggy' or getattr(session,'read_only',False):return False
        if getattr(session,'agent_runtime',None)=='opencode' or attachments:return False
        if body.get('biggy_local_voice') is True or 'workspace_discussion' in body or body.get('text_only') is True:return False
        if getattr(session,'active_stream_id',None) or getattr(session,'pending_user_message',None) or getattr(session,'is_streaming',False):return False
        rid=str(body.get('request_id') or '')
        if not rid or body.get('session_id')!=session.session_id:return False
        action=match_action(prompt)
        if action is None:return False
        if commands is None or ticket_for is None:
            from api.biggy_gui_control import COMMANDS,request_ticket
            commands=commands or COMMANDS;ticket_for=ticket_for or request_ticket
        ticket=ticket_for(session.session_id)
    except Exception:
        logger.exception('gui_fast_path precheck fault; using normal path')
        return False
    name=NAMES[action];started=time.monotonic();state='not_dispatched';reason=None
    if not ticket or ticket[1]!=rid:
        reason='screen_link_not_ready'
        reply="The screen link wasn't ready for that yet. Ask me again."
    else:
        try:result=commands.execute(ticket[0],rid,{'action':action,'request_id':rid})
        except Exception:
            logger.exception('gui_fast_path dispatch fault action=%s request_id=%s',action,rid);result={'state':'outcome_unknown'}
        state=str((result or {}).get('state') or 'outcome_unknown');reason=(result or {}).get('reason')
        if state=='committed':reply=name+(' are open.' if action=='object_controls_open' else ' is open.')
        elif state in {'failed','rejected'}:reply="I couldn't open "+name[0].lower()+name[1:]+" just now. Finish or close what's active on screen, then ask again." if name.startswith('The ') else "I couldn't open "+name+" just now. Finish or close what's active on screen, then ask again."
        else:reply="I couldn't confirm that "+(name[0].lower()+name[1:] if name.startswith('The ') else name)+" opened. Nothing else was changed."
    ms=round((time.monotonic()-started)*1000,1)
    logger.info('gui_fast_path action=%s state=%s reason=%s ms=%s request_id=%s',action,state,reason,ms,rid)
    finish({'reply':reply,'spoken_text':reply,'delivery_state':'completed','backend':'gui_fast_path','model':'',
            'timing':{'request_id':rid,'lane':'gui_fast_path','action':action,'state':state,'dispatch_ms':ms}})
    return True
