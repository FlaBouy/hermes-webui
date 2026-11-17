"""Full installed Harness runtime behind Biggy's existing conversation stream."""
from __future__ import annotations
import base64
import json
import mimetypes
import os
from pathlib import Path
import tempfile
import threading
import time
import uuid

from api.deepseek_transport import HarnessProcess

LAUNCHER = Path.home() / '.local/bin/dsh'


def inherited_settings(session, model, model_provider):
    """Resolve through Biggy's existing profile/model/context/reasoning owners."""
    from api.profiles import profile_scope_for_detached_worker
    from api.config import (get_config, resolve_model_provider, model_with_provider_context,
                            coerce_reasoning_effort_for_model)
    from api.routes import _resolve_context_length_for_session_model
    with profile_scope_for_detached_worker(session.profile or 'default', 'Harness inherited settings'):
        cfg = get_config()
        resolved, provider, base = resolve_model_provider(model_with_provider_context(model, model_provider))
        model_cfg = cfg.get('model', {})
        base = base or (model_cfg.get('base_url') if isinstance(model_cfg, dict) else None)
        if not base:
            raise ValueError('Selected Biggy model has no resolved LM Studio endpoint')
        # Existing local-only platform policy applies to both runtimes.
        from api.security_gate.outbound import require_local_model
        require_local_model(base)
        context = _resolve_context_length_for_session_model(resolved, provider, base_url=base)
        if not context:
            raise ValueError('Biggy could not resolve the selected model context; no value substituted')
        effort = coerce_reasoning_effort_for_model(
            (cfg.get('agent') or {}).get('reasoning_effort'), resolved,
            provider_id=provider, base_url=base,
        )
        if provider == 'lmstudio':
            # Use the same capability probe and wire resolver as the Hermes lane.
            # Binary LM Studio models publish off/on but receive none/medium on
            # the OpenAI-compatible wire. Clearing the override re-enables the
            # existing On control; unsupported stored levels remain omitted.
            from api.config import _lmstudio_model_reasoning_options, parse_reasoning_effort
            from agent.lmstudio_reasoning import resolve_lmstudio_effort
            options = _lmstudio_model_reasoning_options(resolved, base)
            effort = resolve_lmstudio_effort(parse_reasoning_effort(effort), options)
        return {'model': resolved, 'provider': provider, 'base_url': base, 'context': int(context), 'reasoning': effort}


def runtime_patch(settings, live_plugin, hermes_manifest=None):
    """Ephemeral adapter declaration derived solely from the selected route."""
    model = {'id': settings['model'], 'contextWindow': settings['context']}
    effort = settings.get('reasoning')
    if effort:
        # Harness calls its no-thinking selection 'off'; the wire remains 'none'.
        model['reasoningEfforts'] = {'off' if effort == 'none' else effort: effort}
    return [
        {'id': 'llm-pi-ai', 'config': {'providers': {'biggy-inherited': {
            'displayName': 'Biggy selected LM Studio route',
            'api': 'openai-completions', 'baseURL': settings['base_url'],
            'apiKeyEnv': 'BIGGY_LOCAL_HARNESS_KEY',
            'compat': {'thinkingFormat': 'openai', 'supportsReasoningEffort': True},
            'models': [model],
        }}}},
        {'insert': [{'id': 'biggy-live-stream', 'name': str(live_plugin),
                     'config': {'hermesToolsManifest': str(hermes_manifest)} if hermes_manifest else {}}]},
    ]


def blocks_text(blocks, kind='text'):
    return ''.join(b.get('text', '') for b in blocks or [] if isinstance(b, dict) and b.get('type') == kind)


