"""Translate the native OpenCode session/events into the existing Biggy GUI."""
from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path
import queue
import threading
import time

from api.opencode_transport import OpenCodeProcess


def inherited_settings(session, model, model_provider):
    from api.profiles import profile_scope_for_detached_worker, get_active_hermes_home
    from api.config import get_config, resolve_model_provider, model_with_provider_context
    from api.routes import _resolve_context_length_for_session_model
    with profile_scope_for_detached_worker(session.profile or 'default', 'OpenCode conversation'):
        cfg = get_config()
        resolved, provider, base = resolve_model_provider(model_with_provider_context(model, model_provider))
        base = base or (cfg.get('model') or {}).get('base_url')
        context = _resolve_context_length_for_session_model(resolved, provider, base_url=base)
        if not base or not context:
            raise ValueError('The selected model endpoint/context is unavailable')
        return {'model': resolved, 'provider': provider, 'base_url': base,
                'context': int(context), 'profile_home': str(get_active_hermes_home())}


def _active_governed_realtime_read_handoff(session, body):
    # Only the currently executing, server-registered validated read handoff owns
    # this exception. Client flags or an old durable reservation are insufficient.
    if getattr(session, 'profile', None) != 'biggy' or body.get('attachments'):
        return False
    sid, rid = getattr(session, 'session_id', None), body.get('request_id')
    text = body.get('message')
    if not all(isinstance(value, str) for value in (sid, rid, text)):
        return False
    from api.workspace_discussion import WORKSPACE_TURN_ATTR
    from api.governed_presentation import session_native_planning
    if getattr(session, WORKSPACE_TURN_ATTR, None) is not None or session_native_planning(session):
        return False
    from api.biggy_realtime import OWNER
    with OWNER.lock:
        origin = OWNER.handoff_origins.get((sid, rid)) or {}
        lease = OWNER.lease or {}
        if not (sid in OWNER.native_pending and (sid, rid) in OWNER.handoffs
                and OWNER.owns(sid) and lease.get('handoff') == rid):
            return False
        transport = lease.get('transport')
        if origin.get('transport') != transport:
            return False
        if transport == 'physical_pedal':
            if body.get('voice_transport') != 'jarvis_physical_pedal' or body.get('ptt_owned_tts') is not True:
                return False
        elif transport == 'browser':
            if body.get('voice_transport') or body.get('ptt_owned_tts') is not False:
                return False
        else:
            return False
        plan = origin.get('read_plan')
        if not isinstance(plan, dict) or str(plan.get('owner_request_verbatim') or '').strip() != text.strip():
            return False
        from api.realtime_tool_plan import validate
        try:
            checked = validate({key:value for key,value in plan.items()
                if key not in {'schema_version', 'provenance'}}, text)
        except (ValueError, TypeError, KeyError):
            return False
        if transport=='physical_pedal':
            from api.realtime_read_authority import handoff_authority
            try:handoff_authority(session,{'session_id':sid,'request_id':rid,'lease':lease.get('token'),'text':text,'source_turn_id':origin.get('source_turn_id')},lease,owner=OWNER)
            except (ValueError,PermissionError):return False
        return bool(checked['allowed_read_tools'])


def owns_conversation_request(session, body):
    owned = (getattr(session, 'agent_runtime', 'hermes') == 'opencode'
             and 'workspace_discussion' not in body and 'original_directory_recovery' not in body)
    if owned:
        from api.biggy_realtime import OWNER
        sid,rid=getattr(session,'session_id',None),body.get('request_id')
        with OWNER.lock:
            origin=OWNER.handoff_origins.get((sid,rid)) or {}
            # A reserved physical read stays on its bounded executor even if
            # custody subsequently fails. It must not fall into a second model.
            if origin.get('transport')=='physical_pedal' and isinstance(origin.get('read_plan'),dict):return False
    return owned and not _active_governed_realtime_read_handoff(session, body)


