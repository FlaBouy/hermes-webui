"""Stdio client for the installed full DeepSeek Harness SDK profile.

The runtime owns inference, tools, history and compaction. This module owns only
its child process and protocol transport. It adds no model or execution limits.
"""
from __future__ import annotations
import json
import os
import queue
import signal
import subprocess
import threading


class HarnessProtocolError(RuntimeError):
    pass


class HarnessProcess:
    def __init__(self, command, *, cwd, env=None, on_notification=None, on_request=None, on_interrupt=None):
        self._notifications = on_notification or (lambda _frame: None)
        self._host_request = on_request
        self._on_interrupt = on_interrupt
        self._pending = {}
        self._lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._next_id = 0
        self._closed = False
        self._interrupt_sent = threading.Event()
        self._stderr = []
        self.process = subprocess.Popen(
            command, cwd=cwd, env=env, stdin=subprocess.PIPE,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding='utf-8', bufsize=1, start_new_session=True,
        )
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._errors = threading.Thread(target=self._read_stderr, daemon=True)
        self._reader.start()
        self._errors.start()

    def _read_stderr(self):
        for line in self.process.stderr:
            # Retain a diagnostic tail; no child output is printed to the UI.
            self._stderr.append(line)
            self._stderr[:] = self._stderr[-40:]

    def _read(self):
        try:
            for line in self.process.stdout:
                frame = json.loads(line)
                if 'id' in frame and 'method' in frame:
                    threading.Thread(target=self._reply_to_host_request, args=(frame,), daemon=True).start()
                elif 'id' in frame:
                    with self._lock:
                        pending = self._pending.get(frame['id'])
                    if pending is not None:
                        pending.put(frame)
                elif 'method' in frame:
                    self._notifications(frame)
        except Exception as exc:
            self._fail_pending(str(exc))
        finally:
            self._fail_pending('Harness protocol connection closed')

    def _reply_to_host_request(self, frame):
        reply = {'jsonrpc': '2.0', 'id': frame['id']}
        try:
            if self._host_request is None:
                raise HarnessProtocolError('Harness host tools are unavailable')
            reply['result'] = self._host_request(frame['method'], frame.get('params') or {})
        except Exception as exc:
            reply['error'] = {'code': -32603, 'message': str(exc)}
        try:
            with self._write_lock:
                if self.process.poll() is None:
                    self.process.stdin.write(json.dumps(reply) + '\n')
                    self.process.stdin.flush()
        except (OSError, ValueError):
            pass  # The owned child may have been stopped while its tool settled.

    def _fail_pending(self, message):
        with self._lock:
            self._closed = True
            targets = list(self._pending.values())
        for target in targets:
            target.put({'error': {'message': message}})

    def request(self, method, params=None):
        with self._lock:
            if self._closed:
                raise HarnessProtocolError('Harness protocol connection closed')
            self._next_id += 1
            ident = self._next_id
            pending = self._pending[ident] = queue.Queue()
        try:
            frame = {'jsonrpc': '2.0', 'id': ident, 'method': method}
            if params is not None:
                frame['params'] = params
            with self._write_lock:
                self.process.stdin.write(json.dumps(frame) + '\n')
                self.process.stdin.flush()
            response = pending.get()
            if 'error' in response:
                raise HarnessProtocolError(response['error'].get('message', 'Harness request failed'))
            return response.get('result')
        finally:
            with self._lock:
                self._pending.pop(ident, None)

    def interrupt(self, reason='Cancelled by user'):
        """SDK has no cancel RPC: close this owned runtime per its contract."""
        if self._interrupt_sent.is_set():
            return
        self._interrupt_sent.set()
        if self._on_interrupt:
            self._on_interrupt(reason)
        if self.process.poll() is None:
            try:
                os.killpg(self.process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def close(self):
        if self.process.poll() is None:
            self.interrupt()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                # Teardown fallback only; this is not a turn execution timeout.
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                self.process.wait()
        self._reader.join(timeout=2)
        self._errors.join(timeout=2)
        for pipe in (self.process.stdin, self.process.stdout, self.process.stderr):
            pipe.close()

    def shutdown(self):
        try:
            self.request('shutdown')
        finally:
            self.close()
