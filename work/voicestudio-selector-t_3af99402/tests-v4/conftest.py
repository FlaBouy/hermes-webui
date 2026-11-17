"""Shared harness for the VoiceStudio selector candidate tests.

CANDIDATE_ROOT selects the tree under test (default: candidate-v4).  The same
tests run unchanged against the frozen v3 tree to show which defects v4 fixes.
Nothing here reaches real audio, ElevenLabs, VoiceStudio or production state.
"""
import http.client
import importlib.util
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import types
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

TESTS = Path(__file__).resolve().parent
WORK = TESTS.parent
REPO = WORK.parents[1]
CANDIDATE = Path(os.environ.get("CANDIDATE_ROOT") or WORK / "candidate-v4").resolve()
FIXTURES = TESTS / "fixtures"
SHIM = FIXTURES / "speak_child_shim.py"
CHILD_STUBS = FIXTURES / "child_stubs"
HELPER_MODULES = ("biggy_smedley_tts_provider", "biggy_smedley_speak_queue")

AUSTIN = "Bj9UqZbhQsanLzgalpEG"
ALISTAR = "rvugSNzdY0NcpG2PKe4B"


class _StubModule(types.ModuleType):
    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name.endswith("Error"):
            value = type(name, (Exception,), {})
        elif name.isupper() or name.startswith("_") and name[1:].isupper():
            value = "stub"
        else:
            value = lambda *a, **k: None  # noqa: E731
        setattr(self, name, value)
        return value


_RAG_IMPORT_STUBS = (
    "jarvis_rag_poc",
    "rag_config",
    "rag_retrieval",
    "operator_store",
    "ptt_bridge",
    "ptt_audio_route",
)


def stage_bin(tmp: Path, with_helper: bool):
    bin_dir = tmp / "bin"
    bin_dir.mkdir()
    for name in ("smedley-rag-api.py", "speak_on_smedley.py"):
        shutil.copy2(CANDIDATE / "bin" / name, bin_dir / name)
    helper = CANDIDATE / "bin" / "biggy_smedley_tts_provider.py"
    if with_helper and helper.exists():
        shutil.copy2(helper, bin_dir / helper.name)
    empty = tmp / "empty"
    empty.mkdir(exist_ok=True)
    # v3 layout kept its helpers beside config.py and found them by env var.
    legacy = CANDIDATE / "api"
    provider_dir = legacy if with_helper and (legacy / "biggy_smedley_tts_provider.py").exists() else empty
    return bin_dir, provider_dir, empty


def sandbox_env(monkeypatch, tmp: Path, bin_dir: Path, provider_dir: Path, empty: Path):
    home = tmp / "home"
    home.mkdir(exist_ok=True)
    scratch = tmp / "tmpdir"
    scratch.mkdir(exist_ok=True)
    monkeypatch.setenv("TMPDIR", str(scratch))
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    for name in list(os.environ):
        if name.startswith(("VOICESTUDIO_", "SPEAK_", "TEST_")) or name.lower().endswith("_proxy"):
            monkeypatch.delenv(name, raising=False)
    env = {
        "HOME": str(home),
        "ARGUS_RAG_RUNTIME_ROOT": str(empty),
        "ARGUS_SPEECH_TELEMETRY_FILE": str(tmp / "argus-meter.json"),
        "SMEDLEY_SPEAK_PYTHON": sys.executable,
        "BIGGY_SMEDLEY_TTS_PROVIDER_DIR": str(provider_dir),
        "TEST_SPEAK_LOG": str(tmp / "speak.jsonl"),
        "TEST_CHILD_SCRIPT": str(bin_dir / "speak_on_smedley.py"),
        "JARVIS_VOICE_RUNTIME_DIR": str(CHILD_STUBS),
        "ELEVENLABS_API_KEY": "test-not-a-real-key",
        "AUSTIN_ACK_CACHE_PY": str(tmp / "no-ack-cache.py"),
        "SMEDLEY_FFMPEG": "/usr/bin/false",
        "TEST_PLAY_SECONDS": "0",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)


def read_events(tmp: Path):
    path = tmp / "speak.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def wait_for(predicate, timeout=10.0, interval=0.02):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(interval)
    return predicate()


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class RagHarness:
    def __init__(self, tmp: Path, monkeypatch, with_helper: bool):
        self.tmp = tmp
        bin_dir, provider_dir, empty = stage_bin(tmp, with_helper)
        sandbox_env(monkeypatch, tmp, bin_dir, provider_dir, empty)
        monkeypatch.syspath_prepend(str(bin_dir))
        for name in HELPER_MODULES:
            sys.modules.pop(name, None)
        saved = {name: sys.modules.get(name) for name in _RAG_IMPORT_STUBS}
        for name in _RAG_IMPORT_STUBS:
            sys.modules[name] = _StubModule(name)
        sys.modules["rag_config"].DEFAULT_MODEL = "stub-model"
        try:
            spec = importlib.util.spec_from_file_location(
                "rag_api_under_test", bin_dir / "smedley-rag-api.py"
            )
            self.mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(self.mod)
        finally:
            for name, module in saved.items():
                if module is None:
                    sys.modules.pop(name, None)
                else:
                    sys.modules[name] = module
        self.mod.SPEAK_SCRIPT = str(SHIM)
        self.mod.get_output_muted = lambda: False
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), self.mod.RAGHandler)
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def post(self, path, body=None, timeout=30):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
        try:
            raw = json.dumps(body if body is not None else {}).encode()
            conn.request("POST", path, body=raw, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            data = response.read()
            return response.status, json.loads(data or b"{}")
        finally:
            conn.close()

    def post_async(self, path, body=None, timeout=30):
        box = {}

        def run():
            try:
                box["result"] = self.post(path, body, timeout)
            except Exception as exc:  # surfaced by result()
                box["error"] = exc

        thread = threading.Thread(target=run, daemon=True)
        thread.start()

        def result(wait=30):
            thread.join(wait)
            if thread.is_alive():
                raise AssertionError("request still running")
            if "error" in box:
                raise box["error"]
            return box["result"]

        return result

    def leftovers(self):
        """Everything still under the isolated TMPDIR (files and directories)."""
        root = self.tmp / "tmpdir"
        return sorted(str(p.relative_to(root)) for p in root.rglob("*"))

    def events(self, kind=None):
        items = read_events(self.tmp)
        return [e for e in items if kind is None or e["event"] == kind]

    def close(self):
        try:
            self.mod.stop_speak_async()
        except Exception:
            pass
        self.server.shutdown()
        self.server.server_close()
        for name in HELPER_MODULES:
            sys.modules.pop(name, None)


@pytest.fixture
def rag_factory(tmp_path, monkeypatch):
    made = []

    def make(with_helper=True):
        harness = RagHarness(tmp_path, monkeypatch, with_helper)
        made.append(harness)
        return harness

    yield make
    for harness in made:
        harness.close()


@pytest.fixture
def rag(rag_factory):
    return rag_factory()