def run_stream(session_id, prompt, model, workspace, stream_id, attachments=None, *, model_provider=None, **kwargs):
    from api import config as c
    from api.models import get_session
    from api.helpers import redact_session_data, _redact_text
    from api.run_journal import RunJournalWriter
    from api.turn_journal import append_turn_journal_event_for_stream
    session = get_session(session_id)
    channel = c.STREAMS.get(stream_id)
    if channel is None:
        c.unregister_stream_owner(stream_id)
        return
    cancel = threading.Event()
    client = None
    hermes_tools = None
    tools = []
    assistant_messages = []
    terminal = None
    fresh = False
    prompt_started = False
    usage = {'input_tokens': 0, 'output_tokens': 0}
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

    def notify(frame):
        nonlocal terminal
        params = frame.get('params') or {}
        if params.get('sessionId') != session.harness_session_id or cancel.is_set():
            return
        if frame.get('method') == 'biggy.assistant-stream':
            chunk = (params.get('frame') or {}).get('chunk') or {}
            text = chunk.get('text', '')
            if chunk.get('type') == 'text-delta':
                c.STREAM_PARTIAL_TEXT[stream_id] = c.STREAM_PARTIAL_TEXT.get(stream_id, '') + text
                emit('token', {'text': _redact_text(text)})
            elif chunk.get('type') == 'reasoning-delta':
                c.STREAM_REASONING_TEXT[stream_id] = c.STREAM_REASONING_TEXT.get(stream_id, '') + text
                emit('reasoning', {'text': _redact_text(text)})
            return
        if frame.get('method') != 'session.event':
            return
        event = params.get('event') or {}
        data = event.get('data') or {}
        if event.get('type') == 'assistant/message':
            message = data.get('message') or {}
            content = message.get('content') or message.get('contentBlocks') or []
            text = blocks_text(content)
            reasoning = blocks_text(content, 'reasoning')
            if text or reasoning:
                row = {'role': 'assistant', 'content': text, 'timestamp': time.time()}
                if reasoning:
                    row['reasoning'] = reasoning
                assistant_messages.append(row)
            tokens = data.get('usage') or {}
            usage['input_tokens'] += tokens.get('inputTokens', 0)
            usage['output_tokens'] += tokens.get('outputTokens', 0)
        elif event.get('type') == 'tool/call':
            try:
                args = json.loads(data.get('arguments', '{}'))
            except (ValueError, TypeError):
                args = {'raw': data.get('arguments')}
            tool = {'name': data.get('name'), 'args': args, 'tid': data.get('callId'), 'done': False}
            tools.append(tool)
            emit('tool', {**tool, 'event_type': 'tool.started', 'preview': data.get('arguments', '')})
        elif event.get('type') == 'tool/result':
            message = data.get('message') or {}
            tid = message.get('toolCallId') or message.get('callId')
            result = blocks_text(message.get('content') or message.get('contentBlocks'))
            for tool in reversed(tools):
                if tool['tid'] == tid:
                    tool.update(done=True, result=result, snippet=result)
                    emit('tool_complete', {**tool, 'event_type': 'tool.completed', 'preview': result,
                                           'is_error': bool(message.get('isError'))})
                    break
        elif event.get('type') == 'turn/end':
            terminal = data.get('reason') or {}

    try:
        append_turn_journal_event_for_stream(session_id, stream_id, {'event': 'worker_started', 'created_at': time.time()})
        settings = inherited_settings(session, model, model_provider)
        with c._get_session_agent_lock(session_id):
            fresh = not session.harness_session_id
            if fresh:
                session.harness_session_id = 'biggy-' + uuid.uuid4().hex
            session.harness_effective_settings = settings
            session.save()
        if cancel.is_set():
            return
        with tempfile.TemporaryDirectory(prefix='biggy-harness-') as tmp:
            from api.deepseek_hermes_tools import HermesTools
            hermes_tools = HermesTools(session, settings, workspace, prompt, cancel, emit)
            manifest = Path(tmp)/'hermes-tools.json'
            manifest.write_text(json.dumps(hermes_tools.definitions))
            patch = Path(tmp)/'adapter.json'
            patch.write_text(json.dumps(runtime_patch(settings, Path(__file__).with_name('deepseek_live_stream.mjs'), manifest)))
            client = HarnessProcess([str(LAUNCHER), '--profile', 'sdk', '--patch', str(patch)],
                                    cwd=workspace, env=os.environ.copy(), on_notification=notify,
                                    on_request=hermes_tools.request, on_interrupt=hermes_tools.interrupt)
            with c.STREAMS_LOCK:
                c.AGENT_INSTANCES[stream_id] = client
            if cancel.is_set():
                client.interrupt()
                return
            initialize = {'cwd': workspace, 'provider': 'biggy-inherited', 'model': settings['model']}
            if settings['reasoning']:
                initialize['reasoningEffort'] = 'off' if settings['reasoning'] == 'none' else settings['reasoning']
            client.request('initialize', initialize)
            if not fresh:
                client.request('session/resume', {'sessionId': session.harness_session_id})
            content = [{'type': 'text', 'text': prompt}]
            for attachment in attachments or []:
                path = Path(attachment['path'] if isinstance(attachment, dict) else attachment)
                mime = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
                if mime in ('image/png', 'image/jpeg', 'image/webp', 'image/gif'):
                    content.append({'type': 'image', 'mimeType': mime, 'data': base64.b64encode(path.read_bytes()).decode()})
                else:
                    content.append({'type': 'text', 'text': 'Attached file: ' + str(path)})
            prompt_started = True
            client.request('session/prompt', {'sessionId': session.harness_session_id, 'contentBlocks': content})
            client.request('session/wait', {'sessionId': session.harness_session_id})
            client.shutdown()
        if cancel.is_set():
            return
        if not terminal or terminal.get('kind') != 'completed':
            raise RuntimeError('Harness turn ended: ' + json.dumps(terminal))
        with c._get_session_agent_lock(session_id):
            if session.active_stream_id != stream_id:
                return
            from api.routes import _checkpoint_user_message_for_eager_session_save
            _checkpoint_user_message_for_eager_session_save(session, prompt, attachments, session.pending_started_at)
            session.messages.extend(assistant_messages)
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
        append_turn_journal_event_for_stream(session_id, stream_id, {'event': 'completed', 'created_at': time.time()})
        emit('done', {'session': redact_session_data(session.compact() | {'messages': session.messages, 'tool_calls': session.tool_calls}), 'usage': usage})
    except Exception as exc:
        if not cancel.is_set():
            with c._get_session_agent_lock(session_id):
                if session.active_stream_id == stream_id:
                    if fresh and not prompt_started:
                        session.harness_session_id = None
                    from api.routes import _checkpoint_user_message_for_eager_session_save
                    _checkpoint_user_message_for_eager_session_save(session, prompt, attachments, session.pending_started_at)
                    # Preserve any delivered prefix and tool evidence on failure.
                    text = c.STREAM_PARTIAL_TEXT.get(stream_id, '')
                    if text:
                        session.messages.append({'role': 'assistant', 'content': text, 'timestamp': time.time(), 'interrupted': True})
                    session.active_stream_id = None
                    session.pending_user_message = None
                    session.pending_attachments = []
                    session.pending_started_at = None
                    session.save()
            emit('apperror', {'error': _redact_text(str(exc)), 'session_id': session_id})
    finally:
        if client:
            client.close()
        if hermes_tools:
            hermes_tools.close()
        if cancel.is_set():
            # cancel_stream owns the live terminal and sidecar writeback; this
            # adapter still owes replay a durable terminal for its run journal.
            from api.streaming import _cancel_event_payload
            journal.append_sse_event('cancel', _cancel_event_payload('Cancelled by user'))
        with c.STREAMS_LOCK:
            for mapping in (c.STREAMS, c.CANCEL_FLAGS, c.AGENT_INSTANCES, c.STREAM_PARTIAL_TEXT,
                            c.STREAM_REASONING_TEXT, c.STREAM_LIVE_TOOL_CALLS, c.STREAM_LAST_EVENT_ID):
                mapping.pop(stream_id, None)
            c.unregister_active_run(stream_id)
            c.unregister_stream_owner(stream_id)