def start_from_request(handler, session, body, prompt, attachments, *, diag=None):
    # This existing helper only resolves the current GUI model/workspace and
    # registers a stream. Execution is selected in streaming.run_agent below.
    from api.deepseek_harness import start_from_request as start
    from api.opencode_nats_bridge import capture_owner_result, capture_argus_transport_owner, note_owner_diagnostic
    try:
        owner_binding, reason = capture_owner_result(handler)
        note_owner_diagnostic(session.session_id, body.get('request_id'), 'POST', reason)
        if owner_binding is None and reason == 'missing_signed_cookie':
            owner_binding = capture_argus_transport_owner(handler, session.session_id, body.get('request_id'))
            if owner_binding is not None:
                note_owner_diagnostic(session.session_id, body.get('request_id'), 'ARGUS', 'admitted_transport_bound')
    except Exception:
        note_owner_diagnostic(session.session_id, body.get('request_id'), 'POST', 'capture_exception')
        owner_binding = None  # Ordinary chat remains available; fleet status fails closed.
    from api.opencode_start_gate import identity
    return start(handler, session, body, prompt, attachments, diag=diag, opencode_owner_binding=owner_binding, opencode_start_identity=identity(body))


def office_planner_evidence(messages, before):
    """Describe only an Office Planner tool result actually used in this turn.

    This is source evidence, not validation of the model's narrative.  Other
    planners and turns without this tool pass through unchanged.
    """
    found = []
    for message in messages:
        info = message.get('info') or {}
        if info.get('id') in before or info.get('role') != 'assistant':
            continue
        for part in message.get('parts') or []:
            if part.get('type') == 'tool' and part.get('tool') == 'office_planner_read':
                found.append(part.get('state') or {})
    if not found:
        return None
    if found[-1].get('status') != 'completed':
        return 'Office Planner source check: the tool failed. No Office Planner result was verified; the model response below is unverified.'
    try:
        result = json.loads(found[-1].get('output') or '')
        tasks = result['tasks']
        if result.get('source') != 'office_planner' or not isinstance(tasks, list) or type(result.get('task_count')) is not int or result['task_count'] != len(tasks):
            raise ValueError('invalid planner snapshot')
        counts = {name: 0 for name in ('open', 'waiting', 'done', 'archived', 'other')}
        for task in tasks:
            if not isinstance(task, dict):
                raise ValueError('invalid planner task')
            status = task.get('status')
            counts[status if status in counts and status != 'other' else 'other'] += 1
        summary = ', '.join(str(counts[key]) + ' ' + key for key in ('open', 'waiting', 'done', 'archived'))
        if counts['other']:
            summary += ', ' + str(counts['other']) + ' with another status'
        return ('Office Planner source check: ' + str(len(tasks)) + ' total tasks (' + summary + '). '
                'The model response below is unverified.')
    except (TypeError, ValueError, KeyError, json.JSONDecodeError):
        return 'Office Planner source check: the tool returned an invalid snapshot. No Office Planner result was verified; the model response below is unverified.'


def fleet_status_evidence(messages, before):
    """Report the actual native status-tool outcome without inventing a receipt."""
    found = []
    for message in messages:
        info = message.get('info') or {}
        if info.get('id') in before or info.get('role') != 'assistant':
            continue
        for part in message.get('parts') or []:
            if part.get('type') == 'tool' and part.get('tool') == 'fleet_status_read':
                found.append(part.get('state') or {})
    if not found:
        return None
    if found[-1].get('status') != 'completed':
        return 'Fleet status source check: the result is unknown or unavailable. Do not assume a request completed or retry it automatically. The model response below is unverified.'
    try:
        result = json.loads(found[-1].get('output') or '')
        state = result.get('state')
        if state == 'completed':
            rows = result.get('observations')
            if not isinstance(rows, list) or not rows or any(not isinstance(row, dict) or row.get('state') != 'completed' or not row.get('correlation_id') or not row.get('receipt_message_id') for row in rows):
                raise ValueError('missing correlated receipt')
            summary = ', '.join(str(row.get('role')) + ': completed (' + str(row['correlation_id']) + ')' for row in rows)
            return 'Fleet status source check: ' + summary + '. Transport status only; worker dispatch is not verified. The model response below is unverified.'
        if state in ('held', 'unknown', 'unavailable', 'failed', 'pending'):
            return 'Fleet status source check: ' + state + '. No fresh completion is established; do not retry automatically. The model response below is unverified.'
        raise ValueError('invalid status')
    except (TypeError, ValueError, KeyError, json.JSONDecodeError):
        return 'Fleet status source check: the returned evidence is invalid. No completion is established; do not retry automatically. The model response below is unverified.'


