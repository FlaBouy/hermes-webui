"""Watch-scoped recovery: existing identity/lease, explicit exact-turn stop, no reset/replay."""
import re

def observe(target, session, native):
    if session.session_id != target.conversation or session.profile != target.profile:
        raise ValueError('conversation identity changed')
    active = getattr(session, 'active_stream_id', None)
    held = bool(native.get('held'))
    recovery_stream = native.get('stream_id') if held else None
    if active and recovery_stream and active != recovery_stream:
        return {'state':'unknown','can_stop':False,'can_recover':False,'stream_id':None,
                'reason':'Conflicting runtime identity; no action taken'}
    stream = active or recovery_stream
    if native.get('voice_busy') and not active:
        return {'state':'voice-in-use','can_stop':False,'can_recover':False,'stream_id':None,'conversation':target.conversation,'reason':'Another voice channel owns this conversation; its existing Stop control retains ownership'}
    if stream and not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', stream):
        raise ValueError('invalid runtime identity')
    return {'state':'working' if active else 'unresolved' if held else 'idle',
            'can_stop':bool(active), 'can_recover':held and not active,
            'stream_id':stream,'conversation':target.conversation,
            'reason':'Conversation is working or waiting for input' if active else
                     'Previous work requires recovery' if held else 'Ready for a new turn'}

def apply(target, expected_stream, *, load_session, native_status, cancel, reconcile):
    # Caller holds the existing per-session lock. Never cancel a new turn that
    # started since the watch displayed its confirmation.
    session=load_session(); native=native_status()
    state=observe(target,session,native)
    if not expected_stream or state['stream_id'] != expected_stream:
        return {**state,'action_applied':False,'reason':'Conversation changed; review current status before stopping'}
    if state['can_stop']:
        cancel(expected_stream)
    if native.get('held'):
        reconcile()  # stop=False; existing Stop already owns native interruption.
    state=observe(target,load_session(),native_status())
    return {**state,'action_applied':True}