def start_from_request(handler, session, body, prompt, attachments, *, diag=None, opencode_owner_binding=None, opencode_start_identity=None):
    """Runtime selection after existing HTTP auth/profile/input validation.

    Reuse the normal Biggy workspace/model resolvers and stream registration;
    do not route an explicitly Harness-owned conversation into GPT Voice.
    """
    from api import routes as r
    try:
        workspace = r._resolve_chat_workspace_with_recovery(session, body.get('workspace'))
        provider = body.get('model_provider', session.model_provider)
        pp_provider, pp_default, pp_cfg = r._read_profile_model_config(session, provider)
        model, provider, normalized = r._resolve_compatible_session_model_state(
            body.get('model') or session.model, provider,
            profile_provider=pp_provider, profile_default_model=pp_default,
            profile_config=pp_cfg, explicit_model_pick=bool(body.get('explicit_model_pick')),
        )
        result = r._start_chat_stream_for_session(
            session, msg=prompt, attachments=attachments, workspace=workspace,
            model=model, model_provider=provider, normalized_model=normalized,
            diag=diag, source='webui', external_runtime_owned=False,
            **({'opencode_owner_binding': opencode_owner_binding} if opencode_owner_binding else {}),
            **({'opencode_start_identity': opencode_start_identity} if opencode_start_identity else {}),
        )
        status = result.pop('_status', 200)
        return r.j(handler, result, status=status)
    except ValueError as exc:
        return r.bad(handler, str(exc), 400)


def owns_conversation_request(session, body):
    """Keep managed Workspace/recovery authorizations on their existing route."""
    return (getattr(session, 'agent_runtime', 'hermes') == 'deepseek-harness'
            and 'workspace_discussion' not in body
            and 'original_directory_recovery' not in body)
