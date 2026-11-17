"""Native OpenCode adapter for the existing ARGUS travel handoff and models."""
from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
import json
import os
import re
from pathlib import Path
import time
from zoneinfo import ZoneInfo


def _receipt(stream_id):
    from api.config import STATE_DIR
    return Path(STATE_DIR) / 'opencode-argus' / (hashlib.sha256(stream_id.encode()).hexdigest() + '.json')


def model_summary(result):
    """Keep geometry and display payloads in the receipt, outside model context."""
    model = result.get('map_view_model') or {}
    route = model.get('route') or {}
    trip = result.get('trip_plan_view_model') or {}
    categories = []
    for category in trip.get('categories') or []:
        options = category.get('options') or []
        categories.append({'category': category.get('category'), 'available': category.get('available'),
                           'option_count': len(options),
                           'names': [option.get('name') or option.get('title') for option in options],
                           'notice': category.get('notice')})
    calendar = result.get('calendar_evidence') or {}
    return {'source': 'existing_argus_bridge', 'ok': result.get('ok'), 'state': result.get('state'),
            'correlation_id': result.get('correlation_id'),
            'route': {'available': model.get('available', False),
                      'origin': (model.get('origin') or {}).get('label'),
                      'destination': (model.get('destination') or {}).get('label'),
                      'distance_m': route.get('distance_m'), 'duration_min': route.get('duration_min')},
            'categories': categories,
            'calendar': {key: calendar.get(key) for key in
                         ('ok', 'outcome', 'window', 'event_count', 'busy_event_count', 'coverage', 'spoken', 'error')},
            'citations': result.get('citations') or [],
            'summary': source_summary(result),
            'presentation': 'Full source models are retained and rendered in Travel. Use this summary directly; do not delegate parsing or repeat the lookup.'}


def silent_request(objective):
    return bool(re.search(r"\b(?:no|without)\s+(?:voice|audio|speech|tts)\b|\bsilent\s+(?:test|verification)\b", str(objective), re.I))


def _owner_turn_bound(stream_id):
    from api.opencode_nats_bridge import current_owner_binding
    return current_owner_binding(stream_id, capability='argus_travel_read') is not None


def acknowledge_travel(prompt, stream_id, emit):
    from api.argus_route import is_argus_command, ack_spoken_text, austin_voice_id
    if not _owner_turn_bound(stream_id) or not is_argus_command(prompt) or not re.search(r"\b(?:map|route|trip|travel|game)\b", prompt, re.I):
        return None
    corr = 'opencode-argus-' + stream_id
    text = ack_spoken_text()
    emit('interim_assistant', {'text': text, 'correlation_id': corr})
    speech = {'queued': False, 'reason': 'owner_requested_silence'}
    if not silent_request(prompt):
        try:
            from api.biggy_realtime import OWNER
            from api.voice_managed_authority import queue_native_speech
            speech = queue_native_speech(OWNER,stream_id=stream_id,purpose='ack',text=text,voice_id=austin_voice_id(),on_failure=lambda:emit('interim_assistant', {'text':'Audio acknowledgment unavailable; the request is still working.','correlation_id':corr}))
        except Exception:
            speech = {'queued': False, 'reason': 'ack_dispatch_failed'}
            emit('interim_assistant', {'text':'Audio acknowledgment unavailable; the request is still working.', 'correlation_id':corr})
    return {'role':'assistant', 'content':text, 'timestamp':time.time(),
            'assistant_identity':'biggy', 'argus_ack':True, '_correlation_id':corr,
            'suppress_speech':True, 'tts_ack':speech}


def _calendar_date_label(value):
    return value.strftime('%A, %B') + f' {value.day}, {value.year}'


