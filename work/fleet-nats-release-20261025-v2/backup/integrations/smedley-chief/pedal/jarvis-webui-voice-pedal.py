#!/usr/bin/env python3
"""
jarvis-webui-voice-pedal.py — Independent PTT for Biggy Coordinator and Smedley RAG.

One Stream Deck Pedal, two independent chat boards:
  CENTER = Biggy Coordinator WebUI (:8790)  — coordinator / tasking
  LEFT   = request existing Chief DOT native call (no local audio capture)
  RIGHT  = stop current spoken reply (shared TTS plane)

Each instance keeps its own cookie, voice session, workspace, and /api/chat target
so dialog bubbles land on the board that received the turn. Smedley always posts
through the Smedley WebUI (gateway is owned by that GUI); never bypass /api/chat.

Loopback only for local WebUIs (Tailscale Serve terminates TLS on the tailnet IP).
Override with JARVIS_PTT_BIGGY_WEBUI / JARVIS_PTT_SMEDLEY_WEBUI if needed.

LAUNCH via run.sh / LaunchAgent (exports DYLD path for HID; never nohup — SIP).
Exit: Ctrl-C.
"""
import io
import random
import json
import os
import re
import sys
import time
import fcntl
import signal
import tempfile
import getpass
import threading
import subprocess
import uuid
from collections import deque
from pathlib import Path
from datetime import datetime
from queue import Queue, Empty
from chief_call_handoff import Store as ChiefCallStore, PedalCustody, HandoffError
from quiescent_input import QuiescentInput, run_input_cycle

import numpy as np
import sounddevice as sd
import soundfile as sf
import requests


from StreamDeck.DeviceManager import DeviceManager
from rag_retrieve_client import build_grounded_message, format_matches, retrieve_matches
from ptt_chat import (
    apply_ptt_direct_response_instruction,
    apply_spoken_cadence,
    is_storytelling_request,
    ptt_reasoning_effort,
    storytelling_needs_grounding,
)
from ptt_rag_route import should_skip_rag
from ptt_wake_normalize import normalize_smedley_ptt_wake
from spoken_projection import (
    STORY_SPEECH_MAX_CHARS,
    STORY_SPEECH_MAX_SENTENCES,
    STORY_SPEECH_TARGET_CHARS,
    project_for_speech,
)
from turn_timing import TurnTiming
from story_playback import StoryPlayback
_active_story_playback = None
from ptt_audio_route import AudioRouteError, AudioRouteManager, fetch_desired_route_from_api
from audio_playback import (
    AudioPlaybackError,
    play_file_to_output,
    play_file_to_verified_system_output,
    verify_system_output_route,
)

