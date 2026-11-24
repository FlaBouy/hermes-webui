"""Phantom phone capabilities for local callers (VoiceModule's voice route). Loopback only.

One catalog of what Biggy can do on Rick's phone, and one bounded way to run it. Each entry maps to the same
governed code the GUI lane already uses (pa_phone_look, pa_phone_agent), so the protections are the same:
tapping stays LOCKED unless the owner unlock file exists (pa_phone_look.TAP_UNLOCK); nothing here types text,
enters a PIN, unlocks the phone, places a call or sends a message. Screen text is summarised by the local model
on this Mac (pa_phone_look.answer, loopback LM Studio).

GET  /api/biggy/pa/phone-use   the catalog: built-in capabilities, whether tap is unlocked, what is not installed
POST /api/biggy/pa/phone-use   {"capability": "<name>", "query": "<text>"} -> {"ok", "say", "capability", ...}

Extension point (not built yet): custom Phantom functions and phone faces built/installed from the Phantom GUI pane
will be added here as catalog entries with source "phantom", loaded from an owner-approved manifest. They join this
same catalog and this same runner, so the voice route and the pane see one list and every function keeps its own
owner lock. Nothing a caller sends can add an entry.
"""
import json
import threading

SCHEMA = 'biggy.phantom.capabilities.v1'

# name -> governed action. needs_query: the capability needs a target (an app name, a label).
BUILTIN = {
    'read':      {'action': 'phone_read',   'needs_query': False, 'owner_locked': False,
                  'summary': 'Read what the phone screen shows and answer a question about it.'},
    'scroll':    {'action': 'phone_scroll', 'needs_query': False, 'owner_locked': False,
                  'summary': 'Scroll the open app (down by default; up, left or right when asked).'},
    'find':      {'action': 'phone_find',   'needs_query': True,  'owner_locked': False,
                  'summary': 'Scroll until a named item is visible on the phone screen.'},
    'tap':       {'action': 'phone_tap',    'needs_query': True,  'owner_locked': True,
                  'summary': 'Tap an item on the phone screen by its label. Owner-locked.'},
    'open_app':  {'action': 'phone_app',    'needs_query': True,  'owner_locked': False,
                  'summary': 'Open an app on the phone by name.'},
    'close_app': {'action': 'phone_close',  'needs_query': False, 'owner_locked': False,
                  'summary': 'Close an app on the phone itself: the one named, or the one in front.'},
    # Rick 2026-11-21 10:49: "go to home screen" was refused. The phone's own keys, reversible like the rest.
    'home':      {'action': 'phone_key',    'needs_query': False, 'owner_locked': False,
                  'summary': 'Press Home on the phone.'},
    'back':      {'action': 'phone_key',    'needs_query': False, 'owner_locked': False,
                  'summary': 'Press Back on the phone.'},
    'recents':   {'action': 'phone_key',    'needs_query': False, 'owner_locked': False,
                  'summary': 'Show recent apps on the phone.'},
}
NOT_INSTALLED = ('pin_entry', 'phone_unlock', 'text_typing', 'calls', 'sms')

_lock = threading.Lock()   # one phone action at a time


def catalog() -> dict:
    from api import pa_phone_look
    unlocked = pa_phone_look.tap_unlocked()
    rows = [{'name': name, 'summary': row['summary'], 'needs_query': row['needs_query'],
             'owner_locked': row['owner_locked'], 'locked_now': bool(row['owner_locked'] and not unlocked),
             'source': 'builtin'} for name, row in BUILTIN.items()]
    return {'schema': SCHEMA, 'capabilities': rows, 'not_installed': list(NOT_INSTALLED)}


def _refused(action: str, query: str, code: str) -> str:
    from api.biggy_gui_control import _screen_reply_plain
    return _screen_reply_plain({'action': action, 'query': query}, 'rejected', False, code)