def source_first_messages(assistant, evidence):
    """Place actual source evidence ahead of the unchanged model response."""
    result = [dict(row) for row in assistant]
    if not evidence:
        return result
    if result:
        original = str(result[0].get('content') or '')
        result[0]['content'] = evidence + ('\n\n' + original if original else '')
    else:
        result.append({'role': 'assistant', 'content': evidence, 'timestamp': time.time()})
    return result


def argus_source_messages(assistant, stream_id, tools=None):
    from api.opencode_argus_bridge import completion_message
    source = completion_message(stream_id)
    if source is None:
        return list(assistant)
    if any(row.get('name') != 'argus_travel_read' for row in (tools or [])):
        return list(assistant) + [source]
    # Pure travel turns use the actual ARGUS answer, as the existing bridge did.
    # Keep native prose/reasoning for inspection; no other tool's answer is hidden.
    source['opencode_native_messages'] = list(assistant)
    return [source]


def run_stream(session_id, prompt, model, workspace, stream_id, attachments=None, *, model_provider=None, **kwargs):
    from api import config as c
    from api.models import get_session
    from api.helpers import redact_session_data, _redact_text
    from api.run_journal import RunJournalWriter
    from api.turn_journal import append_turn_journal_event_for_stream
    session = get_session(session_id)
    from api import opencode_recovery as recovery
    profile = session.profile or 'default'
    home_generation = getattr(session, '_home_generation', 0)
    with c.STREAMS_LOCK:
        channel = c.STREAMS.get(stream_id)
        cancel = c.CANCEL_FLAGS.get(stream_id)
    if channel is None or cancel is None:
        from api.opencode_nats_bridge import release as release_owner
        release_owner(stream_id)
        try:
            recovery.update(profile, stream_id, session_id=session_id, phase='unresolved')
        finally:
            recovery.worker_finished(stream_id)
        c.unregister_stream_owner(stream_id)
        return
    client = None
    tools = []
    tool_ids = {}
    part_text = {}
    part_types = {}
    roles = {}
    journal = RunJournalWriter(session_id, stream_id)
    c.register_active_run(stream_id, session_id=session_id, started_at=time.time(),
                          phase='starting', workspace=workspace, model=model, provider=model_provider)
    with c.STREAMS_LOCK:
        c.CANCEL_FLAGS[stream_id] = cancel
        c.STREAM_PARTIAL_TEXT[stream_id] = ''
        c.STREAM_REASONING_TEXT[stream_id] = ''
        c.STREAM_LIVE_TOOL_CALLS[stream_id] = tools

    def emit(name, payload):
        if cancel.is_set():
            return
        row = journal.append_sse_event(name, payload)
        event_id = row.get('event_id')
        if event_id:
            c.STREAM_LAST_EVENT_ID[stream_id] = event_id
            if hasattr(channel, 'note_last_event_id'):
                channel.note_last_event_id(event_id)
        channel.put_nowait((name, payload, event_id) if hasattr(channel, 'subscribe_with_snapshot') else (name, payload))

    def text_delta(pid, kind, delta):
        if not delta:
            return
        part_text[pid] = part_text.get(pid, '') + delta
        # Tool calls may follow text, even in a follow-up with no source name.
        # Buffer model text and reasoning until the native turn settles; tool
        # and permission events continue to stream through emit().

    def ask(question, choices):
        from api.clarify import submit_pending, clear_pending
        entry = submit_pending(session_id, {'question': question, 'choices_offered': choices,
            'session_id': session_id, 'kind': 'clarify', 'requested_at': time.time()})
        emit('clarify', entry.data)
        while not cancel.is_set():
            if entry.event.wait(1):
                return str(entry.result or '')
            if time.time() >= entry.data['expires_at']:
                clear_pending(session_id)
                return ''
        clear_pending(session_id)
        return ''

    def interaction(kind, props):
        try:
            if kind == 'permission.asked':
                answer = ask('OpenCode requests ' + props['permission'] + ': ' + ', '.join(props.get('patterns', [])),
                             ['Allow once', 'Always allow', 'Reject'])
                if not cancel.is_set():
                    reply = {'Allow once': 'once', 'Always allow': 'always'}.get(answer, 'reject')
                    client.request('POST', '/permission/' + props['id'] + '/reply', {'reply': reply})
            else:
                answers = []
                for q in props.get('questions', []):
                    options = [o['label'] for o in q.get('options', [])]
                    question = q.get('question', '')
                    if q.get('multiple'):
                        question += '\nYou may enter multiple option labels, separated by newlines.'
                    answer = ask(question, options)
                    answers.append(answer.splitlines() if q.get('multiple') else [answer])
                if not cancel.is_set():
                    client.request('POST', '/question/' + props['id'] + '/reply', {'answers': answers})
        except Exception as exc:
            if not cancel.is_set():
                emit('apperror', {'error': _redact_text(str(exc)), 'session_id': session_id})

    acknowledgement = None
    try:
        from api.opencode_argus_bridge import acknowledge_travel
        if not cancel.is_set():
            acknowledgement = acknowledge_travel(prompt, stream_id, emit)
        append_turn_journal_event_for_stream(session_id, stream_id, {'event': 'worker_started', 'created_at': time.time()})
        settings = inherited_settings(session, model, model_provider)
        if cancel.is_set():
            return
        client = OpenCodeProcess(workspace=workspace, settings=settings, profile_home=settings['profile_home'])
        client.session_id = session_id
        with c.STREAMS_LOCK:
            c.AGENT_INSTANCES[stream_id] = client
        if cancel.is_set():
            return
        native_id = getattr(session, 'opencode_session_id', None)
        if native_id:
            native = client.request('GET', '/session/' + native_id)
            if str(Path(native['directory']).resolve()) != str(Path(workspace).resolve()):
                raise ValueError('This OpenCode conversation belongs to its original workspace')
        else:
            native = client.request('POST', '/session', {'title': session.title or 'Biggy'})
            native_id = native['id']
        client.native_session_id = native_id
        with c._get_session_agent_lock(session_id):
            session.opencode_session_id = native_id
            session.opencode_effective_settings = settings
            session.save()
        before = {m['info']['id'] for m in client.request('GET', '/session/' + native_id + '/message')}
        client.subscribe()
        parts = [{'type': 'text', 'text': prompt}]
        for attachment in attachments or []:
            path = Path(attachment['path'] if isinstance(attachment, dict) else attachment)
            mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
            parts.append({'type': 'file', 'filename': path.name, 'mime': mime,
                          'url': 'data:' + mime + ';base64,' + base64.b64encode(path.read_bytes()).decode()})
        body = {'model': {'providerID': 'lmstudio', 'modelID': settings['model']}, 'parts': parts}
        if profile == 'biggy':
            from api.biggy_owner_route_origin import owner_route_origin_context_block
            from api.active_trip_context import active_trip_context_block
            body['system'] = ('For map, route, trip, or explicit ARGUS travel/calendar requests, '
                'acknowledge briefly and use argus_travel_read. It passes the exact current owner '
                'request to the existing ARGUS bridge and renders its structured Travel results. '
                'Do not use task, bash, webfetch or invented links as an ARGUS substitute. '
                'Never claim a route, availability or calendar conflict result without returned evidence. '
                'ARGUS retains event/date/venue resolution and travel discovery. '
                'After the tool returns, use its source summary directly; full visual models are retained '
                'for the Travel renderer. Do not delegate or repeat the lookup to summarize it. '
                + owner_route_origin_context_block() + '\n' + active_trip_context_block(session))
        if profile == 'biggy':
            from api.config import STATE_DIR
            from api.phone_watch_ptt.watch_turn_context import for_stream
            from api.profiles import _resolve_profile_home_for_name
            watch_context = for_stream(profile, session_id, stream_id,
                fence_path=_resolve_profile_home_for_name(profile)/'webui'/'opencode-start-fence'/'admission.sqlite3',
                ingress_path=STATE_DIR/'phone-watch-ptt'/'ingress.sqlite3')
            if watch_context:
                body['system'] = body.get('system', '') + '\n\n' + watch_context
        with client.submit_lock:
            if cancel.is_set():
                return
            recovery.update(profile, stream_id, session_id=session_id, native_id=native_id, settings=settings, before=list(before), phase='submitted')
            client.request('POST', '/session/' + native_id + '/prompt_async', body)
        c.update_active_run(stream_id, phase='running')
        terminal_error = None
        while not cancel.is_set():
            try:
                frame = client.events.get(timeout=1)
            except queue.Empty:
                if client.process is not None and client.process.poll() is not None:
                    raise RuntimeError('OpenCode stopped before the conversation finished')
                continue
            kind = frame.get('type')
            props = frame.get('properties') or {}
            if kind in ('transport.error', 'transport.closed'):
                if not cancel.is_set():
                    raise RuntimeError('OpenCode event connection closed before completion')
                break
            if props.get('sessionID') != native_id and (props.get('part') or {}).get('sessionID') != native_id and (props.get('info') or {}).get('sessionID') != native_id:
                continue
            if kind == 'message.updated':
                info = props.get('info') or {}
                roles[info.get('id')] = info.get('role')
                if info.get('error'):
                    terminal_error = info['error']
            elif kind == 'message.part.delta':
                pid = props['partID']
                if roles.get(props.get('messageID')) == 'assistant' and props.get('field') == 'text':
                    text_delta(pid, part_types.get(pid, 'text'), props.get('delta', ''))
            elif kind == 'message.part.updated':
                part = props['part']
                pid = part['id']
                part_types[pid] = part['type']
                if roles.get(part.get('messageID')) != 'assistant':
                    continue
                if part['type'] in ('text', 'reasoning'):
                    full = part.get('text', '')
                    prior = part_text.get(pid, '')
                    if full.startswith(prior):
                        text_delta(pid, part['type'], full[len(prior):])
                elif part['type'] == 'tool':
                    state = part.get('state') or {}
                    if state.get('status') == 'pending':
                        continue
                    tid = part.get('callID', pid)
                    row = tool_ids.get(tid)
                    if row is None:
                        row = {'tid': tid, 'name': part['tool'], 'args': state.get('input') or {}, 'done': False}
                        tool_ids[tid] = row
                        tools.append(row)
                        emit('tool', {**row, 'event_type': 'tool.started', 'preview': json.dumps(row['args'])})
                    if state.get('status') in ('completed', 'error') and not row['done']:
                        result = state.get('output') or state.get('error') or ''
                        row.update(done=True, result=result, snippet=result, args=state.get('input') or row['args'])
                        emit('tool_complete', {**row, 'event_type': 'tool.completed', 'preview': result,
                                               'is_error': state['status'] == 'error'})
                        if row['name'] == 'argus_travel_read':
                            from api.opencode_argus_bridge import publish_travel_result, source_turn_current
                            publish_travel_result(stream_id, emit, lambda: source_turn_current(
                                get_session(session_id), stream_id, cancel, home_generation))
            elif kind in ('permission.asked', 'question.asked'):
                threading.Thread(target=interaction, args=(kind, props), daemon=True).start()
            elif kind == 'session.error':
                terminal_error = props.get('error')
            elif kind == 'session.status' and props.get('status', {}).get('type') == 'idle':
                break
        if cancel.is_set():
            return
        if terminal_error:
            raise RuntimeError('OpenCode: ' + json.dumps(terminal_error))
        messages = client.request('GET', '/session/' + native_id + '/message')
        assistant = []
        usage = {'input_tokens': 0, 'output_tokens': 0}
        for message in messages:
            info = message['info']
            if info['id'] in before or info.get('role') != 'assistant':
                continue
            if info.get('error'):
                raise RuntimeError('OpenCode: ' + json.dumps(info['error']))
            text = ''.join(p.get('text', '') for p in message['parts'] if p['type'] == 'text')
            reasoning = ''.join(p.get('text', '') for p in message['parts'] if p['type'] == 'reasoning')
            if text or reasoning:
                assistant.append({'role': 'assistant', 'content': text, 'reasoning': reasoning, 'timestamp': time.time()})
            tokens = info.get('tokens') or {}
            usage['input_tokens'] += tokens.get('input', 0)
            usage['output_tokens'] += tokens.get('output', 0)
        checks = [office_planner_evidence(messages, before), fleet_status_evidence(messages, before)]
        evidence = '\n\n'.join(check for check in checks if check) or None
        assistant = source_first_messages(assistant, evidence)
        assistant = argus_source_messages(assistant, stream_id, tools)
        if acknowledgement:
            assistant = [acknowledgement] + assistant
        # Publish only after we know whether a source check applies. The full
        # model response is preserved, after its Office source evidence.
        for row in assistant:
            if row.get('content') and not row.get('argus_ack'):
                c.STREAM_PARTIAL_TEXT[stream_id] += row['content']
                emit('token', {'text': _redact_text(row['content'])})
            if row.get('reasoning'):
                c.STREAM_REASONING_TEXT[stream_id] += row['reasoning']
                emit('reasoning', {'text': _redact_text(row['reasoning'])})
        with c._get_session_agent_lock(session_id):
            if session.active_stream_id != stream_id:
                return
            from api.routes import _checkpoint_user_message_for_eager_session_save
            _checkpoint_user_message_for_eager_session_save(session, prompt, attachments, session.pending_started_at)
            session.messages.extend(assistant)
            session.tool_calls = list(session.tool_calls or []) + tools
            session.input_tokens += usage['input_tokens']
            session.output_tokens += usage['output_tokens']
            session.last_usage = usage
            session.context_length = settings['context']
            session.active_stream_id = None
            session.pending_user_message = None
            session.pending_attachments = []
            session.pending_started_at = None
            session.save()
        if not recovery.finish(profile, stream_id, client, session_id=session_id):
            raise RuntimeError('OpenCode still has active native work. Reconcile it before starting another task.')
        append_turn_journal_event_for_stream(session_id, stream_id, {'event': 'completed', 'created_at': time.time()})
        emit('done', {'session': redact_session_data(session.compact() | {'messages': session.messages, 'tool_calls': session.tool_calls}), 'usage': usage})
    except Exception as exc:
        if client and client.native_session_id and not cancel.is_set():
            try:
                client.interrupt('Connection lost')
            except Exception:
                pass  # The durable hold remains until native work is verified.
        if not cancel.is_set():
            with c._get_session_agent_lock(session_id):
                if session.active_stream_id == stream_id:
                    from api.routes import _checkpoint_user_message_for_eager_session_save
                    _checkpoint_user_message_for_eager_session_save(session, prompt, attachments, session.pending_started_at)
                    text = c.STREAM_PARTIAL_TEXT.get(stream_id, '')
                    if text:
                        session.messages.append({'role': 'assistant', 'content': text, 'timestamp': time.time(), 'interrupted': True})
                    session.tool_calls = list(session.tool_calls or []) + tools
                    session.active_stream_id = None
                    session.pending_user_message = None
                    session.pending_attachments = []
                    session.pending_started_at = None
                    session.save()
            append_turn_journal_event_for_stream(session_id, stream_id, {'event': 'failed', 'created_at': time.time()})
            emit('apperror', {'error': _redact_text(str(exc)), 'session_id': session_id})
    finally:
        from api.opencode_nats_bridge import release as release_owner
        release_owner(stream_id)
        try:
            recovery.update(profile, stream_id, session_id=session_id, phase='unresolved')
        except Exception:
            pass  # Successful completion may already have cleared the record.
        recovery.worker_finished(stream_id)
        if client:
            client.close()
        from api.clarify import clear_pending
        clear_pending(session_id)
        if cancel.is_set():
            from api.streaming import _cancel_event_payload
            journal.append_sse_event('cancel', _cancel_event_payload('Cancelled by user'))
        with c.STREAMS_LOCK:
            for mapping in (c.STREAMS, c.CANCEL_FLAGS, c.AGENT_INSTANCES, c.STREAM_PARTIAL_TEXT,
                            c.STREAM_REASONING_TEXT, c.STREAM_LIVE_TOOL_CALLS, c.STREAM_LAST_EVENT_ID):
                mapping.pop(stream_id, None)
            c.unregister_active_run(stream_id)
            c.unregister_stream_owner(stream_id)