# ─── audio / capture config ─────────────────────────────────────────────────
SAMPLE_RATE = 16000
BLOCK_SAMPLES = 512
BLOCK_MS = BLOCK_SAMPLES * 1000 // SAMPLE_RATE
PREROLL_MS = 250
PREROLL_BLOCKS = max(1, PREROLL_MS // BLOCK_MS)
MIN_UTTERANCE_MS = 450
MAX_UTTERANCE_S = 30
PEDAL_DEBOUNCE_MS = 80
POST_TTS_GUARD_MS = 1200
MIN_AUDIO_RMS = 0.0008
MIN_AUDIO_PEAK = 0.004
KEY_LEFT, KEY_CENTER, KEY_RIGHT = 0, 1, 2
ROOM_MIC_LABEL = "fifine Microphone"

WHISPER_URL = "http://127.0.0.1:5001/transcribe"
WHISPER_HEALTH_URL = "http://127.0.0.1:5001/healthz"

# ─── Independent WebUI back-ends (Biggy + Smedley) ──────────────────────────
# Prefer loopback: Tailscale Serve owns the public ports as HTTPS.
COOKIE_DIR = os.path.expanduser("~/.jarvis-ptt")
PEDAL_LOCK_PATH = os.path.join(COOKIE_DIR, "jarvis-pedal.lock")
PASSWORD_FILE = os.environ.get(
    "JARVIS_PTT_PASSWORD_FILE",
    os.path.join(COOKIE_DIR, "webui.password"),
)
CHAT_TIMEOUT_S = int(os.environ.get("JARVIS_PTT_CHAT_TIMEOUT_S", "240"))
PTT_MAX_SESSION_MESSAGES = int(
    os.environ.get("JARVIS_PTT_MAX_SESSION_MESSAGES", "20")
)
PTT_MAX_TOKENS = int(os.environ.get("JARVIS_PTT_MAX_TOKENS", "2048"))

BIGGY_WEBUI = os.environ.get(
    "JARVIS_PTT_BIGGY_WEBUI",
    os.environ.get("JARVIS_PTT_WEBUI", "http://127.0.0.1:8790"),
).rstrip("/")
SMEDLEY_WEBUI = os.environ.get(
    "JARVIS_PTT_SMEDLEY_WEBUI", "http://127.0.0.1:8787"
).rstrip("/")
BIGGY_WORKSPACE = os.environ.get(
    "JARVIS_PTT_BIGGY_WORKSPACE",
    os.environ.get(
        "JARVIS_PTT_WORKSPACE",
        "/Users/rick/.hermes/profiles/biggy/workspace",
    ),
)
# Empty = let Smedley WebUI / gateway choose the default engineering workspace.
SMEDLEY_WORKSPACE = os.environ.get(
    "JARVIS_PTT_SMEDLEY_WORKSPACE",
    "/Users/rick/.hermes/profiles/smedley/workspace",
).strip()

PTT_INSTANCES = {
    "biggy": {
        "label": "Biggy",
        "webui": BIGGY_WEBUI,
        "cookie_file": os.environ.get(
            "JARVIS_PTT_BIGGY_COOKIE_FILE",
            os.path.join(COOKIE_DIR, "cookie-biggy"),
        ),
        "session_file": os.environ.get(
            "JARVIS_PTT_BIGGY_SESSION_FILE",
            os.path.join(COOKIE_DIR, "voice_session-biggy"),
        ),
        "workspace": BIGGY_WORKSPACE,
        "key": KEY_CENTER,
    },
    "smedley": {
        "label": "Smedley",
        "webui": SMEDLEY_WEBUI,
        "cookie_file": os.environ.get(
            "JARVIS_PTT_SMEDLEY_COOKIE_FILE",
            os.path.join(COOKIE_DIR, "cookie-smedley"),
        ),
        "session_file": os.environ.get(
            "JARVIS_PTT_SMEDLEY_SESSION_FILE",
            os.path.join(COOKIE_DIR, "voice_session-smedley"),
        ),
        "workspace": SMEDLEY_WORKSPACE,
        "key": KEY_LEFT,
        # Seed from July-era single-target cookie/session if present.
        "legacy_cookie_file": os.path.join(COOKIE_DIR, "cookie"),
        # Do NOT seed session from legacy voice_session — that SID is glued to
        # /Users/rick/workspace (Jarvis online AGENTS.md). Fresh soul workspace only.
    },
}
KEY_TO_INSTANCE = {
    cfg["key"]: name for name, cfg in PTT_INSTANCES.items()
}
# Compatibility aliases used by a few log strings / older helpers.
WEBUI = BIGGY_WEBUI
PTT_WORKSPACE = BIGGY_WORKSPACE
COOKIE_FILE = PTT_INSTANCES["biggy"]["cookie_file"]
SESS_FILE = PTT_INSTANCES["biggy"]["session_file"]
_WEBUI_TARGET_TAG = "biggy"

# ─── ElevenLabs TTS (active Operator voice with Smedley fallback) ───────────
ELEVENLABS_API_KEY = os.environ.get("ELEVENLABS_API_KEY", "").strip()
if not ELEVENLABS_API_KEY:
    try:
        ELEVENLABS_API_KEY = Path.home().joinpath(".jarvis-ptt/elevenlabs.key").read_text().strip()
    except Exception:
        ELEVENLABS_API_KEY = ""
SMEDLEY_FALLBACK_VOICE_ID = "Bj9UqZbhQsanLzgalpEG"
ELEVENLABS_MODEL = "eleven_turbo_v2_5"
OPERATOR_VOICE_URL = "http://127.0.0.1:5004/operators/active/voice"
ACTIVE_OPERATOR_URL = "http://127.0.0.1:5004/operators/active"
PTT_ACTIVE_SESSION_URL = "http://127.0.0.1:5004/ptt/active-session"
PTT_HEARTBEAT_URL = "http://127.0.0.1:5004/ptt/heartbeat"
OPERATOR_VOICE_CACHE_TTL_S = 30.0
PTT_HEARTBEAT_INTERVAL_S = 10.0
TTS_FALLBACK_VOICE = "Fred"
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
DEFAULT_VOICE_SETTINGS = {
    "stability": 0.72,
    "similarity_boost": 0.82,
    "style": 0.0,
    "use_speaker_boost": True,
    "speed": 0.90,
}
_operator_voice_cache = {"ts": 0.0, "config": None}
_ptt_completion_generation = 0
_ptt_phase = "idle"
_last_audio_fault = ""

# ─── state ──────────────────────────────────────────────────────────────────
preroll_ring = deque(maxlen=PREROLL_BLOCKS)
utterance_buf = []
press_t0 = 0.0
turn_q = Queue()
shutdown_flag = threading.Event()
capture_active = threading.Event()
speech_cancelled = threading.Event()
state_lock = threading.Lock()
hid_lock = threading.Lock()
playback_stop = threading.Event()
playback_thread = None
playback_lock = threading.Lock()
output_keepalive_ready = threading.Event()
output_keepalive_lock = threading.Lock()
output_keepalive_fault = "starting"
speaking_active = threading.Event()
post_tts_guard_until = 0.0
active_turn_id = None
route_mgr = None

http_sessions = {name: requests.Session() for name in PTT_INSTANCES}
session_ids = {name: None for name in PTT_INSTANCES}
session_from_browser = {name: False for name in PTT_INSTANCES}
# Compatibility mirrors for Biggy (older helpers / logs).
session = http_sessions["biggy"]
SESSION_ID = None
SESSION_FROM_BROWSER = False
SESSION_TARGET = "biggy"
active_ptt_instance = None
_last_heartbeat_instance = "biggy"
ptt_key_is_down = {KEY_LEFT: False, KEY_CENTER: False}
ptt_key_capture_accepted = {KEY_LEFT: False, KEY_CENTER: False}
last_ptt_key_edge_at = {KEY_LEFT: 0.0, KEY_CENTER: 0.0}
# legacy single-key names kept for any residual references
center_is_down = False
center_capture_accepted = False
last_center_edge_at = 0.0


# Owner-local native Chief handoff. Construction is inert; no state read or device action.
_chief_call_store = ChiefCallStore()
_chief_call_generation = str(os.getpid()) + ':' + uuid.uuid4().hex
_chief_left_lock = threading.Lock()
_chief_left_down = False
_chief_left_press_at = 0.0
_chief_right_down = False
_chief_right_press_at = 0.0
_chief_right_owned = False
_chief_pending_start = None

def _chief_call_busy_reason():
    if capture_active.is_set() or center_is_down:
        return "biggy_capture_active"
    if speaking_active.is_set():
        return "biggy_speech_active"
    if active_ptt_instance is not None or not turn_q.empty():
        return "biggy_turn_pending"
    thread = playback_thread
    if (thread is not None and thread.is_alive()) or _active_story_playback is not None or not _filler_done.is_set():
        return "biggy_playback_pending"
    with _center_turns_lock:
        if _center_turns:
            return "biggy_center_pending"
    return ""

def _chief_clear_preroll():
    with state_lock:
        preroll_ring.clear()

_chief_custody = PedalCustody(_chief_call_store, _chief_call_generation, _chief_call_busy_reason, _chief_clear_preroll)

def _chief_call_tick(input_open):
    try:
        return _chief_custody.tick(input_open=input_open)
    except Exception as error:
        structured_log("chief_call_audio_hold", reason=type(error).__name__)
        return False  # Broken custody never silently re-arms the microphone.

def _chief_call_output_tick(output_open):
    try:
        return _chief_custody.output_tick(output_open=output_open)
    except Exception as error:
        structured_log("chief_call_output_hold", reason=type(error).__name__)
        return False

def _chief_call_reopen_failed():
    try:
        state = _chief_call_store.snapshot()
        if state["phase"] == "reacquiring":
            _chief_call_store.mark_uncertain(state["request_id"], "microphone_reopen_failed")
    except Exception:
        pass

def _chief_left_edge(state):
    global _chief_left_down, _chief_left_press_at, _chief_pending_start
    now = time.monotonic()
    with _chief_left_lock:
        if bool(state) == _chief_left_down:return
        _chief_left_down=bool(state)
        if not state or (now-_chief_left_press_at)*1000<PEDAL_DEBOUNCE_MS:return
        _chief_left_press_at=now
        if _chief_pending_start is not None:return
        event={"schema":"chief.native-call-wake.v2","request_id":str(uuid.uuid4()),
               "generation":_chief_call_generation,"issued_at_ms":int(time.time()*1000)}
        _chief_pending_start=event
    def request():
        global _chief_pending_start
        try:
            _chief_call_event("wake",event)
        except Exception as error:
            structured_log("chief_call_refused",reason=type(error).__name__)
        finally:
            with _chief_left_lock:
                if _chief_pending_start is event:_chief_pending_start=None
    threading.Thread(target=request,daemon=True,name="chief-call-request").start()

def _chief_call_event(action,event):
    # One existing direct-owner request; no reservation before the canonical server admission.
    with requests.Session() as wake:
        wake.trust_env=False
        response=wake.post("http://127.0.0.1:8790/api/chief-gui/call/"+action,
            headers={"Origin":"http://127.0.0.1:8790","Content-Type":"application/json"},
            json=event,timeout=5.0,allow_redirects=False)
        if response.status_code not in (200,202):raise HandoffError("Chief coordinator refused event")
        return response.json()

def _chief_right_edge(state):
    global _chief_right_down,_chief_right_press_at,_chief_right_owned
    now=time.monotonic()
    with _chief_left_lock:
        if bool(state)==_chief_right_down:return _chief_right_owned
        _chief_right_down=bool(state)
        if not state:
            owned=_chief_right_owned;_chief_right_owned=False;return owned
        if (now-_chief_right_press_at)*1000<PEDAL_DEBOUNCE_MS:
            try:owned=bool(_chief_pending_start) or _chief_call_store.peek().get('phase') not in ('idle','refused')
            except Exception:owned=True
            _chief_right_owned=owned;return owned
        _chief_right_press_at=now
        pending=_chief_pending_start
        try:current=_chief_call_store.peek()
        except Exception:
            _chief_right_owned=True
            structured_log("chief_end_unavailable",reason="custody_unreadable")
            return True
        phase=current.get("phase")
        if pending:
            rid=pending["request_id"]
        elif phase in ("requested","releasing","mic_released","native_dispatching","native_dispatched","active","ending"):
            rid=current["request_id"]
        elif phase not in ("idle","refused"):
            _chief_right_owned=True
            structured_log("chief_end_unavailable",reason="call_not_commandable")
            return True
        else:
            _chief_right_owned=False;return False
        _chief_right_owned=True
        event={"schema":"chief.native-call-end.v2","request_id":rid,"generation":_chief_call_generation,
               "issued_at_ms":int(time.time()*1000)}
    def end():
        try:_chief_call_event("end",event)
        except Exception as error:structured_log("chief_end_unavailable",reason=type(error).__name__)
    threading.Thread(target=end,daemon=True,name="chief-call-end").start()
    return True


def ts():
    return datetime.now().strftime("%H:%M:%S")


def structured_log(event, **fields):
    payload = {"event": event, **fields}
    print(f"[{ts()}] PTT_EVENT {json.dumps(payload, sort_keys=True, default=str)}")


def _new_turn_id():
    return f"ptt-{datetime.now().strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}"


def _capture_block_reason(now=None):
    now = time.monotonic() if now is None else now
    if speaking_active.is_set():
        return "tts_active"
    if now < post_tts_guard_until:
        return "post_tts_guard"
    return ""


def _begin_speech_guard(turn_id):
    speaking_active.set()
    with state_lock:
        preroll_ring.clear()
    structured_log("tts_begin", turn_id=turn_id)


def _end_speech_guard(turn_id, outcome="complete"):
    global post_tts_guard_until
    with state_lock:
        preroll_ring.clear()
        post_tts_guard_until = time.monotonic() + (POST_TTS_GUARD_MS / 1000.0)
    speaking_active.clear()
    route = route_mgr.heartbeat_fields().get("active_route") if route_mgr else None
    if route == "headset":
        route_mgr.reopen_requested.set()
        structured_log("mic_reopen_requested", turn_id=turn_id, reason="headset_tts_complete")
    structured_log(
        "tts_end",
        turn_id=turn_id,
        outcome=outcome,
        post_guard_ms=POST_TTS_GUARD_MS,
        route=route,
    )


def transcript_confidence_rejection(stt, rms, peak):
    segments = stt.get("segments") or []
    no_speech_values = [s.get("no_speech_prob") for s in segments if s.get("no_speech_prob") is not None]
    logprob_values = [s.get("avg_logprob") for s in segments if s.get("avg_logprob") is not None]
    no_speech = (sum(no_speech_values) / len(no_speech_values)) if no_speech_values else None
    avg_logprob = (sum(logprob_values) / len(logprob_values)) if logprob_values else None
    reason = ""
    if rms < MIN_AUDIO_RMS or peak < MIN_AUDIO_PEAK:
        reason = "low_acoustic_energy"
    elif no_speech is not None and no_speech >= 0.75:
        reason = "whisper_no_speech"
    elif avg_logprob is not None and avg_logprob <= -1.2:
        reason = "whisper_low_confidence"
    return reason, no_speech, avg_logprob



def _speak_volume() -> float:
    """Shared afplay gain with /speak (~/.jarvis_speak_volume)."""
    try:
        v = float(Path.home().joinpath(".jarvis_speak_volume").read_text().strip())
        return max(0.0, min(1.0, v))
    except Exception:
        return 0.3


def _output_muted() -> bool:
    """Read the shared route-plane mute without importing its sibling module."""
    try:
        payload = json.loads(Path.home().joinpath(".jarvis-ptt", "audio_route.json").read_text())
        return bool(payload.get("output_muted", False))
    except Exception:
        return False

def _stop_playback_locked():
    """Stop routed playback. Caller must hold playback_lock."""
    global playback_thread
    playback_stop.set()
    thread = playback_thread
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
    playback_stop.clear()
    playback_thread = None


def stop_active_speech(status="speech stopped"):
    """Stop local TTS playback and suppress pending speech for the current turn.

    Does not cancel Biggy/WebUI chat, session, answer text, or retrieval context.
    Also stops chat/auto-read /speak playback on the RAG sidecar (separate afplay plane).
    """
    global _active_story_playback
    speech_cancelled.set()
    if _active_story_playback is not None:
        story = _active_story_playback
        _active_story_playback = None
        story.cancel()
        _end_speech_guard(getattr(story, "turn_id", None), "cancelled")
    with playback_lock:
        _stop_playback_locked()
    try:
        requests.post("http://127.0.0.1:5004/speak/stop", json={}, timeout=1.5)
    except Exception:
        pass
    post_ptt_heartbeat("idle")
    print(f"[{ts()}] {status}")


def clear_speech_suppression():
    """Allow the next turn's answer to speak normally."""
    speech_cancelled.clear()


# ─── retrieval-only RAG API client ─────────────────────────────────────────
RAG_RETRIEVE_URL = "http://127.0.0.1:5004/rag/retrieve"
RAG_TOPK = 5
RAG_SNIPPET_CHARS = 220     # compact — keep the chat bubble readable


def retrieve(query):
    """Return compact 'source — snippet' lines for the query, or '' on failure."""
    try:
        matches = retrieve_matches(
            query,
            url=RAG_RETRIEVE_URL,
            timeout=3.0,
            topk=RAG_TOPK,
            snippet_chars=RAG_SNIPPET_CHARS,
        )
        return format_matches(matches)
    except Exception as e:
        print(f"[{ts()}] retrieve error: {type(e).__name__}: {e}")
        return ""


# ─── WebUI auth / session / chat (per instance) ─────────────────────────────
def _cfg(instance):
    try:
        return PTT_INSTANCES[instance]
    except KeyError as exc:
        raise RuntimeError(f"unknown PTT instance: {instance}") from exc


def _http(instance):
    return http_sessions[instance]


def _sync_compat_mirrors(instance="biggy"):
    """Keep legacy globals pointed at Biggy for any residual call sites."""
    global session, SESSION_ID, SESSION_FROM_BROWSER, SESSION_TARGET
    session = http_sessions["biggy"]
    SESSION_ID = session_ids.get("biggy")
    SESSION_FROM_BROWSER = bool(session_from_browser.get("biggy"))
    SESSION_TARGET = instance if instance in PTT_INSTANCES else "biggy"


def _status(instance):
    try:
        return _http(instance).get(_cfg(instance)["webui"] + "/api/auth/status", timeout=5).json()
    except Exception:
        return {}


def _seed_legacy_file(target, legacy):
    if not target or not legacy:
        return
    if os.path.isfile(target):
        return
    if not os.path.isfile(legacy):
        return
    try:
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(legacy, "r", encoding="utf-8") as src, open(target, "w", encoding="utf-8") as dst:
            dst.write(src.read())
        try:
            os.chmod(target, 0o600)
        except Exception:
            pass
        print(f"[{ts()}] Seeded {os.path.basename(target)} from legacy {os.path.basename(legacy)}")
    except Exception as e:
        print(f"[{ts()}] WARN: could not seed {target}: {type(e).__name__}: {e}")


def _load_cached_cookie(instance):
    cfg = _cfg(instance)
    _seed_legacy_file(cfg["cookie_file"], cfg.get("legacy_cookie_file"))
    try:
        with open(cfg["cookie_file"]) as f:
            val = f.read().strip()
        if val:
            _http(instance).cookies.set("hermes_session", val)
            return True
    except Exception:
        pass
    return False


def _clear_hermes_session_cookies(instance):
    jar = _http(instance).cookies
    for cookie in list(jar):
        if cookie.name != "hermes_session":
            continue
        try:
            jar.clear(domain=cookie.domain, path=cookie.path, name=cookie.name)
        except (KeyError, ValueError):
            pass


def _save_cookie(instance):
    jar = _http(instance).cookies
    values = [
        cookie.value
        for cookie in jar
        if cookie.name == "hermes_session" and cookie.value
    ]
    val = values[-1] if values else None
    if not val:
        return
    path = _cfg(instance)["cookie_file"]
    try:
        os.makedirs(COOKIE_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(val)
        os.chmod(path, 0o600)
    except Exception as e:
        print(f"[{ts()}] WARN: could not cache cookie ({instance}): {e}")


def _read_password_candidates():
    candidates = []
    env_pw = os.environ.get("JARVIS_PTT_WEBUI_PASSWORD", "").strip()
    if env_pw:
        candidates.append(env_pw)
    try:
        if os.path.isfile(PASSWORD_FILE):
            mode = os.stat(PASSWORD_FILE).st_mode & 0o777
            if mode & 0o077:
                print(
                    f"[{ts()}] WARN: refusing world/group-readable password file "
                    f"{PASSWORD_FILE} (mode {oct(mode)}); chmod 600 required"
                )
            else:
                val = open(PASSWORD_FILE, "r", encoding="utf-8").read().strip()
                if val:
                    candidates.append(val)
    except Exception as e:
        print(f"[{ts()}] WARN: could not read password file: {type(e).__name__}: {e}")
    return candidates


def _gui_password_prompt(instance):
    cfg = _cfg(instance)
    try:
        script = (
            f'display dialog "{cfg["label"]} WebUI access password (PTT pedal):" '
            'default answer "" with hidden answer '
            'buttons {"Cancel", "OK"} default button "OK" '
            f'with title "jarvis-pedal → {cfg["webui"]}"'
        )
        out = subprocess.check_output(
            ["osascript", "-e", script],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=300,
        )
        marker = "text returned:"
        if marker in out:
            return out.split(marker, 1)[1].rstrip("\n")
    except subprocess.CalledProcessError:
        return None
    except Exception as e:
        print(f"[{ts()}] WARN: GUI password prompt failed: {type(e).__name__}: {e}")
    return None



def _direct_loopback_webui(url):
    host = str(url or "").split("://", 1)[-1].split("/", 1)[0]
    if host.count(":") == 1:
        host = host.rsplit(":", 1)[0]
    return host.lower() in {"127.0.0.1", "::1", "localhost"}


def ensure_login(instance):
    cfg = _cfg(instance)
    webui = cfg["webui"]
    if _direct_loopback_webui(webui):
        print(f"[{ts()}] {cfg['label']} direct loopback; local socket trust, no password.")
        return
    st = _status(instance)
    if not st.get("auth_enabled", True):
        print(f"[{ts()}] {cfg['label']} WebUI auth disabled — no login needed.")
        return
    if _load_cached_cookie(instance) and _status(instance).get("logged_in"):
        print(f"[{ts()}] Reusing cached {cfg['label']} WebUI session ({webui}).")
        return
    _clear_hermes_session_cookies(instance)

    def _try_password(pw, source):
        if not pw:
            return False
        r = _http(instance).post(webui + "/api/auth/login", json={"password": pw}, timeout=10)
        if r.status_code == 200:
            _save_cookie(instance)
            print(f"[{ts()}] Logged in to {cfg['label']} via {source}. Cookie cached.")
            return True
        if r.status_code == 429:
            print(f"[{ts()}] {cfg['label']} rate limited (5/min). Waiting 60s...")
            time.sleep(60)
            return False
        print(f"[{ts()}] {cfg['label']} login failed via {source} ({r.status_code}).")
        return False

    for pw in _read_password_candidates():
        if _try_password(pw, "password-file/env"):
            return

    gui_pw = _gui_password_prompt(instance)
    if _try_password(gui_pw, "GUI prompt"):
        return

    if not sys.stdin.isatty():
        print(f"[{ts()}] Could not authenticate to {webui} (non-interactive).")
        print(
            f"[{ts()}] Write the WebUI password to {PASSWORD_FILE} "
            "(chmod 600), then: launchctl kickstart -k gui/$(id -u)/com.flabo.smedley.jarvis-pedal"
        )
        sys.exit(1)

    for _ in range(3):
        try:
            pw = getpass.getpass(f"{cfg['label']} WebUI Access Password ({webui}): ")
        except (EOFError, KeyboardInterrupt):
            print(); sys.exit(1)
        if _try_password(pw, "tty"):
            return
    print(f"[{ts()}] Could not authenticate to {webui}. Exiting.")
    sys.exit(1)


def ensure_all_logins():
    for name in ("biggy", "smedley"):
        ensure_login(name)


def _create_session(instance):
    r = _http(instance).post(_cfg(instance)["webui"] + "/api/session/new", json={}, timeout=20)
    r.raise_for_status()
    return r.json()["session"]["session_id"]


def _short_session_id(sid):
    value = (sid or "").strip()
    if len(value) <= 8:
        return value
    return value[:8]


def _session_metadata(instance, sid):
    try:
        r = _http(instance).get(
            _cfg(instance)["webui"] + "/api/session",
            params={"session_id": sid, "messages": 0, "resolve_model": 0},
            timeout=10,
        )
        if r.status_code == 404:
            return False, None
        if r.status_code == 200:
            meta = r.json().get("session") or {}
            count = meta.get("message_count")
            return True, count if isinstance(count, int) else None
    except Exception:
        pass
    return None, None


def _validate_hermes_session(instance, sid):
    return _session_metadata(instance, sid)[0]


def _session_workspace(instance, sid):
    """Return workspace path for a session, or '' if unknown."""
    try:
        r = _http(instance).get(
            _cfg(instance)["webui"] + "/api/session",
            params={"session_id": sid, "messages": 0, "resolve_model": 0},
            timeout=10,
        )
        if r.status_code != 200:
            return ""
        meta = r.json().get("session") or {}
        return str(meta.get("workspace") or "").strip()
    except Exception:
        return ""



def _save_session_id(instance, sid):
    session_ids[instance] = sid
    path = _cfg(instance)["session_file"]
    try:
        os.makedirs(COOKIE_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(sid)
    except Exception as e:
        print(f"[{ts()}] WARN: could not persist session id ({instance}): {e}")
    if instance == "biggy":
        _sync_compat_mirrors(instance)


def _replace_stale_session(instance, old_sid, reason="stale"):
    new_sid = _create_session(instance)
    _save_session_id(instance, new_sid)
    print(
        f"[{ts()}] PTT self-heal ({instance}): replaced {reason} session "
        f"{_short_session_id(old_sid)} -> {_short_session_id(new_sid)}"
    )
    return new_sid


def _rotate_if_context_exhausted(instance, sid, message_count):
    if PTT_MAX_SESSION_MESSAGES <= 0 or not isinstance(message_count, int):
        return sid
    if session_from_browser.get(instance):
        return sid
    if message_count < PTT_MAX_SESSION_MESSAGES:
        return sid
    new_sid = _create_session(instance)
    _save_session_id(instance, new_sid)
    print(
        f"[{ts()}] PTT context rotation ({instance}): {_short_session_id(sid)} "
        f"({message_count} messages) -> {_short_session_id(new_sid)}"
    )
    return new_sid


def load_or_create_session(instance):
    cfg = _cfg(instance)
    _seed_legacy_file(cfg["session_file"], cfg.get("legacy_session_file"))
    try:
        with open(cfg["session_file"]) as f:
            sid = f.read().strip()
        if sid:
            session_ids[instance] = sid
            if instance == "biggy":
                _sync_compat_mirrors(instance)
            return sid
    except Exception:
        pass
    sid = _create_session(instance)
    _save_session_id(instance, sid)
    return sid


def fetch_active_browser_session(instance):
    try:
        resp = requests.get(
            PTT_ACTIVE_SESSION_URL,
            params={"instance": instance},
            timeout=1.5,
        )
        if resp.status_code != 200:
            return ""
        data = resp.json()
        if not data.get("linked"):
            return ""
        return (data.get("session_id") or "").strip()
    except Exception:
        return ""


def resolve_session_for_turn(instance, timing=None):
    """Prefer the visible browser session for this instance; else voice session."""
    if timing is not None:
        timing.mark("session_start")
    browser_sid = fetch_active_browser_session(instance)
    if browser_sid:
        validity = _validate_hermes_session(instance, browser_sid)
        if validity is False:
            browser_sid = ""
        elif validity is None:
            # Inconclusive — keep it; WebUI /api/chat will self-heal on 404.
            pass
        # Smedley PTT must stay on the soul workspace — never adopt a browser
        # tab that is still glued to /Users/rick/workspace (Jarvis online AGENTS).
        if browser_sid and instance == "smedley":
            desired = (_cfg(instance).get("workspace") or "").rstrip("/")
            actual = _session_workspace(instance, browser_sid).rstrip("/")
            if desired and actual and actual != desired:
                print(
                    f"[{ts()}] Ignoring browser session {browser_sid} "
                    f"(workspace {actual} != {desired})"
                )
                browser_sid = ""
    session_from_browser[instance] = bool(browser_sid)
    if browser_sid:
        if browser_sid != session_ids.get(instance):
            _save_session_id(instance, browser_sid)
            print(
                f"[{ts()}] Adopted visible { _cfg(instance)['label'] } browser session: "
                f"{browser_sid}"
            )
        if timing is not None:
            timing.mark("session_end")
        return session_ids[instance]
    if not session_ids.get(instance):
        load_or_create_session(instance)
    if timing is not None:
        timing.mark("session_end")
    return session_ids[instance]



def post_ptt_heartbeat(phase, session_id=None, report_completion=False, instance=None):
    """Publish pedal liveness/phase to the loopback PTT bridge."""
    global _ptt_phase, _ptt_completion_generation, _last_audio_fault
    global _last_heartbeat_instance, active_ptt_instance
    phase = (phase or "idle").strip().lower()
    inst = instance or active_ptt_instance or _last_heartbeat_instance
    if inst in PTT_INSTANCES:
        _last_heartbeat_instance = inst
    audio_fault = ""
    if phase in {"idle", "speaking"} and route_mgr is not None:
        fields = route_mgr.heartbeat_fields()
        if fields.get("active_route") == "room":
            output_index = route_mgr.active_output_index()
            try:
                if output_index is None:
                    raise AudioPlaybackError("no routed output device")
                verify_system_output_route(output_index, sd_module=sd)
            except AudioPlaybackError as exc:
                audio_fault = str(exc)
                phase = "error"
        if not audio_fault and not output_keepalive_ready.is_set():
            with output_keepalive_lock:
                audio_fault = output_keepalive_fault or "output keepalive unavailable"
            phase = "error"
    if audio_fault != _last_audio_fault:
        structured_log(
            "audio_fault" if audio_fault else "audio_fault_cleared",
            reason=audio_fault or _last_audio_fault,
        )
        _last_audio_fault = audio_fault
    _ptt_phase = phase
    payload = {"phase": phase, "instance": inst}
    sid = (session_id or session_ids.get(inst) or "").strip()
    if sid:
        payload["session_id"] = sid
    if report_completion:
        _ptt_completion_generation += 1
        payload["completion_generation"] = _ptt_completion_generation
        payload["completion_timestamp"] = time.time()
    if route_mgr is not None:
        fields = route_mgr.heartbeat_fields()
        if isinstance(fields, dict):
            payload.update(fields)
    try:
        requests.post(PTT_HEARTBEAT_URL, json=payload, timeout=1.5)
    except Exception as e:
        print(f"[{ts()}] PTT heartbeat error: {type(e).__name__}: {e}")


def ptt_heartbeat_worker():
    while not shutdown_flag.is_set():
        if _output_muted():
            if playback_thread is not None and playback_thread.is_alive():
                playback_stop.set()
            if _active_story_playback is not None:
                _active_story_playback.cancel()
        post_ptt_heartbeat(_ptt_phase)
        shutdown_flag.wait(PTT_HEARTBEAT_INTERVAL_S)


def _post_chat(instance, msg, *, reasoning_effort=None, display_message=None):
    """POST to the instance WebUI so dialogs persist on that board.

    Explicit A.R.G.U.S. handoffs use the existing background chat endpoint.
    That endpoint persists the owner prompt and immediate acknowledgement,
    then publishes the governed n8n result without holding the microphone
    turn open for the entire route/tool/TTS lifecycle.
    """
    cfg = _cfg(instance)
    sid = session_ids.get(instance)
    payload = {"session_id": sid, "message": msg}
    if reasoning_effort:
        payload["reasoning_effort"] = reasoning_effort
    if display_message is not None:
        payload["display_message"] = display_message
    # Physical PTT owns server-side ack/final TTS on both Biggy and Smedley sync paths.
    payload["ptt_owned_tts"] = True
    payload["voice_transport"] = "jarvis_physical_pedal"
    if PTT_MAX_TOKENS > 0:
        payload["max_tokens"] = PTT_MAX_TOKENS
    workspace = (cfg.get("workspace") or "").strip()
    if workspace:
        payload["workspace"] = workspace
    endpoint = "/api/chat"
    stream_story = False
    if stream_story:
        payload["stream_story"] = True
    return _http(instance).post(
        cfg["webui"] + endpoint, json=payload, timeout=CHAT_TIMEOUT_S,
        stream=stream_story,
    )



def fetch_active_operator_instructions():
    """Return the active Operator's behavior contract without blocking a turn."""
    try:
        response = requests.get(ACTIVE_OPERATOR_URL, timeout=0.75)
        if response.status_code != 200:
            return ""
        data = response.json()
        instructions = data.get("personality_instructions")
        return instructions.strip() if isinstance(instructions, str) else ""
    except Exception:
        return ""


def apply_operator_instructions(message):
    instructions = fetch_active_operator_instructions()
    if not instructions:
        return message
    return f"{message}\n\nActive Operator behavior:\n{instructions}"



def _consume_story_stream(response, timing, instance):
    """One text stream, one ordered speech pipeline; never replay a partial story."""
    global _active_story_playback
    if _active_story_playback is not None:
        _active_story_playback.cancel()
    sid = session_ids.get(instance)
    turn_id = getattr(timing, "turn_id", None)
    started = timing.marks["turn_start"] if timing is not None else time.monotonic()
    config = resolve_active_voice_config()
    final = {}
    began_guard = False

    def metrics():
        values = {}
        if timing is not None:
            elapsed = timing._delta("stt_start", "stt_end")
            if elapsed is not None:
                values["transcription_ms"] = round(elapsed * 1000)
        if pipeline.first_segment_at is not None:
            values["first_segment_ms"] = round((pipeline.first_segment_at - started) * 1000)
        if pipeline.first_prepare_ms is not None:
            values["speech_prepare_ms"] = pipeline.first_prepare_ms
        if pipeline.first_playback_at is not None:
            values["first_playback_ms"] = round((pipeline.first_playback_at - started) * 1000)
        request_id = (final.get("voice_timing") or {}).get("request_id")
        if request_id and values:
            try:
                _http(instance).post(_cfg(instance)["webui"] + "/api/chat/voice-timing",
                    json={"session_id": sid, "request_id": request_id, "timing": values}, timeout=2)
            except Exception:
                pass  # Diagnostic failure must not replay or stop speech.
        return values

    def prepare(text, cancelled):
        if cancelled.is_set() or speech_cancelled.is_set() or _output_muted():
            cancelled.set()
            return None
        spoken = apply_spoken_cadence(text.strip(), storytelling=True)
        path = None
        deadline = time.monotonic() + 20
        try:
            with requests.post(f"https://api.elevenlabs.io/v1/text-to-speech/{config['voice_id']}",
                json={"text": spoken, "model_id": config["model"],
                      "voice_settings": build_elevenlabs_voice_settings(None)},
                headers={"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json", "Accept": "audio/mpeg"},
                timeout=(3, 10), stream=True) as audio:
                audio.raise_for_status()
                with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
                    path = f.name
                    for chunk in audio.iter_content(chunk_size=4096):
                        if cancelled.is_set() or speech_cancelled.is_set() or _output_muted():
                            cancelled.set()
                            _unlink_quiet(path)
                            return None
                        if time.monotonic() > deadline:
                            raise TimeoutError("Story speech preparation deadline")
                        if chunk:
                            f.write(chunk)
            return path
        except Exception:
            if path:
                _unlink_quiet(path)
            raise

    def play(path, cancelled, on_started):
        nonlocal began_guard
        while not _filler_done.wait(.1):
            if cancelled.is_set():
                return
        if cancelled.is_set() or speech_cancelled.is_set() or _output_muted():
            cancelled.set()
            return
        if not began_guard:
            _begin_speech_guard(turn_id)
            began_guard = True
        device = route_mgr.active_output_index() if route_mgr else None
        if device is None:
            raise AudioPlaybackError("no routed story output")
        post_ptt_heartbeat("speaking", instance=instance)
        def launched(wall_time):
            on_started(wall_time)
            structured_log("story_playback_begin", turn_id=turn_id,
                first_playback_ms=round((pipeline.first_playback_at - started) * 1000))
            if final:
                metrics()
        play_file_to_verified_system_output(path, device, sd_module=sd,
            stop_event=cancelled, volume=_speak_volume(), on_playback_started=launched)

    def done(error):
        if _active_story_playback is pipeline:
            values = metrics()
            structured_log("story_playback_end", turn_id=turn_id, error=error, **values)
            if began_guard:
                _end_speech_guard(turn_id, "error" if error else "complete")
            post_ptt_heartbeat("error" if error else "idle", instance=instance)

    pipeline = StoryPlayback(prepare, play, _unlink_quiet, on_done=done)
    pipeline.turn_id = turn_id
    _active_story_playback = pipeline
    try:
        with response:
            for line in response.iter_lines(chunk_size=1):
                if not line:
                    continue
                event = json.loads(line)
                if event.get("type") == "delta":
                    pipeline.feed(event["seq"], event["text"])
                elif event.get("type") == "final":
                    final.update(event["data"])
                    pipeline.finish()
                    metrics()
                    post_ptt_heartbeat("error" if pipeline.error else ("speaking" if not pipeline.done.is_set() else "idle"),
                        report_completion=True, instance=instance)
                    return
                elif event.get("type") == "error":
                    raise RuntimeError("Story stream interrupted")
        raise RuntimeError("Story stream ended without a complete answer")
    except Exception:
        pipeline.cancel()
        if _active_story_playback is pipeline:
            _active_story_playback = None
            if began_guard:
                _end_speech_guard(turn_id, "error")
        raise


def _is_named_rag_prompt(text):
    value = str(text or "")
    return bool(re.search(r"(?i)\b(?:ask(?:ed|ing)?|have|tell|get(?:ting)?|need)\s+(?:smedley|argus)\b|^\s*(?:hey\s+)?(?:smedley|argus)\b", value)
                and re.search(r"(?i)\b(?:rag|manual|document|schematic|wiring|drawing|pinout)\b", value))



def _biggy_server_owns_final_voice(data):
    """Fail-closed: never let pedal Austin speak authoritative ARGUS/server-owned finals."""
    if not isinstance(data, dict):
        return False
    if data.get("ask_jarvis_hard_bind") or data.get("argus_speech_failed"):
        return True
    if data.get("tts_server_queued") or data.get("tts_final_queued"):
        return True
    if str(data.get("tts_owner") or "") == "server_argus_alistar":
        return True
    for key in ("voice_personality", "dialog_speaker", "assistant_identity", "response_actor"):
        if str(data.get(key) or "").strip().lower() == "argus":
            return True
    session = data.get("session")
    if isinstance(session, dict):
        messages = session.get("messages") or []
        if isinstance(messages, list) and messages:
            row = messages[-1]
            if isinstance(row, dict) and row.get("role") == "assistant":
                if row.get("argus_speech_failed") or row.get("_tts_final_server_queued") or row.get("argus_server_owned"):
                    return True
                row_actor = str(
                    row.get("assistant_identity")
                    or row.get("voice_personality")
                    or row.get("dialog_speaker")
                    or row.get("response_actor")
                    or ""
                ).lower()
                if row_actor == "argus":
                    return True
    return False


def ask_webui(text, *, instance, timing=None, skip_rag=False):
    """Question leads (so the WebUI titles/shows it); compact library matches follow."""
    # Core owns evidence for explicit handoffs; local RAG only delays its ack.
    if instance == "biggy":
        skip_rag = True
    else:
        skip_rag = skip_rag or (_is_named_rag_prompt(text))
    resolve_session_for_turn(instance, timing)
    if timing is not None:
        timing.rag_skipped = bool(skip_rag)
    reasoning_effort = ptt_reasoning_effort(skip_rag=skip_rag)
    if timing is not None:
        timing.reasoning_effort = reasoning_effort
    if skip_rag:
        ctx = ""
    else:
        if timing is not None:
            timing.mark("rag_start")
        ctx = retrieve(text)
        if timing is not None:
            timing.mark("rag_end")
    storytelling = is_storytelling_request(text) if instance != "biggy" else False
    msg = apply_operator_instructions(
        apply_ptt_direct_response_instruction(
            build_grounded_message(text, ctx), storytelling=storytelling
        )
    )
    display_message = (text or "").strip()
    if timing is not None:
        timing.mark("hermes_start")

    def _emit_processing_heartbeat():
        post_ptt_heartbeat(
            "processing",
            session_id=session_ids.get(instance),
            instance=instance,
        )

    sid = session_ids.get(instance)
    if sid:
        validity, message_count = _session_metadata(instance, sid)
        if validity is False:
            session_ids[instance] = _replace_stale_session(instance, sid)
        elif validity is True:
            session_ids[instance] = _rotate_if_context_exhausted(
                instance, sid, message_count
            )
    _emit_processing_heartbeat()
    chat_retried = False
    try:
        r = _post_chat(
            instance,
            msg,
            reasoning_effort=reasoning_effort,
            display_message=display_message,
        )
    except requests.exceptions.ReadTimeout:
        session_ids[instance] = _replace_stale_session(
            instance, session_ids.get(instance), reason="timed-out"
        )
        raise
    if not chat_retried:
        if r.status_code == 404:
            attempted = session_ids.get(instance)
            session_ids[instance] = _replace_stale_session(instance, attempted)
            _emit_processing_heartbeat()
            chat_retried = True
            r = _post_chat(
                instance,
                msg,
                reasoning_effort=reasoning_effort,
                display_message=display_message,
            )
        elif r.status_code == 500:
            validity = _validate_hermes_session(instance, session_ids.get(instance))
            if validity is False:
                attempted = session_ids.get(instance)
                session_ids[instance] = _replace_stale_session(instance, attempted)
                _emit_processing_heartbeat()
                chat_retried = True
                r = _post_chat(
                    instance,
                    msg,
                    reasoning_effort=reasoning_effort,
                    display_message=display_message,
                )
    r.raise_for_status()
    if "application/x-ndjson" in r.headers.get("Content-Type", ""):
        _consume_story_stream(r, timing, instance)
        if timing is not None:
            timing.mark("hermes_end")
            timing.story_streamed = True
        return None, None
    data = r.json()
    if not isinstance(data, dict):
        data = {}
    # ARGUS hard-bind owns Austin + Alistar on the server. The background route
    # returns immediately after persistence; browser session polling paints the
    # governed final and cards when n8n completes. Never create a second pedal
    # speech cycle while that work continues.
    if instance == "biggy" and _biggy_server_owns_final_voice(data):
        if timing is not None:
            timing.mark("hermes_end")
        _sync_compat_mirrors(instance)
        return None, None
    if data.get("ask_jarvis_hard_bind"):
        if timing is not None:
            timing.mark("hermes_end")
        if instance == "biggy":
            _sync_compat_mirrors(instance)
        return None, None
    answer = (data.get("answer") or "").strip()
    spoken_text = str(data.get("spoken_text") or "").strip()
    if not spoken_text and isinstance(data.get("session"), dict):
        msgs = data["session"].get("messages") or []
        if isinstance(msgs, list):
            for row in reversed(msgs):
                if isinstance(row, dict) and row.get("role") == "assistant":
                    spoken_text = str(row.get("spoken_text") or "").strip()
                    break
    if timing is not None:
        timing.mark("hermes_end")
    if instance == "biggy":
        _sync_compat_mirrors(instance)
        return answer, ""
    return answer, spoken_text


def _validate_voice_id(voice_id):
    value = (voice_id or "").strip()
    if not value or not _VOICE_ID_RE.fullmatch(value):
        return None
    return value


def resolve_active_voice_config():
    """Resolve the active Operator voice from the loopback RAG API."""
    now = time.time()
    cached = _operator_voice_cache.get("config")
    if cached and (now - _operator_voice_cache["ts"]) < OPERATOR_VOICE_CACHE_TTL_S:
        return cached

    try:
        resp = requests.get(OPERATOR_VOICE_URL, timeout=1.5)
        if resp.status_code != 200:
            raise ValueError(f"HTTP {resp.status_code}")
        data = resp.json()
        voice_id = _validate_voice_id(data.get("voice_id"))
        if not voice_id:
            raise ValueError("invalid voice_id")
        model = (data.get("model") or ELEVENLABS_MODEL).strip()
        if not model:
            model = ELEVENLABS_MODEL
        config = {
            "voice_id": voice_id,
            "model": model,
            "display_name": (data.get("display_name") or "Operator").strip() or "Operator",
            "source": "operator-api",
        }
        _operator_voice_cache["ts"] = now
        _operator_voice_cache["config"] = config
        return config
    except Exception:
        return {
            "voice_id": SMEDLEY_FALLBACK_VOICE_ID,
            "model": ELEVENLABS_MODEL,
            "display_name": "Smedley",
            "source": "fallback",
        }


def build_elevenlabs_voice_settings(operator_data=None):
    """Baseline natural voice settings with optional operator overrides when present."""
    settings = dict(DEFAULT_VOICE_SETTINGS)
    if isinstance(operator_data, dict):
        overrides = operator_data.get("voice_settings")
        if isinstance(overrides, dict):
            for key in DEFAULT_VOICE_SETTINGS:
                if key in overrides and overrides[key] is not None:
                    settings[key] = overrides[key]
    return settings


# ─── TTS ────────────────────────────────────────────────────────────────────
def _unlink_quiet(path):
    try:
        os.unlink(path)
    except Exception:
        pass


def say_elevenlabs(text, timing=None, operator_data=None, turn_id=None, cancelled=lambda:False):
    global playback_thread
    if (speech_cancelled.is_set() or cancelled()) or _output_muted():
        post_ptt_heartbeat("idle")
        return
    output_index = route_mgr.active_output_index() if route_mgr is not None else None
    if output_index is None:
        print(f"[{ts()}] TTS playback error: no routed output device", file=sys.stderr)
        structured_log("playback_failed", turn_id=turn_id, reason="no_routed_output")
        post_ptt_heartbeat("error")
        return
    route_name = route_mgr.heartbeat_fields().get("active_route") if route_mgr else None
    _begin_speech_guard(turn_id)
    voice_config = resolve_active_voice_config()
    if timing is not None:
        timing.mark("tts_start")
    tts_url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_config['voice_id']}"
    payload = {
        "text": text,
        "model_id": voice_config["model"],
        "voice_settings": build_elevenlabs_voice_settings(operator_data),
    }
    headers = {"xi-api-key": ELEVENLABS_API_KEY, "Content-Type": "application/json",
               "Accept": "audio/mpeg"}
    try:
        resp = requests.post(
        tts_url, json=payload, headers=headers,
        timeout=(60 if len(text) > 1200 else 20), stream=True,
    )
        resp.raise_for_status()
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            tmppath = f.name
            for chunk in resp.iter_content(chunk_size=4096):
                if (speech_cancelled.is_set() or cancelled()) or _output_muted():
                    _unlink_quiet(tmppath)
                    post_ptt_heartbeat("idle")
                    _end_speech_guard(
                        turn_id,
                        "output_muted_during_generation" if _output_muted() else "cancelled_during_generation",
                    )
                    return
                if chunk:
                    f.write(chunk)
    except Exception:
        _end_speech_guard(turn_id, "generation_error")
        raise
    if timing is not None:
        timing.mark("tts_end")

    with playback_lock:
        if (speech_cancelled.is_set() or cancelled()):
            _unlink_quiet(tmppath)
            post_ptt_heartbeat("idle")
            _end_speech_guard(turn_id, "cancelled_before_playback")
            return
        if _output_muted():
            _unlink_quiet(tmppath)
            post_ptt_heartbeat("idle")
            _end_speech_guard(turn_id, "output_muted_before_playback")
            return
        _stop_playback_locked()

        def _play(path=tmppath, device=output_index, route=route_name):
            global playback_thread
            outcome = "complete"
            try:
                device_info = sd.query_devices(device)
                # Both room and headset use macOS shared afplay after
                # SwitchAudioSource aligns the system default to the route.
                # PortAudio-direct to PRO X was failing (PaMacCore -50) and
                # left operators hearing the room soundbar instead.
                structured_log(
                    "playback_begin",
                    turn_id=turn_id,
                    route=route,
                    device_index=device,
                    device_name=device_info.get("name"),
                    backend="macos_shared",
                )
                play_file_to_verified_system_output(
                    path,
                    device,
                    sd_module=sd,
                    stop_event=__import__('playback_cancel_guard').GuardedStop(playback_stop,cancelled),
                    popen=__import__('playback_cancel_guard').guarded_popen(
                        lambda:speech_cancelled.is_set() or cancelled(), subprocess.Popen, AudioPlaybackError),
                    volume=_speak_volume(),
                )
            except AudioPlaybackError as exc:
                print(f"[{ts()}] TTS playback error: {exc}", file=sys.stderr)
                outcome = "playback_error"
                structured_log(
                    "playback_failed",
                    turn_id=turn_id,
                    route=route,
                    reason=str(exc),
                )
            finally:
                _unlink_quiet(path)
                post_ptt_heartbeat("idle" if outcome == "complete" else "error")
                _end_speech_guard(turn_id, outcome)

        playback_thread = threading.Thread(target=_play, daemon=True)
        playback_thread.start()
    if timing is not None:
        timing.mark("playback_start")


def say_fallback(text):
    if speech_cancelled.is_set() or _output_muted():
        post_ptt_heartbeat("idle")
        return
    if route_mgr is None or route_mgr.active_output_index() is None:
        print(
            f"[{ts()}] macOS say fallback skipped: no routed output device",
            file=sys.stderr,
        )
        post_ptt_heartbeat("idle")
        return
    print(
        f"[{ts()}] macOS say fallback skipped: routed playback requires ElevenLabs audio",
        file=sys.stderr,
    )
    post_ptt_heartbeat("idle")


def say(text, timing=None, *, storytelling=False, turn_id=None, spoken_override=None, cancelled=lambda:False):
    if (speech_cancelled.is_set() or cancelled()) or _output_muted():
        post_ptt_heartbeat("idle")
        return
    if spoken_override and str(spoken_override).strip():
        spoken = str(spoken_override).strip()
    elif storytelling:
        spoken = project_for_speech(
            text,
            target_chars=STORY_SPEECH_TARGET_CHARS,
            max_chars=STORY_SPEECH_MAX_CHARS,
            max_sentences=STORY_SPEECH_MAX_SENTENCES,
            use_full_sentence_budget=True,
        )
    else:
        spoken = project_for_speech(text)
    spoken = apply_spoken_cadence(spoken, storytelling=storytelling)
    if not spoken:
        post_ptt_heartbeat("idle")
        return
    if (speech_cancelled.is_set() or cancelled()):
        post_ptt_heartbeat("idle")
        return
    if ELEVENLABS_API_KEY:
        try:
            say_elevenlabs(spoken, timing=timing, turn_id=turn_id, cancelled=cancelled)
            return
        except Exception as e:
            print(f"[{ts()}] ElevenLabs failed ({type(e).__name__}) — fallback voice")
            if (speech_cancelled.is_set() or cancelled()):
                post_ptt_heartbeat("idle")
                return
    say_fallback(spoken)


# ─── whisper ────────────────────────────────────────────────────────────────
def wav_bytes_from_float32(audio_f32, sr):
    buf = io.BytesIO()
    sf.write(buf, audio_f32, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def check_whisper_daemon():
    try:
        r = requests.get(WHISPER_HEALTH_URL, timeout=3)
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"[{ts()}] FATAL: whisper daemon not reachable: {e}"); sys.exit(1)


def transcribe(audio_f32):
    wav = wav_bytes_from_float32(audio_f32, SAMPLE_RATE)
    r = requests.post(WHISPER_URL, data=wav, headers={"Content-Type": "audio/wav"}, timeout=30)
    r.raise_for_status()
    return r.json()


# ─── audio capture ──────────────────────────────────────────────────────────
def find_mic_device_index(name_substr):
    for i, d in enumerate(sd.query_devices()):
        if d.get("max_input_channels", 0) > 0 and name_substr.lower() in d.get("name", "").lower():
            return i, d
    return None, None


def route_poll_worker():
    while not shutdown_flag.is_set():
        if route_mgr is not None:
            try:
                route_mgr.poll_once()
            except Exception as exc:
                print(f"[{ts()}] Audio route poll error: {type(exc).__name__}: {exc}", file=sys.stderr)
        shutdown_flag.wait(2.0)


def output_keepalive_worker():
    """Keep the selected output stream awake without delaying spoken replies."""
    global output_keepalive_fault
    last_opened = None
    while not shutdown_flag.is_set():
        if not _chief_call_output_tick(False):
            output_keepalive_ready.clear()
            shutdown_flag.wait(0.2)
            continue
        if route_mgr is None:
            shutdown_flag.wait(0.25)
            continue
        output_index = route_mgr.active_output_index()
        route = route_mgr.heartbeat_fields().get("active_route")
        if output_index is None:
            output_keepalive_ready.clear()
            with output_keepalive_lock:
                output_keepalive_fault = "no routed output device"
            shutdown_flag.wait(1.0)
            continue
        try:
            device = sd.query_devices(output_index)
            sample_rate = int(float(device.get("default_samplerate") or 48000))
            channels = min(2, int(device.get("max_output_channels") or 0))
            if channels <= 0:
                raise AudioPlaybackError("selected device is not an output")
            silence = np.zeros((2048, channels), dtype=np.float32)
            with sd.OutputStream(
                device=output_index,
                channels=channels,
                samplerate=sample_rate,
                dtype="float32",
                blocksize=2048,
                latency="high",
            ) as stream:
                stream.write(silence)
                output_keepalive_ready.set()
                with output_keepalive_lock:
                    output_keepalive_fault = ""
                opened = (route, output_index, device.get("name"))
                if opened != last_opened:
                    structured_log(
                        "output_keepalive_ready",
                        route=route,
                        device_index=output_index,
                        device_name=device.get("name"),
                    )
                    last_opened = opened
                while not shutdown_flag.is_set():
                    if not _chief_call_output_tick(True):
                        break
                    if route_mgr.active_output_index() != output_index:
                        break
                    if route_mgr.heartbeat_fields().get("active_route") != route:
                        break
                    # Do not compete with afplay/TTS on Bluetooth — dual streams
                    # clip the last syllable on Poseidon / shared mixer devices.
                    if speaking_active.is_set():
                        time.sleep(0.05)
                        continue
                    stream.write(silence)
            # Separate output ACK only after this own silent stream context exits.
            _chief_call_output_tick(False)
        except Exception as exc:
            _chief_call_reopen_failed()
            output_keepalive_ready.clear()
            with output_keepalive_lock:
                output_keepalive_fault = f"output keepalive failed: {exc}"
            structured_log(
                "output_keepalive_failed",
                route=route,
                device_index=output_index,
                reason=str(exc),
            )
            post_ptt_heartbeat("error")
            shutdown_flag.wait(1.0)
        finally:
            output_keepalive_ready.clear()


def audio_callback(indata, frames, time_info, status):
    if status:
        print(f"[{ts()}] audio status: {status}", file=sys.stderr)
    mono = indata[:, 0].copy() if indata.ndim > 1 else indata.copy()
    with state_lock:
        center_buffer = capture_active.is_set() and active_ptt_instance=="biggy" and _center_realtime_enabled()
        if (speaking_active.is_set() or time.monotonic() < post_tts_guard_until) and not center_buffer:
            preroll_ring.clear()
            return
        preroll_ring.append(mono)
        if capture_active.is_set():
            utterance_buf.append(mono)
            if (len(utterance_buf) * BLOCK_SAMPLES) / SAMPLE_RATE >= MAX_UTTERANCE_S:
                _flush_utterance_locked("maxlen")


def _flush_utterance_locked(end_tag):
    global utterance_buf
    if not utterance_buf:
        capture_active.clear()
        return False
    audio_f32 = np.concatenate(utterance_buf).astype(np.float32)
    utterance_buf = []
    capture_active.clear()
    dur_s = len(audio_f32) / SAMPLE_RATE
    if dur_s * 1000 < MIN_UTTERANCE_MS:
        structured_log(
            "capture_rejected",
            turn_id=active_turn_id,
            reason="below_min_utterance",
            duration_ms=round(dur_s * 1000),
            minimum_ms=MIN_UTTERANCE_MS,
        )
        print(f"[{ts()}] (dropped {dur_s*1000:.0f}ms tap — below min utterance)")
        return False
    if (active_ptt_instance or "biggy")=="biggy" and _center_realtime_enabled():
        with _center_turns_lock:
            if active_turn_id in _center_turns:_center_turns[active_turn_id]["released_at"]=time.monotonic()
    turn_q.put((active_turn_id, audio_f32, dur_s, end_tag, active_ptt_instance or "biggy"))
    structured_log(
        "capture_queued",
        turn_id=active_turn_id,
        duration_s=round(dur_s, 3),
        end=end_tag,
    )
    return True


# ─── pedal ──────────────────────────────────────────────────────────────────
def _pedal_callback_existing(deck, key, state):
    global press_t0, active_turn_id, active_ptt_instance
    global center_is_down, center_capture_accepted, last_center_edge_at
    if key == KEY_RIGHT:
        if state:
            def stop_edge():
                try:
                    from sentinel_stop import signal_sentinel_stop
                    signal_sentinel_stop()
                except Exception:
                    pass
                if capture_active.is_set():
                    print(f"[{ts()}] right pedal ignored during PTT capture")
                    return
                stop_active_speech("Speech silenced")
            try:
                from playback_cancel_guard import speech_edge
                with speech_edge():
                    stop_edge()
            except Exception:
                # Private Call lock failure must never disable the established stop pedal.
                stop_edge()

        return
    if key == KEY_LEFT:
        return  # Retired connection: never capture or reroute this pedal.
    instance = KEY_TO_INSTANCE.get(key)
    if not instance:
        return
    now = time.monotonic()
    if bool(state) == ptt_key_is_down[key]:
        structured_log(
            "pedal_edge_rejected",
            reason="duplicate_state",
            state=bool(state),
            instance=instance,
        )
        return
    if state and (now - last_ptt_key_edge_at[key]) * 1000 < PEDAL_DEBOUNCE_MS:
        structured_log(
            "pedal_edge_rejected",
            reason="debounce",
            state=bool(state),
            debounce_ms=PEDAL_DEBOUNCE_MS,
            instance=instance,
        )
        return
    last_ptt_key_edge_at[key] = now
    ptt_key_is_down[key] = bool(state)
    if key == KEY_CENTER:
        center_is_down = bool(state)
        last_center_edge_at = now
    label = _cfg(instance)["label"]
    if state:
        if capture_active.is_set() and active_ptt_instance and active_ptt_instance != instance:
            ptt_key_capture_accepted[key] = False
            structured_log(
                "capture_rejected",
                reason="other_instance_active",
                instance=instance,
                active_instance=active_ptt_instance,
            )
            print(f"[{ts()}] {label} PTT ignored — {active_ptt_instance} capture active")
            return
        center_intent = instance=="biggy" and key==KEY_CENTER and _center_realtime_enabled()
        if center_intent:
            _center_interrupt_for_press()
        reason = "" if center_intent else _capture_block_reason(now)
        if reason:
            ptt_key_capture_accepted[key] = False
            if key == KEY_CENTER:
                center_capture_accepted = False
            with state_lock:
                preroll_ring.clear()
            route = route_mgr.heartbeat_fields().get("active_route") if route_mgr else None
            structured_log(
                "capture_rejected", reason=reason, route=route, instance=instance
            )
            return
        active_turn_id = _new_turn_id()
        active_ptt_instance = instance
        ptt_key_capture_accepted[key] = True
        if key == KEY_CENTER:
            center_capture_accepted = True
        clear_speech_suppression()
        if instance == "biggy" and _center_realtime_enabled():
            _center_prepare(active_turn_id)
        with state_lock:
            if not capture_active.is_set():
                press_t0 = time.monotonic()
                utterance_buf.clear()
                utterance_buf.extend(b.copy() for b in preroll_ring)
                capture_active.set()
        post_ptt_heartbeat("listening", instance=instance)
        structured_log("capture_open", turn_id=active_turn_id, instance=instance)
        print(f"[{ts()}] ● {label} PTT open")
    else:
        if not ptt_key_capture_accepted.get(key):
            structured_log(
                "capture_release_ignored",
                reason="press_not_accepted",
                instance=instance,
            )
            return
        ptt_key_capture_accepted[key] = False
        if key == KEY_CENTER:
            center_capture_accepted = False
        held = time.monotonic() - press_t0
        queued = False
        with state_lock:
            if capture_active.is_set():
                queued = _flush_utterance_locked("release")
        if not queued:
            if instance == "biggy" and _center_realtime_enabled():
                _center_discard(active_turn_id)
            post_ptt_heartbeat("idle", instance=instance)
            active_ptt_instance = None
        else:
            post_ptt_heartbeat("processing", instance=instance)
        print(f"[{ts()}] ○ {label} PTT closed ({held:.2f}s held)")


def pedal_callback(deck, key, state):
    if key == KEY_RIGHT:
        if _chief_right_edge(state):return
        return _pedal_callback_existing(deck, key, state)
    if key == KEY_LEFT:
        return _chief_left_edge(state)
    if key == KEY_CENTER:
        try:
            return _chief_custody.center_edge(bool(state), lambda: _pedal_callback_existing(deck, key, state))
        except Exception as error:
            structured_log("chief_call_center_hold", reason=type(error).__name__)
            return
    return _pedal_callback_existing(deck, key, state)


def acquire_pedal(callback):
    with hid_lock:
        try:
            for d in DeviceManager().enumerate():
                if "pedal" in type(d).__name__.lower():
                    try:
                        d.open()
                        d.set_key_callback(callback)
                        return d
                    except Exception as e:
                        print(f"[{ts()}] WARN: pedal open failed: {type(e).__name__}: {e}")
                        return None
        except Exception as e:
            print(f"[{ts()}] WARN: HID enumeration failed: {type(e).__name__}: {e}")
    return None


def release_pedal(dev):
    with hid_lock:
        try:
            dev.close()
        except Exception:
            pass


def pedal_supervisor():
    pedal = None
    while not shutdown_flag.is_set():
        try:
            if pedal is None:
                pedal = acquire_pedal(pedal_callback)
                if pedal is None:
                    time.sleep(3); continue
                print(f"[{ts()}] Pedal connected ({pedal.key_count()} keys, fw {pedal.get_firmware_version()}). CENTER=Biggy PTT, LEFT=Chief Call, RIGHT=stop speech.")
            if not pedal.connected():
                raise IOError("pedal disconnected")
            time.sleep(1)
        except Exception as e:
            print(f"[{ts()}] WARN: pedal lost ({e}) — reconnecting")
            if pedal is not None:
                release_pedal(pedal); pedal = None
            time.sleep(1)
    if pedal is not None:
        release_pedal(pedal)


# ─── turn worker ────────────────────────────────────────────────────────────




WORKING_FILLERS = (
    "Let me check that for you. Just a sec.",
    "On it. Give me a moment.",
    "Alright, looking into that now.",
    "Got it. Hang tight a second.",
    "One moment while I dig that up.",
    "Checking now. Be right with you.",
    "Okay, let me pull that up.",
    "Working on it. Just a beat.",
    "Stand by. I'm on it.",
    "Sure thing. Looking that over.",
    "Give me a sec to verify.",
    "Roger that. Checking for you.",
)
FILLER_CACHE_DIR = "/Users/rick/jarvis-pedal/filler-cache"
FILLER_AUDIO_FILES = (
    "/Users/rick/jarvis-pedal/filler-cache/let_me_check.mp3",
)
_filler_state_lock = threading.Lock()
_filler_done = threading.Event()
_filler_done.set()
_filler_turn_id = None
_last_filler_path = None


def _list_filler_audio_files() -> list[str]:
    """Prefer rotated cache clips; fall back to legacy single file list."""
    paths: list[str] = []
    try:
        manifest = os.path.join(FILLER_CACHE_DIR, "manifest.json")
        if os.path.isfile(manifest):
            with open(manifest, encoding="utf-8") as fh:
                data = json.load(fh)
            for item in data.get("clips") or []:
                p = item.get("path") if isinstance(item, dict) else None
                if p and os.path.isfile(p):
                    paths.append(p)
    except Exception as exc:
        print(f"[{ts()}] FILLER manifest read failed: {type(exc).__name__}: {exc}", file=sys.stderr)
        paths = []
    if not paths:
        try:
            for name in sorted(os.listdir(FILLER_CACHE_DIR)):
                if name.startswith("filler_") and name.endswith(".mp3"):
                    paths.append(os.path.join(FILLER_CACHE_DIR, name))
        except Exception as exc:
            print(f"[{ts()}] FILLER cache list failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            paths = []
    if not paths:
        paths = [p for p in FILLER_AUDIO_FILES if os.path.isfile(p)]
    return paths


def _pick_filler_audio() -> str | None:
    """Rotate cached acks; avoid repeating the previous clip when possible."""
    global _last_filler_path
    paths = _list_filler_audio_files()
    if not paths:
        return None
    choices = paths
    if _last_filler_path and len(paths) > 1:
        choices = [p for p in paths if p != _last_filler_path] or paths
    path = random.choice(choices)
    _last_filler_path = path
    return path


def _play_cached_filler_file(path: str, turn_id: str | None = None) -> None:
    """Play ElevenLabs-cached ack via afplay (no trailing pad)."""
    output_index = route_mgr.active_output_index() if route_mgr is not None else None
    if output_index is None:
        print(f"[{ts()}] FILLER skip: no routed output", file=sys.stderr)
        return
    try:
        from audio_playback import ensure_macos_default_device as _ensure_out
        target = sd.query_devices(output_index)
        _ensure_out(str(target.get("name") or ""), kind="output")
    except Exception as exc:
        print(f"[{ts()}] FILLER route align failed: {exc}", file=sys.stderr)
    _begin_speech_guard(turn_id)
    try:
        vol = max(0.0, min(1.0, float(_speak_volume())))
        subprocess.run(
            ["/usr/bin/afplay", "--volume", str(vol), path],
            check=False,
            timeout=12,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except Exception as exc:
        print(f"[{ts()}] cached filler error: {type(exc).__name__}: {exc}", file=sys.stderr)
    finally:
        _end_speech_guard(turn_id, outcome="filler")


_GREETING_ACK_RE = re.compile(
    r"^\s*good\s+(morning|afternoon)\s*,?\s*biggy\b",
    re.I,
)
GREETING_FILLER_PHRASE = "Just a sec, Rick..."
GREETING_FILLER_AUDIO = "/Users/rick/jarvis-pedal/filler-cache/greeting_just_a_sec_rick.mp3"


def is_greeting_prompt(text: str) -> bool:
    """True for 'Good Morning Biggy' / 'Good Afternoon Biggy' (and light variants)."""
    return bool(_GREETING_ACK_RE.search(str(text or "").strip()))


def _speak_greeting_filler(turn_id: str | None = None) -> None:
    """Immediate fixed ack for morning/afternoon greetings."""
    path = GREETING_FILLER_AUDIO if os.path.isfile(GREETING_FILLER_AUDIO) else None
    if path:
        print(f"[{ts()}] FILLER-GREETING: {os.path.basename(path)}")
        _play_cached_filler_file(path, turn_id=f"{turn_id}-greeting" if turn_id else "greeting")
        return
    print(f"[{ts()}] FILLER-GREETING-LIVE: {GREETING_FILLER_PHRASE}")
    try:
        say(GREETING_FILLER_PHRASE, turn_id=f"{turn_id}-greeting" if turn_id else None)
    except Exception as exc:
        print(f"[{ts()}] GREETING filler say failed: {type(exc).__name__}: {exc}", file=sys.stderr)


def _is_ask_jarvis_prompt(text: str) -> bool:
    """True when PTT text is an Ask Argus handoff — server owns Austin + Alistar."""
    msg = str(text or "")
    explicit = re.search(
        r"(?i)(?:^|[\s,;])(?:ask(?:ed|ing)?|tell|have|need)\s+(?:argus|jarvis)\b(?:\s*:|\s+to\b|\s+for\b)",
        msg,
    )
    getting = re.search(
        r"(?i)(?:^|[\s,;])(?:get|gets|getting|got)\s+(?:argus|jarvis)\s+to\b",
        msg,
    )
    action = re.search(
        r"(?i)\b(?:argus|jarvis)\b.{0,80}\b(?:map|route|drive|travel|trip|find|check|look\s+up|pull|show|open|weather|calendar|schedule|lodging|hotel|email|mail|research|remind|manual|document|drawing|schematic|pinout)\b",
        msg,
    )
    return bool(explicit or getting or action)


def _speak_working_filler(turn_id: str | None = None, *, user_text: str | None = None, instance: str | None = None) -> None:
    """Immediate ack — greeting-specific or rotating cache clips."""
    if instance == "biggy":
        print(f"[{ts()}] FILLER-SKIP: native_governed_ack_owns_biggy_ptt")
        return
    if user_text and (_is_ask_jarvis_prompt(user_text) or _is_named_rag_prompt(user_text)):
        print(f"[{ts()}] FILLER-SKIP: ask_jarvis_hard_bind_owns_ack")
        return
    if user_text and is_greeting_prompt(user_text):
        _speak_greeting_filler(turn_id)
        return
    path = _pick_filler_audio()
    if path:
        print(f"[{ts()}] FILLER-AUDIO: {os.path.basename(path)}")
        _play_cached_filler_file(path, turn_id=f"{turn_id}-filler" if turn_id else "filler")
        return
    phrase = random.choice(WORKING_FILLERS)
    print(f"[{ts()}] FILLER-LIVE: {phrase}")
    try:
        say(phrase, turn_id=f"{turn_id}-filler" if turn_id else None)
    except Exception as exc:
        print(f"[{ts()}] FILLER say failed: {type(exc).__name__}: {exc}", file=sys.stderr)


def _launch_working_filler(turn_id: str | None = None, *, user_text: str | None = None, instance: str | None = None):
    cancel = threading.Event()
    with _filler_state_lock:
        global _filler_done, _filler_turn_id
        if not _filler_done.is_set():
            return cancel, _filler_done
        _filler_done = threading.Event()
        done = _filler_done
        _filler_turn_id = turn_id

    def _run():
        try:
            if cancel.is_set():
                return
            _speak_working_filler(turn_id, user_text=user_text, instance=instance)
        finally:
            done.set()

    threading.Thread(target=_run, daemon=True, name="ptt-working-filler").start()
    return cancel, done


# Biggy CENTER adapter is opt-in and shares WebUI-owned capabilities. The
# physical capture starts immediately; its PCM stays local until owner ACK.
_center_turns = {}
_center_turns_lock = threading.Lock()

def _center_realtime_enabled():
    return os.getenv("JARVIS_PTT_BIGGY_REALTIME") == "1"

class _CenterHttp:
    def post(self, path, **kwargs):
        return _http("biggy").post(BIGGY_WEBUI + path, **kwargs)
    def get(self, path, **kwargs):
        return _http("biggy").get(BIGGY_WEBUI + path, **kwargs)

def _center_play_bytes(data, cancelled, turn_id, on_started=lambda:None):
    if cancelled() or _output_muted() or route_mgr is None:
        return False
    device = route_mgr.active_output_index()
    if device is None:
        return False
    path = None
    _begin_speech_guard(turn_id)
    try:
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as stream:
            path = stream.name
            stream.write(data)
        post_ptt_heartbeat("speaking", instance="biggy")
        from playback_cancel_guard import GuardedStop, guarded_popen
        guard=GuardedStop(playback_stop, cancelled)
        class ObservedStop:
            interrupted=False
            def is_set(self):
                stopped=guard.is_set()
                self.interrupted=self.interrupted or stopped
                return stopped
        observed=ObservedStop()
        play_file_to_verified_system_output(path, device, sd_module=sd,
            stop_event=observed,on_playback_started=lambda _:on_started(),pad_s=0,bluetooth_drain_s=0,
            popen=guarded_popen(cancelled, subprocess.Popen, AudioPlaybackError),
            volume=_speak_volume())
        # Helper raises on nonzero process exit/timeout but returns on stop.
        # Preserve any observed stop even if another edge clears the global flag.
        return not observed.interrupted and not guard.is_set() and not _output_muted()
    finally:
        if path: _unlink_quiet(path)
        _end_speech_guard(turn_id, "center_realtime_segment_finished")

def _center_prepare(turn_id):
    state = {"done": threading.Event(), "engine": None, "token": None, "error": None, "cancelled": threading.Event()}
    with _center_turns_lock:
        _center_turns[turn_id] = state
    def prepare():
        try:
            from biggy_realtime_pedal import CenterRealtime
            import websocket
            def connect(token):
                # Ephemeral capability only. No main provider key in pedal.
                return websocket.create_connection(
                    "wss://api.openai.com/v1/realtime?model=gpt-realtime-2.1",
                    header=["Authorization: Bearer " + token],
                    timeout=2, enable_multithread=True)
            cancelled=lambda: state["cancelled"].is_set() or shutdown_flag.is_set() or speech_cancelled.is_set() or active_turn_id != turn_id or _output_muted()
            bridge_cache={"time":0.0,"sid":""}
            def current_session():
                now=time.monotonic()
                if now-bridge_cache["time"] < .3: return bridge_cache["sid"]
                try:
                    response=requests.get(PTT_ACTIVE_SESSION_URL,params={"instance":"biggy"},timeout=.15)
                    response.raise_for_status();data=response.json()
                    value=str(data.get("session_id") or "") if data.get("linked") else ""
                except Exception:value=""
                bridge_cache.update(time=now,sid=value)
                return value
            engine=CenterRealtime(_CenterHttp(), connect,
                lambda data, stop: _center_play_bytes(data, stop, turn_id,lambda:state["engine"].mark("player_start")),
                current_session, cancelled=cancelled)
            state["engine"]=engine
            state["token"]=engine.prepare("press_" + uuid.uuid4().hex)
        except Exception as error:
            state["error"] = type(error).__name__
            structured_log("center_realtime_refused", turn_id=turn_id, reason=type(error).__name__)
            post_ptt_heartbeat("error", instance="biggy")
        finally:
            state["done"].set()
    threading.Thread(target=prepare, daemon=True, name="center-realtime-prepare").start()

def _center_discard(turn_id):
    with _center_turns_lock:
        state=_center_turns.pop(turn_id,None)
    if state: state["cancelled"].set()
    if state and state.get("engine"):
        engine=state["engine"];engine.failed.set();engine.stop.set()
        def release():
            if engine.ws:
                try:engine.ws.close()
                except Exception:pass
            try: engine.call("release",timeout=1)
            except Exception: pass
        threading.Thread(target=release,daemon=True).start()

def _center_interrupt_for_press():
    # Human CENTER repress cancels only older CENTER adapter generations.
    # Their run() finally saves heard context before releasing authority.
    with _center_turns_lock:
        previous=list(_center_turns.values())
    for state in previous:
        state["cancelled"].set()
        if state.get("engine"):state["engine"].failed.set()

def _center_run(turn_id, audio):
    with _center_turns_lock:
        state=_center_turns.get(turn_id)
    rms=float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
    peak=float(np.max(np.abs(audio))) if len(audio) else 0.0
    if not np.isfinite(rms) or not np.isfinite(peak) or rms<MIN_AUDIO_RMS or peak<MIN_AUDIO_PEAK:
        if state:state["error"]="below_existing_acoustic_threshold"
    if not state or not state["done"].wait(4) or state["error"] or not state["token"]:
        if state:
            state["cancelled"].set()
            engine=state.get("engine")
            if engine:
                engine.failed.set();engine.stop.set()
                if engine.ws:
                    try:engine.ws.close()
                    except Exception:pass
                try:engine.call("release",timeout=1)
                except Exception:pass
        with _center_turns_lock:_center_turns.pop(turn_id,None)
        raise RuntimeError("CENTER transfer not admitted; audio discarded without legacy fallback")
    try:
        state["engine"].timings["release"]=state.get("released_at",time.monotonic())
        result=state["engine"].run(audio,SAMPLE_RATE,claim=state["token"])
        structured_log("center_realtime_finished",turn_id=turn_id,transport="api_realtime",session_id=state["engine"].sid,**result)
    finally:
        with _center_turns_lock:_center_turns.pop(turn_id,None)

def turn_worker():
    global active_ptt_instance
    while not shutdown_flag.is_set():
        try:
            item = turn_q.get(timeout=0.5)
        except Empty:
            continue
        if len(item) == 6:
            turn_q.task_done()
            continue  # Retired queued shape is never sent to another backend.
        if len(item) == 5:
            turn_id, audio_f32, dur_s, end_tag, instance = item
        else:
            turn_id, audio_f32, dur_s, end_tag = item
            instance = active_ptt_instance or "biggy"
        if instance not in PTT_INSTANCES:
            instance = "biggy"
        active_ptt_instance = instance
        label = _cfg(instance)["label"]
        if instance == "biggy" and _center_realtime_enabled():
            try:
                _center_run(turn_id, audio_f32)
                post_ptt_heartbeat("idle", instance="biggy")
            except Exception as error:
                structured_log("center_realtime_failed",turn_id=turn_id,reason=type(error).__name__)
                post_ptt_heartbeat("error", instance="biggy")
            finally:
                active_ptt_instance = None
                turn_q.task_done()
            continue
        timing = TurnTiming()
        timing.turn_id = turn_id
        timing.mark("stt_start")
        try:
            stt = transcribe(audio_f32)
            user_text = (stt.get("text") or "").strip()
        except Exception as e:
            print(f"[{ts()}] STT error: {type(e).__name__}: {e}")
            post_ptt_heartbeat("idle", instance=instance)
            active_ptt_instance = None
            continue
        timing.mark("stt_end")
        wake = normalize_smedley_ptt_wake(
            user_text, instance=instance, log_event=structured_log
        )
        raw_transcript = wake["raw_transcript"]
        user_text = (wake["text"] or "").strip()
        rms = float(np.sqrt(np.mean(np.square(audio_f32))))
        peak = float(np.max(np.abs(audio_f32)))
        reject_reason, no_speech, avg_logprob = transcript_confidence_rejection(stt, rms, peak)
        structured_log(
            "stt_result",
            turn_id=turn_id,
            instance=instance,
            duration_s=round(dur_s, 3),
            text=user_text,
            raw_transcript=raw_transcript,
            wake_normalized=bool(wake["wake_normalized"]),
            rms=round(rms, 6),
            peak=round(peak, 6),
            no_speech_prob=no_speech,
            avg_logprob=avg_logprob,
            rejected=bool(reject_reason),
            rejection_reason=reject_reason or None,
        )
        if reject_reason:
            post_ptt_heartbeat("idle", instance=instance)
            active_ptt_instance = None
            continue
        if not user_text:
            print(f"[{ts()}] ({dur_s:.1f}s, end={end_tag}) -> empty transcript")
            post_ptt_heartbeat("idle", instance=instance)
            active_ptt_instance = None
            continue
        print(f"[{ts()}] YOU→{label} raw_transcript: {raw_transcript}")
        if wake["wake_normalized"]:
            print(f"[{ts()}] YOU→{label} normalized_transcript: {user_text}")
        else:
            print(f"[{ts()}] YOU→{label}: {user_text}")
        if instance == "biggy":
            storytelling = False
            skip_rag = True
        else:
            storytelling = is_storytelling_request(user_text)
            skip_rag = should_skip_rag(user_text) or (
                storytelling and not storytelling_needs_grounding(user_text)
            )
        filler_cancel, filler_done = _launch_working_filler(turn_id, user_text=user_text, instance=instance)
        try:
            answer, spoken_text = ask_webui(
                user_text, instance=instance, timing=timing, skip_rag=skip_rag
            )
        except Exception as e:
            # Do not speak an error over the acknowledgement clip either.
            filler_cancel.set()
            filler_done.wait()
            stage = "webui_chat"
            detail = f"{type(e).__name__}: {e}"
            err_type = ""
            status_code = ""
            try:
                import requests as _req

                if isinstance(e, _req.exceptions.HTTPError) and e.response is not None:
                    status_code = str(e.response.status_code)
                    try:
                        body = e.response.json()
                    except Exception:
                        body = {}
                    if isinstance(body, dict):
                        err_type = str(body.get("type") or "")
                        err_msg = str(body.get("error") or "").strip()
                        if err_msg:
                            detail = err_msg
                        if err_type == "agent_runtime_stale":
                            stage = "agent_runtime_stale"
                            detail = (
                                f"{label} WebUI is stale after an Agent update. "
                                f"Restart the {label} WebUI, then retry."
                            )
                        elif status_code == "409":
                            stage = "session_conflict"
                    else:
                        detail = (e.response.text or detail)[:240]
                elif isinstance(e, _req.exceptions.ReadTimeout):
                    stage = "webui_timeout"
                elif isinstance(e, _req.exceptions.ConnectionError):
                    stage = "webui_unreachable"
            except Exception:
                pass
            print(
                f"[{ts()}] {label} WebUI error corr={turn_id} "
                f"guiId={instance} stage={stage} status={status_code or '-'} "
                f"type={err_type or '-'} detail={detail}"
            )
            post_ptt_heartbeat("error", instance=instance)
            spoken = (
                f"Sorry. {label} failed at {stage}. "
                f"Correlation {turn_id}."
            )
            if err_type == "agent_runtime_stale":
                spoken = (
                    f"Sorry. {label} WebUI needs a restart after the agent update. "
                    f"Correlation {turn_id}."
                )
            say(spoken)
            active_ptt_instance = None
            continue
        # A fast deterministic RAG answer can arrive before its cached filler
        # clip is done.  Wait for that clip before starting final TTS; cached
        # playback has its own 12-second timeout, so this cannot wait forever.
        filler_done.wait()
        if answer is None and spoken_text is None:
            if getattr(timing, "story_streamed", False):
                active_ptt_instance = None
                continue
            print(f"[{ts()}] {label}: server-owned Argus voice complete\n")
            post_ptt_heartbeat("idle", report_completion=True, instance=instance)
            active_ptt_instance = None
            continue
        print(f"[{ts()}] {label}: {answer}\n")
        post_ptt_heartbeat("speaking", report_completion=True, instance=instance)

        def _speak_turn(response=answer, story=storytelling, inst=instance, spoken=spoken_text):
            say(
                response,
                timing=timing,
                storytelling=story,
                turn_id=turn_id,
                spoken_override=spoken if inst == "smedley" else None,
            )
            print(f"[{ts()}] {timing.format_line()}")
            post_ptt_heartbeat("idle", instance=inst)

        threading.Thread(target=_speak_turn, daemon=True).start()
        active_ptt_instance = None


_pedal_lock_fp = None


def acquire_pedal_singleton():
    """One live pedal. A second start waits; it must not open PortAudio."""
    global _pedal_lock_fp
    Path(COOKIE_DIR).mkdir(parents=True, exist_ok=True)
    fp = open(PEDAL_LOCK_PATH, "a+")
    waited = False
    while True:
        try:
            fcntl.flock(fp, fcntl.LOCK_EX | fcntl.LOCK_NB)
            break
        except BlockingIOError:
            if not waited:
                print(
                    f"[{ts()}] Another jarvis-pedal holds {PEDAL_LOCK_PATH}; "
                    "waiting (will not open audio)"
                )
                waited = True
            time.sleep(2.0)
    fp.seek(0)
    fp.truncate()
    fp.write(str(os.getpid()))
    fp.flush()
    _pedal_lock_fp = fp
    if waited:
        print(f"[{ts()}] Pedal lock acquired pid={os.getpid()}")


def main():
    global SESSION_ID, route_mgr
    acquire_pedal_singleton()
    print(
        f"[{ts()}] Independent PTT pedal starting (CENTER=Biggy, LEFT=Chief Call) "
        f"pid={os.getpid()}"
    )
    for name, cfg in PTT_INSTANCES.items():
        print(
            f"[{ts()}] {cfg['label']}: {cfg['webui']} | cookie={cfg['cookie_file']} | "
            f"session={cfg['session_file']}"
        )
    check_whisper_daemon()
    print(f"[{ts()}] whisper daemon OK | RAG retrieval: API {RAG_RETRIEVE_URL}")
    ensure_all_logins()
    for name in PTT_INSTANCES:
        load_or_create_session(name)
    SESSION_ID = session_ids.get("biggy")
    _sync_compat_mirrors("biggy")
    route_mgr = AudioRouteManager(
        query_devices=lambda: list(sd.query_devices()),
        fetch_desired_route=lambda: fetch_desired_route_from_api(
            lambda url: requests.get(url, timeout=1.5).json()
        ),
        capture_active=capture_active,
    )
    try:
        active_route = None
        last_exc = None
        for attempt in range(1, 4):
            try:
                active_route = route_mgr.bootstrap()
                last_exc = None
                break
            except AudioRouteError as exc:
                last_exc = exc
                print(
                    f"[{ts()}] Audio route bootstrap attempt {attempt}/3 failed: {exc}"
                )
                time.sleep(0.5)
        if active_route is None:
            print(f"[{ts()}] FATAL: audio route bootstrap failed: {last_exc}")
            sys.exit(2)
    except AudioRouteError as exc:
        print(f"[{ts()}] FATAL: audio route bootstrap failed: {exc}")
        sys.exit(2)
    threading.Thread(target=output_keepalive_worker, daemon=True).start()
    output_keepalive_ready.wait(timeout=3.0)
    post_ptt_heartbeat("idle")
    print(
        f"[{ts()}] Audio route active: {active_route.name} "
        f"(input {active_route.input_index}, output {active_route.output_index})"
    )
    for name, sid in session_ids.items():
        print(f"[{ts()}] {PTT_INSTANCES[name]['label']} conversation: {sid}")
    if ELEVENLABS_API_KEY:
        voice_config = resolve_active_voice_config()
        if voice_config.get("source") == "operator-api":
            print(f"[{ts()}] TTS: ElevenLabs ({voice_config.get('display_name', 'Operator')})")
        else:
            print(f"[{ts()}] TTS: ElevenLabs fallback ({voice_config.get('display_name', 'Smedley')})")
    else:
        print(f"[{ts()}] TTS: macOS {TTS_FALLBACK_VOICE}")

    def handle_sigint(signum, frame):
        print(f"\n[{ts()}] shutting down")
        shutdown_flag.set()

    signal.signal(signal.SIGINT, handle_sigint)

    threading.Thread(target=pedal_supervisor, daemon=True).start()
    threading.Thread(target=turn_worker, daemon=True).start()
    threading.Thread(target=ptt_heartbeat_worker, daemon=True).start()
    threading.Thread(target=route_poll_worker, daemon=True).start()

    try:
        while not shutdown_flag.is_set():
            if not _chief_call_tick(False):
                shutdown_flag.wait(0.2)
                continue
            mic_idx = route_mgr.active_input_index()
            if mic_idx is None:
                print(f"[{ts()}] WARN: active route has no input device — retrying")
                route_mgr.poll_once()
                time.sleep(1.0)
                continue
            route_mgr.reopen_requested.clear()
            try:
                def input_keep_open():
                    if shutdown_flag.is_set():return False
                    if not _chief_call_tick(True):return False
                    return not route_mgr.reopen_requested.is_set()
                def input_fault(reason):
                    _chief_call_reopen_failed()
                    print(f"[{ts()}] AUDIO HOLD: {reason}; no input release ACK", flush=True)
                run_input_cycle(
                    QuiescentInput(sd.InputStream, audio_callback, sd.CallbackAbort,
                        device=mic_idx, channels=1, samplerate=SAMPLE_RATE,
                        blocksize=BLOCK_SAMPLES, dtype="float32"),
                    input_keep_open,
                    lambda: print(f"[{ts()}] Mic hot; callback verified", flush=True),
                    lambda: _chief_call_tick(False), input_fault, time.sleep)
            except sd.PortAudioError as e:
                _chief_call_reopen_failed()
                print(f"[{ts()}] FATAL: mic open failed: {e}")
                print(f"[{ts()}] Grant mic access: System Settings > Privacy & Security > Microphone")
                sys.exit(2)
    except KeyboardInterrupt:
        shutdown_flag.set()
    print(f"[{ts()}] ended")


if __name__ == "__main__":
    main()
