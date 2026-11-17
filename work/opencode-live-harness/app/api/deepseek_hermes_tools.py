"""Per-turn Hermes tool execution for the existing Harness SDK adapter.

Harness owns inference/history. The ordinary Hermes executor owns tool scopes,
middleware, approval, memory and agent-local tools; no second inference loop runs.
"""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
import time
import threading
from types import SimpleNamespace


class HermesTools:
    def __init__(self, session, settings, workspace, prompt, cancel, emit):
        self.session = session
        self.settings = settings
        self.workspace = workspace
        self.prompt = prompt
        self.cancel = cancel
        self.emit = emit
        self.agent = None
        self._notify_registered = False
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='harness-hermes-tools')
        try:
            self.definitions = self._pool.submit(self._initialize).result()
        except BaseException:
            self.close()
            raise

    @contextmanager
    def _scope(self):
        from api.profiles import profile_scope_for_detached_worker, get_hermes_home_for_profile, get_profile_runtime_env
        from api.streaming import (_build_agent_thread_env, _set_thread_env, _clear_thread_env,
                                   _bind_turn_session_identity, _set_streaming_hermes_home_override,
                                   _reset_streaming_hermes_home_override)
        profile = self.session.profile or 'default'
        with profile_scope_for_detached_worker(profile, 'Harness Hermes tools'):
            home = get_hermes_home_for_profile(profile)
            token = _set_streaming_hermes_home_override(str(home))
            _set_thread_env(**_build_agent_thread_env(get_profile_runtime_env(home), self.workspace,
                                                    self.session.session_id, str(home)))
            try:
                with _bind_turn_session_identity(self.session.session_id):
                    yield
            finally:
                _clear_thread_env()
                _reset_streaming_hermes_home_override(*token)

    def _initialize(self):
        with self._scope():
            from api.config import get_config, _resolve_cli_toolsets
            from api.biggy_pa_tools import with_pa_toolset
            from tools.approval import register_gateway_notify
            from api.route_approvals import submit_gateway_pending_mirror
            from tools.mcp_tool import discover_mcp_tools
            from model_tools import get_tool_definitions
            discover_mcp_tools()
            self.toolsets = getattr(self.session, 'enabled_toolsets', None) or _resolve_cli_toolsets(get_config())
            self.toolsets = with_pa_toolset(self.toolsets, self.session)
            self._thread_id = threading.get_ident()
            def approval(data):
                submit_gateway_pending_mirror(self.session.session_id, data)
                self.emit('approval', data)
            register_gateway_notify(self.session.session_id, approval)
            self._notify_registered = True
            return [dict(row['function']) for row in get_tool_definitions(enabled_toolsets=self.toolsets, quiet_mode=True) if row.get('type') == 'function']

    def _ensure_agent(self):
        if self.agent is not None:
            return
        from api.agent_runtime import get_ai_agent_class
        from api.oauth import resolve_runtime_provider_with_anthropic_env_lock
        from hermes_cli.runtime_provider import resolve_runtime_provider
        runtime = resolve_runtime_provider_with_anthropic_env_lock(
            resolve_runtime_provider, requested=self.settings.get('provider'), target_model=self.settings['model'])
        self.agent = get_ai_agent_class()(
            model=self.settings['model'], provider=self.settings.get('provider'),
            base_url=self.settings['base_url'], api_key=runtime.get('api_key'),
            enabled_toolsets=self.toolsets, session_id=self.session.session_id,
            platform='webui', cwd=self.workspace, quiet_mode=True,
            clarify_callback=self._clarify,
        )
        # Keep the executor's normal Hermes state owner: session_search opens
        # its scoped history DB through this agent, and tool progress remains durable.

    def request(self, method, params):
        if method != 'biggy.hermes-tool':
            raise ValueError('Unsupported Harness host request')
        return self._pool.submit(self._execute, params).result()

    def _execute(self, params):
        if self.cancel.is_set():
            raise RuntimeError('Cancelled by user')
        name = params.get('name')
        if name not in {row['name'] for row in self.definitions}:
            raise ValueError('Tool is not enabled for this conversation')
        if not isinstance(params.get('arguments'), dict):
            raise ValueError('Tool arguments must be an object')
        with self._scope():
            call_id = str(params.get('call_id') or '')
            from model_tools import handle_function_call, _AGENT_LOOP_TOOLS
            if name not in _AGENT_LOOP_TOOLS and name != 'clarify':
                return handle_function_call(
                    name, params['arguments'], task_id=self.session.session_id,
                    session_id=self.session.session_id, tool_call_id=call_id,
                    user_task=self.prompt, enabled_tools=[row['name'] for row in self.definitions],
                    enabled_toolsets=self.toolsets,
                )
            # Agent-local tools need their actual owner. Initialization retains
            # the existing model/context guard; no synthetic agent state or bypass.
            self._ensure_agent()
            call = SimpleNamespace(id=call_id, type='function', function=SimpleNamespace(
                name=name, arguments=json.dumps(params['arguments'])))
            messages = [{'role': 'user', 'content': self.prompt},
                        {'role': 'assistant', 'content': None, 'tool_calls': [{
                            'id': call_id, 'type': 'function', 'function': {
                                'name': name, 'arguments': call.function.arguments}}]}]
            self.agent._execute_tool_calls(SimpleNamespace(tool_calls=[call]), messages, self.session.session_id)
            results = [row for row in messages if row.get('role') == 'tool' and row.get('tool_call_id') == call_id]
            if not results:
                raise RuntimeError('Hermes executor returned no tool result')
            value = results[-1].get('content', '')
            return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)

    def interrupt(self, reason='Cancelled by user'):
        from tools.interrupt import set_interrupt
        if getattr(self, '_thread_id', None):
            set_interrupt(True, self._thread_id, reason='user_interrupt')
        if self.agent is not None:
            self.agent.interrupt(reason, hard_cancel=True)

    def _clarify(self, question, choices):
        from api.streaming import _clarify_timeout_seconds
        from api.clarify import submit_pending, clear_pending
        sid = self.session.session_id
        timeout = _clarify_timeout_seconds()
        data = {'question': str(question or ''), 'choices_offered': list(choices or []),
                'session_id': sid, 'kind': 'clarify', 'requested_at': time.time(),
                'timeout_seconds': timeout}
        entry = submit_pending(sid, data)
        self.emit('clarify', entry.data)
        deadline = time.monotonic() + timeout
        try:
            while not self.cancel.is_set():
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                if entry.event.wait(min(1, remaining)):
                    return str(entry.result or '')
            return 'The user did not provide a response within the time limit. Use your best judgement to make the choice and proceed.'
        finally:
            clear_pending(sid)

    def close(self):
        self.interrupt()
        if self.agent is not None:
            self._pool.submit(self._close_agent).result()
        self._pool.shutdown(wait=True, cancel_futures=True)
        from tools.interrupt import set_interrupt
        if getattr(self, '_thread_id', None):
            set_interrupt(False, self._thread_id)
        if self._notify_registered:
            from tools.approval import unregister_gateway_notify
            unregister_gateway_notify(self.session.session_id)
            from api.route_approvals import reconcile_gateway_pending_mirror_locked, _lock
            with _lock:
                reconcile_gateway_pending_mirror_locked(self.session.session_id)
    def _close_agent(self):
        with self._scope():
            self.agent.close()