def run(capability: str, query: str = '', *, visual_managed=False) -> dict:
    """Run one catalog capability. Never raises for an ordinary phone refusal: the answer carries a sentence."""
    row = BUILTIN.get(str(capability or ''))
    if row is None:
        return {'ok': False, 'code': 'capability_unknown', 'capability': str(capability)[:40],
                'say': "That isn't something I can do on the phone."}
    query = ' '.join(str(query or '').split())[:200]
    action = row['action']
    if row['needs_query'] and not query:
        return {'ok': False, 'code': 'target_required', 'capability': capability,
                'say': 'Tell me which one.' if capability != 'open_app' else 'Tell me which app to open.'}
    from api import pa_phone_agent, pa_phone_look
    if not _lock.acquire(timeout=20):
        return {'ok': False, 'code': 'phone_busy', 'capability': capability,
                'say': 'The phone is busy with another request. Ask me again in a moment.'}
    visual_token = pa_phone_agent.VISUAL_MANAGED.set(visual_managed is True and capability == 'open_app')
    try:
        if action in pa_phone_look.ACTIONS:
            looked = pa_phone_look.run(action, query)
            say = pa_phone_look.reply(action, query, looked)
            if action == 'phone_read' and isinstance(looked.get('property_read'), dict):
                evidence = looked['property_read']
                return {'ok': bool(evidence.get('ok')), 'capability': capability, 'say': say, 'property_read': evidence,
                        **({'code': evidence.get('code')} if evidence.get('code') else {})}
        elif action == 'phone_app':
            opened = pa_phone_agent.open_app(query)
            if not opened.get('ok'):
                code = 'phone_app_ambiguous' if opened.get('candidates') else 'phone_app_not_found'
                return {'ok': False, 'code': code, 'capability': capability, 'say': _refused(action, query, code)}
            say = str(opened.get('opened') or query) + ' is open on your phone.'
        elif action == 'phone_key':
            pa_phone_agent.act(capability)          # home / back / recents; act() checks Stop and captions it
            say = {'home': 'The phone is on its home screen.', 'back': 'Pressed Back on the phone.',
                   'recents': 'Recent apps are showing on the phone.'}[capability]
        else:   # phone_close
            closed = pa_phone_look.close_app(query)
            say = (str(closed.get('closed') or '') or 'That app') + ' is closed on your phone.'
        return {'ok': True, 'capability': capability, 'say': say, **({'device':opened.get('device','')} if action == 'phone_app' else {})}
    except pa_phone_look.TapLocked:
        code = 'phone_tap_locked'
    except pa_phone_agent.PhoneStopped:
        code = 'phone_stopped'
    except LookupError as exc:
        reason = str(exc)
        code = reason if reason in ('phone_app_ambiguous', 'phone_app_not_found', 'phone_no_app_to_close') else \
            ('phone_no_app_to_close' if action == 'phone_close' else 'phone_label_not_found')
    except PermissionError:
        code = 'phone_locked'
    except Exception:
        code = 'phone_not_connected'
    finally:
        pa_phone_agent.VISUAL_MANAGED.reset(visual_token)
        _lock.release()
    if code == 'phone_stopped':
        return {'ok': False, 'code': code, 'capability': capability,
                'say': "You stopped me on the phone. Press Resume in the Phantom pane and I'll carry on."}
    return {'ok': False, 'code': code, 'capability': capability, 'say': _refused(action, query, code)}


def handle(handler, parsed, post=False):
    from api.helpers import j
    from api.auth import _is_loopback
    address = getattr(handler, 'client_address', None) or ('',)
    if not _is_loopback(str(address[0])):
        return j(handler, {'error': 'local callers only'}, status=403)
    if not post:
        return j(handler, catalog())
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        if not 0 < length <= 2048:
            raise ValueError('size')
        body = json.loads(handler.rfile.read(length))
        if not isinstance(body, dict):
            raise ValueError('shape')
    except (ValueError, TypeError):
        return j(handler, {'error': 'bad request'}, status=400)
    return j(handler, run(body.get('capability'), body.get('query') or '', visual_managed=body.get('visual_managed') is True))