def calendar_window_label(window):
    """Display exact aware bounds in Central time; never change evidence."""
    if not isinstance(window, dict):
        return None
    try:
        start = datetime.fromisoformat(str(window.get('time_min') or window.get('start') or '').replace('Z', '+00:00'))
        end = datetime.fromisoformat(str(window.get('time_max') or window.get('end') or '').replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None or end <= start:
            return None
        zone = ZoneInfo('America/Chicago')
        start, end = start.astimezone(zone), end.astimezone(zone)
    except (ValueError, TypeError, OverflowError):
        return None
    def midnight(value):
        return not (value.hour or value.minute or value.second or value.microsecond)
    def clock(value):
        text = str(value.hour % 12 or 12)
        if value.minute or value.second or value.microsecond:
            text += f':{value.minute:02}'
        if value.second or value.microsecond:
            text += f':{value.second:02}'
        if value.microsecond:
            text += '.' + f'{value.microsecond:06}'.rstrip('0')
        return text + (' AM' if value.hour < 12 else ' PM')
    if midnight(start) and midnight(end):
        last = end.date() - timedelta(days=1)  # provider end is exclusive
        if last == start.date():
            return _calendar_date_label(start) + ', all day, Central time'
        return _calendar_date_label(start) + ' through ' + _calendar_date_label(last) + ', whole days, Central time'
    if start.date() == end.date():
        return _calendar_date_label(start) + ', ' + clock(start) + ' to ' + clock(end) + ' Central time'
    return (_calendar_date_label(start) + ' at ' + clock(start) + ' to '
            + _calendar_date_label(end) + ' at ' + clock(end) + ' Central time')


def source_summary(result):
    model = result.get('map_view_model') or {}
    route = model.get('route') or {}
    if not model.get('available') or not route:
        return result.get('reply') or 'ARGUS did not return verified results.'
    origin = (model.get('origin') or {}).get('label') or 'the departure point'
    destination = (model.get('destination') or {}).get('label') or 'the destination'
    text = 'I mapped the route from ' + origin + ' to ' + destination + '.'
    distance, duration = route.get('distance_m'), route.get('duration_min')
    if isinstance(distance, (int, float)) and isinstance(duration, (int, float)):
        text += f' About {distance / 1609.344:.1f} miles / {duration:.1f} minutes.'
    categories = (result.get('trip_plan_view_model') or {}).get('categories') or []
    listings = [f"{len(category.get('options') or [])} {category.get('category')}" for category in categories
                if category.get('available') and category.get('options')]
    event = ((result.get('route_contract') or {}).get('calendar_window') or {}).get('expression')
    if event and event.startswith('matched Auburn '):
        event_match = re.fullmatch(r'matched (Auburn .+ game): (\d{4}-\d{2}-\d{2})', event)
        if event_match:
            try:
                event_date = _calendar_date_label(datetime.fromisoformat(event_match[2]))
                text += ' Event: ' + event_match[1] + ' on ' + event_date + '.'
            except ValueError:
                pass
    if listings:
        text += ' Travel has public listings: ' + ', '.join(listings) + '. Availability, rates, reservations and booking status are not verified.'
    calendar = result.get('calendar_evidence') or {}
    if calendar.get('spoken'):
        window = calendar.get('window') or {}
        if window:
            label = calendar_window_label(window)
            text += (' Calendar checked: ' + label + '.') if label else ' Calendar window could not be formatted in Central time.'
        text += ' ' + calendar['spoken']
    return text


def travel_read(native_id, secret, handler):
    from api.opencode_nats_bridge import _active_owner
    from api import config
    from api.models import get_session
    from api.opencode_transport import OpenCodeProcess
    _active_owner(native_id, secret, handler, capability='argus_travel_read')
    with config.STREAMS_LOCK:
        matches = [(sid, agent) for sid, agent in config.AGENT_INSTANCES.items()
                   if isinstance(agent, OpenCodeProcess) and agent.native_session_id == native_id]
    if len(matches) != 1:
        raise PermissionError('active Biggy OpenCode conversation required')
    stream_id, agent = matches[0]
    with config._get_session_agent_lock(agent.session_id):
        session = get_session(agent.session_id)
        if session.active_stream_id != stream_id or config.CANCEL_FLAGS[stream_id].is_set():
            raise PermissionError('active owner turn required')
        objective = str(session.pending_user_message or '').strip()
        if not objective:
            raise ValueError('current owner request required')
    # One handoff per owner turn, including after a lost tool response. A native
    # retry reads this receipt; it never replays the underlying PA operation.
    path = _receipt(stream_id)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        try:
            return model_summary(json.loads(path.read_text()))
        except (OSError, ValueError):
            return {'ok': False, 'state': 'unknown', 'reply': 'ARGUS handoff already reserved; nothing was resent.'}
    corr = 'opencode-argus-' + stream_id
    result = {'schema': 'biggy.opencode.argus.v1', 'state': 'unknown', 'ok': False,
              'correlation_id': corr, 'gui_session_id': agent.session_id,
              'native_session_id': native_id, 'silence_requested': silent_request(objective), 'reply': 'ARGUS result is pending or uncertain; nothing was resent.'}
    with os.fdopen(fd, 'w') as file:
        json.dump(result, file)
        file.flush()
        os.fsync(file.fileno())
    from api.argus_route import try_argus_pa_core, try_argus, argus_pa_core_enabled
    from api.routes import _run_argus_with_transport_fallback
    from api.profiles import profile_scope_for_detached_worker
    with profile_scope_for_detached_worker(session.profile, 'OpenCode ARGUS read'):
        routed = _run_argus_with_transport_fallback(
            objective, pa_core_enabled=argus_pa_core_enabled(), biggy_ingress_ts=time.time(),
            correlation_id=corr, session_id=agent.session_id,
            try_pa_core=try_argus_pa_core, try_briefing=try_argus)
    if isinstance(routed, dict):
        result.update(routed)
        result['state'] = 'completed' if routed.get('ok') is True else 'unverified'
    # Retain the exact result for GUI projection; model prose is not a visual payload.
    temp = path.with_suffix('.new')
    temp.write_text(json.dumps(result))
    os.chmod(temp, 0o600)
    os.replace(temp, path)
    return model_summary(result)


def completion_message(stream_id):
    path = _receipt(stream_id)
    if not path.exists():
        return None
    from api.argus_route import argus_voice_id
    result = json.loads(path.read_text())
    text = source_summary(result)
    message = {'role': 'assistant', 'content': text,
               'timestamp': time.time(), 'assistant_identity': 'argus', 'argus_response': True,
               '_correlation_id': result['correlation_id'],
               'suppress_speech': bool(result.get('silence_requested') or result.get('argus_server_owned') or result.get('speech_delivery_unavailable')),
               'ask_argus_hard_bind': True, 'ask_jarvis_hard_bind': True, 'jarvis_response': True,
               'spoken_text': None if result.get('argus_server_owned') else text,
               'spoken_reply': None if result.get('argus_server_owned') else text,
               'server_spoken_text': text if result.get('argus_server_owned') else None,
               'voice_personality': result.get('voice_personality') or 'argus',
               'dialog_speaker': result.get('dialog_speaker') or 'argus',
               'tts_engine': result.get('tts_engine') or 'elevenlabs',
               'tts_voice_id': result.get('tts_voice_id') or argus_voice_id(),
               'tts_voice_profile': result.get('tts_voice_profile') or 'argus_alistar',
               'delivery_state': 'completed' if result.get('ok') is True else 'delivery_uncertain',
               'argus_read_status': result['state']}
    for key in ('argus_server_owned', 'tts_final', 'map_view_model', 'lodging_view_model', 'recommendation_view_model',
                'trip_plan_view_model', 'calendar_evidence', 'route_contract', 'citations'):
        if key in result:
            message[key] = result[key]
    return message


def source_turn_current(session, stream_id, cancel, home_generation):
    if cancel.is_set() or getattr(session, '_home_generation', 0) != home_generation:
        return False
    if session.active_stream_id:
        return session.active_stream_id == stream_id
    messages = session.messages or []
    last = messages[-1] if messages else {}
    return bool(last.get('role') == 'assistant'
                and last.get('_correlation_id') == 'opencode-argus-' + stream_id)


def publish_travel_result(stream_id, emit, still_current):
    """Expose returned evidence before the native model's final paraphrase.

    Native work continues normally. Existing once-per-correlation speech owns
    the final voice; the browser must not synthesize a second default voice.
    """
    path = _receipt(stream_id)
    if not path.exists() or not still_current():
        return False
    result = json.loads(path.read_text())
    if result.get('state') not in ('completed', 'unverified') or result.get('source_published'):
        return False
    from api.argus_route import argus_voice_id
    text = source_summary(result)
    emit('interim_assistant', {'text': text, 'correlation_id': result['correlation_id']})
    speech = {'queued': False, 'reason': 'owner_requested_silence'}
    if not result.get('silence_requested'):
        try:
            from api.biggy_realtime import OWNER
            from api.voice_managed_authority import queue_native_speech
            speech = queue_native_speech(OWNER,stream_id=stream_id,purpose='final',text=text,voice_id=result.get('tts_voice_id') or argus_voice_id(),on_failure=lambda:emit('interim_assistant', {'text':'Audio stopped or unavailable; the written answer remains visible.','correlation_id':result['correlation_id']}))
        except Exception:
            speech = {'queued': False, 'reason': 'final_dispatch_failed'}
            emit('interim_assistant', {'text':'Audio unavailable; the written answer remains visible.', 'correlation_id':result['correlation_id']})
    result.update(source_published=True, source_published_at=time.time(), argus_server_owned=bool(speech.get('queued')), speech_delivery_unavailable=not speech.get('queued') and not result.get('silence_requested'), tts_final=speech)
    temp = path.with_suffix('.publish')
    temp.write_text(json.dumps(result))
    os.chmod(temp, 0o600)
    os.replace(temp, path)
    return True
