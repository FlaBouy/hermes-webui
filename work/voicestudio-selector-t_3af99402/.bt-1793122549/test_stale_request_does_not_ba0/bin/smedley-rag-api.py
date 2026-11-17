import threading
#!/usr/bin/env python3
"""
smedley-rag-api.py v15 (2026-06-20)
Smedley RAG HTTP API — lightweight server, no Flask dependency.
The API is the breaker. Everything else is a load.

Changes v14->v15 (folder-driven query routing):
  - REPLACES site_in_query() / known_sites() with category_for_query().
  - All five Electrical Resources subfolders are routes. The folder IS the category.
    Cabinet is discovered from disk at startup (cached 10min), so adding a folder
    later just works.
  - Token matching: folder name tokens vs query tokens. "cable" hits "Cable Schedules";
    "panel" hits "Panel Worksheets"; "brewton" hits "GP Brewton"; "spreadsheet" hits
    "Electrical Spreadsheets".
  - NEC/NFPA alias: "nec", "nfpa", "nema", "article" all map to "NFPA - Data" — the
    one case where the spoken word isn't in the folder name.
  - rag_search() uses the matched folder to front-load that folder's chunks from a
    larger pool, same pattern as the v14 site boosting that worked for Brewton.
  - No other changes. Pinned source triggers, model routing, expand_query, synthesize,
    format_response, all HTTP handlers — byte-for-byte v14.

Inherited v13->v14 (site-aware retrieval):
  - site_in_query() detected sites from Electrical Resources subfolders.
  - Fixes "Brewton cable tray" returning NEC handbook chunks over Brewton docs.
  (v15 supersedes this with the broader folder-routing approach.)

Inherited v12->v13 (split-model routing — NON-keyword):
  - choose_model(hits) routes 14B (fast) vs 27B (deep) by retrieval strength.
  - synthesize() takes the chosen model; response carries model_used.

Inherited v11->v12 (GUI Mods_V3 #1 + #2):
  - CONFIG CONSOLIDATION via rag_config.py.
  - 27B IS DEFAULT. ensure_model_loaded() at startup.

Inherited v10->v11:
  - PINNED SOURCE SEARCH for excavation queries (02315).
    (["brewton", "electrical"],                               "190275",      3),
  - GUI source links: all extensions clickable.
"""
import sys, os, re, json, subprocess, threading, time, signal, urllib.request, urllib.error, urllib.parse

# Runtime Python must execute from local disk.  Importing modules from the SMB
# build share lets a transient mount stall wedge request threads (and has caused
# macOS Python crash dialogs).  The corpus remains on shared storage; only the
# executable module path is local and can be overridden for controlled tests.
RAG_RUNTIME_ROOT = os.environ.get(
    "ARGUS_RAG_RUNTIME_ROOT",
    "/Users/rick/hermes-webui/runtime/argus-rag",
)
sys.path.insert(0, RAG_RUNTIME_ROOT)

from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from jarvis_rag_poc import embed, qd, COLLECTION, count, _SSL, LIB_ROOT, QDRANT, EMBED_MODEL
from rag_config import DEFAULT_MODEL, CHAT_MODEL_FAST, CHAT_MODEL_DEEP, ensure_model_loaded
from rag_retrieval import (
    RequestValidationError,
    _exact_publication_matches,
    build_retrieve_response,
)
from operator_store import OperatorStoreError, ensure_seed, get_active_operator, get_active_voice, get_operator, list_operators, set_active_operator, upsert_operator
from ptt_bridge import PttBridgeError, get_browser_session, get_status as get_ptt_status, is_loopback_address, post_browser_session, post_pedal_heartbeat
from ptt_audio_route import (
    PttAudioRouteError,
    build_public_route_status,
    get_desired_route,
    get_output_muted,
    set_desired_route,
    set_output_muted,
)
import shutil
import tempfile
try:
    import biggy_smedley_tts_provider as speech_provider
except Exception as _speech_provider_exc:
    # ElevenLabs speech must keep working; VoiceStudio requests fail visibly.
    speech_provider = None
    sys.stderr.write(
        "[rag-api] VoiceStudio provider helper unavailable: %s\n"
        % type(_speech_provider_exc).__name__
    )
    sys.stderr.flush()

PORT           = 5004
CORPUS_URL     = "http://192.168.0.15:8789"

CONTENT_TYPES = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".txt": "text/plain; charset=utf-8",
    ".md": "text/plain; charset=utf-8",
    ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".xls": "application/vnd.ms-excel",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
}
CHUNK_SIZE = 65536
WEBUI_CORPUS_SIDECAR = "/api/extensions/smedley-engineering/sidecar"


def corpus_webui_path(source: str) -> str:
    """Same-origin WebUI path that opens via Tailscale Serve / Hermes auth."""
    rel = str(source or "").replace("\\", "/").lstrip("/")
    if not rel or rel == "?":
        return ""
    ext = os.path.splitext(rel)[1].lower()
    route = "doc" if ext == ".pdf" else "preview"
    return "%s/%s/%s" % (WEBUI_CORPUS_SIDECAR, route, urllib.parse.quote(rel))


def plato_unc_for_source(source: str) -> str:
    rel = str(source or "").replace("/", "\\").lstrip("\\")
    if not rel or rel == "?":
        return ""
    return "\\\\192.168.0.25\\RAG_Pool\\Library\\" + rel


def corpus_lan_url(source: str) -> str:
    rel = str(source or "").replace("\\", "/").lstrip("/")
    if not rel or rel == "?":
        return ""
    return CORPUS_URL.rstrip("/") + "/" + urllib.parse.quote(rel, safe="/")


SPEAK_SCRIPT   = "/Users/rick/bin/speak_on_smedley.py"
_SPEAK_LOCK = threading.Lock()
_SPEAK_PROC = None
_SPEAK_VOICE = None
# Bumped by explicit Stop.  Guarded by _SPEAK_LOCK together with _SPEAK_PROC so
# a Stop either prevents a launch or sees (and kills) the launched child.
_SPEAK_STOP_GENERATION = 0
# Client tickets named by a Stop.  A request sent before the Stop can still
# arrive after it on another connection; its ticket rejects it.  Bounded, TTL.
_SPEAK_CANCELLED_TICKETS = {}
# Must outlive the longest /speak request still in transit: client chunk budget
# 190 s (proxy 180 s) plus margin.
_SPEAK_TICKET_TTL_S = 240.0
_SPEAK_TICKET_MAX = 256
_SPEAK_TICKET_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
_JARVIS_SPEAK_VOICE_ID = "rvugSNzdY0NcpG2PKe4B"
_ARGUS_SPEECH_TELEMETRY_FILE = os.path.expanduser(
    os.environ.get(
        "ARGUS_SPEECH_TELEMETRY_FILE",
        "~/.jarvis-ptt/argus-speech-envelope.json",
    )
)


def clear_argus_speech_meter():
    try:
        os.unlink(_ARGUS_SPEECH_TELEMETRY_FILE)
    except FileNotFoundError:
        pass
    except Exception as exc:
        sys.stderr.write("[rag-api] ARGUS speech meter cleanup warning: %s\n" % exc)
        sys.stderr.flush()


def get_argus_speech_meter(known_generation="", *, include_envelope=True):
    """Return bounded telemetry from the exact Alistar audio now on the speaker."""
    try:
        with open(_ARGUS_SPEECH_TELEMETRY_FILE, encoding="utf-8") as stream:
            raw = json.load(stream)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        return {"active": False}

    generation = str(raw.get("generation") or "")
    started_at = float(raw.get("started_at") or 0)
    sample_ms = max(20, min(200, int(raw.get("sample_ms") or 40)))
    duration_ms = max(0, min(120000, int(raw.get("duration_ms") or 0)))
    envelope = raw.get("envelope")
    active = bool(raw.get("active")) and bool(generation) and isinstance(envelope, list)
    # A killed playback process cannot leave the orb animated indefinitely.
    if active and (
        started_at <= 0
        or duration_ms <= 0
        or time.time() > started_at + (duration_ms / 1000.0) + 1.25
    ):
        clear_argus_speech_meter()
        active = False
    result = {
        "active": active,
        "generation": generation,
        "started_at": started_at,
        "sample_ms": sample_ms,
        "duration_ms": duration_ms,
    }
    if include_envelope and active and generation != str(known_generation or ""):
        # Cap at the 120-second playback limit and clamp untrusted file values.
        result["envelope"] = [
            round(max(0.0, min(1.0, float(value))), 3)
            for value in envelope[: max(1, int(120000 / sample_ms) + 1)]
        ]
    return result


def get_public_ptt_status():
    """Merge server-owned Alistar playback into the shared PTT status plane."""
    status = dict(get_ptt_status() or {})
    meter = get_argus_speech_meter(include_envelope=False)
    if meter.get("active"):
        status["phase"] = "speaking"
        status["ptt_instance"] = "biggy"
        status["gui_id"] = "biggy"
        status["speech_owner"] = "argus"
    return status
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


_SPEAK_PROVIDER_ELEVENLABS = "elevenlabs"
_SPEAK_PROVIDER_VOICESTUDIO = "voicestudio"
_SPEAK_TYPED_ERROR_RE = re.compile(r"speak_on_smedley error: (VOICESTUDIO_[A-Z0-9_]{2,60})\b")


def current_speak_generation():
    with _SPEAK_LOCK:
        return _SPEAK_STOP_GENERATION


def _terminate_speak_process(proc):
    """Stop one playback child (process group includes afplay)."""
    if proc is None:
        return
    try:
        if proc.poll() is None:
            os.killpg(proc.pid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except Exception:
        try:
            proc.terminate()
        except Exception:
            pass
    try:
        proc.wait(timeout=1.5)
    except Exception:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _speak_ticket_cancelled_locked(ticket):
    now = time.monotonic()
    for stale in [t for t, expiry in _SPEAK_CANCELLED_TICKETS.items() if expiry <= now]:
        del _SPEAK_CANCELLED_TICKETS[stale]
    return bool(ticket) and ticket in _SPEAK_CANCELLED_TICKETS


def stop_speak_async(cancel_tickets=()):
    """Stop chat/auto-read /speak playback and cancel every request admitted before now."""
    global _SPEAK_PROC, _SPEAK_VOICE, _SPEAK_STOP_GENERATION
    tickets = [str(t) for t in list(cancel_tickets or ())[:32] if _SPEAK_TICKET_RE.fullmatch(str(t))]
    with _SPEAK_LOCK:
        _SPEAK_STOP_GENERATION += 1
        _speak_ticket_cancelled_locked(None)
        expiry = time.monotonic() + _SPEAK_TICKET_TTL_S
        for ticket in tickets:
            _SPEAK_CANCELLED_TICKETS[ticket] = expiry
        while len(_SPEAK_CANCELLED_TICKETS) > _SPEAK_TICKET_MAX:
            del _SPEAK_CANCELLED_TICKETS[next(iter(_SPEAK_CANCELLED_TICKETS))]
        proc = _SPEAK_PROC
        _SPEAK_PROC = None
        _SPEAK_VOICE = None
    clear_argus_speech_meter()
    _terminate_speak_process(proc)


def _interrupt_speak_for(incoming_jarvis, admission_generation, speech_ticket):
    """Barge-in for a new request.

    Returns "stale" when Stop cancelled this request, "jarvis" when in-flight
    Jarvis owns the speaker, else None after clearing current speech.  The
    stale check shares the lock with the clear so a cancelled request can
    never kill speech admitted after the Stop.
    """
    global _SPEAK_PROC, _SPEAK_VOICE
    with _SPEAK_LOCK:
        if _speak_stale_locked(admission_generation, speech_ticket):
            return "stale"
        if (
            _SPEAK_PROC is not None
            and _SPEAK_VOICE == _JARVIS_SPEAK_VOICE_ID
            and not incoming_jarvis
        ):
            return "jarvis"
        proc = _SPEAK_PROC
        _SPEAK_PROC = None
        _SPEAK_VOICE = None
    clear_argus_speech_meter()
    _terminate_speak_process(proc)
    return None


def _skipped_jarvis_inflight(incoming):
    sys.stderr.write(
        "[rag-api] speak skip barge-in on in-flight Jarvis voice_id=%s\n"
        % (incoming or "DEFAULT_AUSTIN",)
    )
    sys.stderr.flush()
    return {"status": "skipped_jarvis_inflight", "waited": False, "fallback_used": False}


def _speak_stale_locked(admission_generation, speech_ticket):
    return (
        _SPEAK_STOP_GENERATION != admission_generation
        or _speak_ticket_cancelled_locked(speech_ticket)
    )


def _speak_cancelled(provider):
    return {
        "status": "cancelled",
        "error": "SPEECH_STOPPED",
        "waited": False,
        "tts_provider": provider,
        "fallback_used": False,
    }


def speak_async(
    text,
    voice_id=None,
    *,
    tts_provider=_SPEAK_PROVIDER_ELEVENLABS,
    voicestudio_voice=None,
    admission_generation=None,
    speech_ticket=None,
):
    if admission_generation is None:
        admission_generation = current_speak_generation()

    def _run():
        speak_and_wait(
            text,
            voice_id=voice_id,
            tts_provider=tts_provider,
            voicestudio_voice=voicestudio_voice,
            admission_generation=admission_generation,
            speech_ticket=speech_ticket,
        )

    threading.Thread(target=_run, daemon=True).start()


def speak_and_wait(
    text,
    voice_id=None,
    *,
    tts_provider=_SPEAK_PROVIDER_ELEVENLABS,
    voicestudio_voice=None,
    admission_generation=None,
    speech_ticket=None,
):
    """Speak and block until playback process completes (or is stopped).

    Used by Ask Jarvis Austin-ack release gate — real playback completion,
    not an arbitrary timer.
    """
    global _SPEAK_PROC, _SPEAK_VOICE
    if admission_generation is None:
        admission_generation = current_speak_generation()
    provider = (
        _SPEAK_PROVIDER_VOICESTUDIO
        if tts_provider == _SPEAK_PROVIDER_VOICESTUDIO
        else _SPEAK_PROVIDER_ELEVENLABS
    )
    with _SPEAK_LOCK:
        if _speak_stale_locked(admission_generation, speech_ticket):
            return _speak_cancelled(provider)
    if get_output_muted():
        return {"status": "muted", "waited": False, "fallback_used": False}
    incoming = str(voice_id or "").strip() or None
    incoming_jarvis = incoming == _JARVIS_SPEAK_VOICE_ID
    barge = _interrupt_speak_for(incoming_jarvis, admission_generation, speech_ticket)
    if barge == "stale":
        return _speak_cancelled(provider)
    if barge == "jarvis":
        return _skipped_jarvis_inflight(incoming)
    env = os.environ.copy()
    env["SPEAK_TTS_PROVIDER"] = provider
    env.pop("VOICESTUDIO_VOICE", None)
    if provider == _SPEAK_PROVIDER_VOICESTUDIO and voicestudio_voice:
        env["VOICESTUDIO_VOICE"] = str(voicestudio_voice)
    if incoming and _VOICE_ID_RE.fullmatch(str(incoming)):
        env["SPEAK_VOICE_ID"] = str(incoming)
    env.pop("SPEAK_TEMP_DIR", None)
    proc = None
    temp_dir = None
    try:
        if provider == _SPEAK_PROVIDER_VOICESTUDIO:
            # A killed child cannot run its own cleanup; this request owns
            # its WAV directory and removes it on every exit below.
            temp_dir = tempfile.mkdtemp(prefix="biggy-voicestudio-")
            env["SPEAK_TEMP_DIR"] = temp_dir
        with _SPEAK_LOCK:
            if _speak_stale_locked(admission_generation, speech_ticket):
                return _speak_cancelled(provider)
            if (
                _SPEAK_PROC is not None
                and _SPEAK_VOICE == _JARVIS_SPEAK_VOICE_ID
                and not incoming_jarvis
            ):
                return _skipped_jarvis_inflight(incoming)
            displaced = _SPEAK_PROC
            proc = subprocess.Popen(
                [SPEAK_PYTHON, SPEAK_SCRIPT, text],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                start_new_session=True,
            )
            _SPEAK_PROC = proc
            _SPEAK_VOICE = incoming
        _terminate_speak_process(displaced)
        stdout, stderr = proc.communicate(
            timeout=170 if provider == _SPEAK_PROVIDER_VOICESTUDIO else 90
        )
        stderr_text = (stderr or "").strip()
        if proc.returncode in (-signal.SIGTERM, -signal.SIGKILL):
            with _SPEAK_LOCK:
                stopped = _speak_stale_locked(admission_generation, speech_ticket)
            return {
                "status": "cancelled",
                "error": "SPEECH_STOPPED" if stopped else "SPEECH_INTERRUPTED",
                "returncode": proc.returncode,
                "waited": True,
                "tts_provider": provider,
                "fallback_used": False,
            }
        if proc.returncode != 0 or stderr_text:
            sys.stderr.write("[rag-api] speak rc=%s stderr=%s\n"
                             % (proc.returncode, stderr_text[:300]))
            sys.stderr.flush()
        if proc.returncode != 0 or "speak_on_smedley error:" in stderr_text:
            typed = _SPEAK_TYPED_ERROR_RE.search(stderr_text)
            return {
                "status": "error",
                "error": (
                    typed.group(1)
                    if typed and provider == _SPEAK_PROVIDER_VOICESTUDIO
                    else stderr_text[:300] or "speech playback process failed"
                ),
                "returncode": proc.returncode,
                "waited": True,
                "tts_provider": provider,
                "fallback_used": False,
            }
        playback_started_at = None
        for line in (stdout or "").splitlines():
            if line.startswith("ARGUS_PLAYBACK_STARTED "):
                try:
                    candidate = float(json.loads(line.split(" ", 1)[1])["at"])
                    if 0 < candidate <= time.time():
                        playback_started_at = candidate
                        break
                except (ValueError, TypeError, KeyError):
                    pass
        return {
            "status": "completed",
            "returncode": proc.returncode,
            "waited": True,
            "playback_started_at": playback_started_at,
            "tts_provider": provider,
            "fallback_used": False,
        }
    except Exception as e:
        sys.stderr.write("[rag-api] speak error: %s\n" % e); sys.stderr.flush()
        if proc is not None and proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        return {
            "status": "error",
            "error": str(e),
            "waited": True,
            "tts_provider": provider,
            "fallback_used": False,
        }
    finally:
        with _SPEAK_LOCK:
            if _SPEAK_PROC is proc:
                _SPEAK_PROC = None
                _SPEAK_VOICE = None
        if temp_dir:
            if proc is not None:
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
            shutil.rmtree(temp_dir, ignore_errors=True)


def _resolve_room_output_name() -> str:
    """Pick the best currently-attached room speaker (soundbar first)."""
    candidates = (
        "Poseidon",
        "AC511",
        "Dell AC511",
        "SoundBar",
        "Sound Bar",
        "Mac Studio Speakers",
    )
    try:
        listed = subprocess.check_output(
            ["/opt/homebrew/bin/SwitchAudioSource", "-a", "-t", "output"],
            text=True,
            timeout=5,
        )
        names = [ln.strip() for ln in listed.splitlines() if ln.strip()]
    except Exception:
        return "Mac Studio Speakers"
    for needle in candidates:
        hits = [n for n in names if needle.lower() in n.lower()]
        if not hits:
            continue
        if "studio" not in needle.lower():
            non_studio = [h for h in hits if "mac studio" not in h.lower()]
            return (non_studio or hits)[0]
        return hits[0]
    return "Mac Studio Speakers"

def _apply_macos_route_defaults(route: str) -> None:
    """Flip macOS defaults immediately on GUI toggle (do not wait for pedal poll)."""
    route = (route or "").strip().lower()
    sas = "/opt/homebrew/bin/SwitchAudioSource"
    if route == "headset":
        out, inp = "PRO X Wireless Gaming Headset", "PRO X Wireless Gaming Headset"
    elif route == "room":
        # Prefer AC511 / Poseidon soundbar when present; never hardcode Studio.
        out, inp = _resolve_room_output_name(), "fifine Microphone"
    else:
        return
    try:
        subprocess.run([sas, "-s", out, "-t", "output"], check=False, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        subprocess.run([sas, "-s", inp, "-t", "input"], check=False, timeout=5,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception as exc:
        sys.stderr.write("[rag-api] macos route switch failed: %s\n" % exc)
        sys.stderr.flush()

SPEAK_PYTHON   = os.environ.get(
    "SMEDLEY_SPEAK_PYTHON",
    "/Users/rick/voice-pipeline-poc/.venv/bin/python",
)
LMS_BASE       = "http://127.0.0.1:1234/v1"
TOOLS_BASE     = "http://127.0.0.1:8801"
CHAT_MODEL     = DEFAULT_MODEL          # 27B default (rag_config). 14B = CHAT_MODEL_FAST.

LMS_CLI = "/Users/rick/.lmstudio/bin/lms"
HERMES_DEFAULT_MODEL = "qwen/qwen3.5-35b-a3b"
BANNED_WARM_MODELS = {"qwen/qwen3-14b", "qwen3-14b"}


def _lms_model_states(timeout=8):
    """Return {model_id: state} from LM Studio native API (state=loaded|not-loaded)."""
    try:
        with urllib.request.urlopen("http://127.0.0.1:1234/api/v0/models", timeout=timeout) as r:
            data = json.loads(r.read())
        out = {}
        for m in data.get("data") or []:
            mid = str(m.get("id") or "")
            if mid:
                out[mid] = str(m.get("state") or "unknown")
        return out
    except Exception:
        return {}


def _lms_is_gpu_loaded(model, states=None):
    states = states if states is not None else _lms_model_states()
    if not states:
        return False
    for mid, state in states.items():
        if model in mid and state == "loaded":
            return True
    return False


def _lms_load_model(model, timeout=600):
    """Load model into LM Studio memory. Prefer REST, fall back to CLI."""
    # REST v1
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:1234/api/v1/models/load",
            data=json.dumps({"model": model}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8", "replace") or "{}")
        if str(body.get("status") or "").lower() == "loaded" or body.get("instance_id"):
            return True, "rest_v1", body
    except Exception as e:
        rest_err = str(e)
    else:
        rest_err = ""

    # CLI fallback
    try:
        proc = subprocess.run(
            [LMS_CLI, "load", model, "-y"],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode == 0 and _lms_is_gpu_loaded(model):
            return True, "cli", {"stdout": (proc.stdout or "")[-400:]}
        return False, "cli", {
            "returncode": proc.returncode,
            "stderr": (proc.stderr or "")[-400:],
            "rest_error": rest_err,
        }
    except Exception as e:
        return False, "cli", {"error": str(e), "rest_error": rest_err}


def _warm_ping(model, timeout=120):
    """Tiny completion so kernels/KV path are hot."""
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:1234/v1/chat/completions",
            data=json.dumps({
                "model": model,
                "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": 1,
                "temperature": 0,
                "stream": False,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=timeout) as r:
            r.read(256)
        return True, ""
    except Exception as e:
        return False, str(e)



def _warm_keepalive_loop(interval_s=600):
    """Keep Hermes + embed GPU-resident without depending on WebUI CSRF."""
    def _run():
        while True:
            try:
                warm_models(
                    models=[HERMES_DEFAULT_MODEL, EMBED_MODEL],
                    ping=True,
                )
            except Exception as exc:
                print(f"[rag-api] warm keepalive error: {exc}", flush=True)
            time.sleep(interval_s)
    t = threading.Thread(target=_run, name="rag-warm-keepalive", daemon=True)
    t.start()
    return t

def warm_models(models=None, ping=True):
    """Ensure listed models are GPU-loaded. Never raises."""
    wanted = list(models or [HERMES_DEFAULT_MODEL, EMBED_MODEL])
    # Always include embed; never warm banned 14B.
    if EMBED_MODEL not in wanted:
        wanted.append(EMBED_MODEL)
    wanted = [m for m in wanted if m and m not in BANNED_WARM_MODELS and "qwen3-14b" not in m]

    states = _lms_model_states()
    results = []
    for model in wanted:
        already = _lms_is_gpu_loaded(model, states)
        entry = {"model": model, "already_loaded": already}
        if already:
            entry["ok"] = True
            entry["action"] = "noop"
        else:
            ok, via, detail = _lms_load_model(model)
            entry["ok"] = ok
            entry["action"] = "load"
            entry["via"] = via
            entry["detail"] = detail
            states = _lms_model_states()
            entry["loaded_after"] = _lms_is_gpu_loaded(model, states)
        if ping and entry.get("ok") and EMBED_MODEL not in model and "embed" not in model.lower():
            pok, perr = _warm_ping(model)
            entry["ping_ok"] = pok
            if perr:
                entry["ping_error"] = perr
        results.append(entry)

    all_ok = all(r.get("ok") for r in results) if results else False
    return {
        "status": "ok" if all_ok else "partial",
        "results": results,
        "loaded_now": sorted([m for m, s in _lms_model_states().items() if s == "loaded"]),
    }

PROJECTS_ROOT  = "/Users/rick/Mounts/RAG_Pool/Projects"
LIBRARY_ROOT   = LIB_ROOT
ELEC_ROOT      = os.path.join(LIBRARY_ROOT, "Electrical Resources")
# Narrow, isolated document root for Jarvis PA RAG P1 citation-evidence gate.
# Distinct URL prefix "Jarvis-N8N-PA/" only; does not touch LIBRARY_ROOT/Vendor
# Data resolution and is NOT inside the ingest-watched RAG_Pool tree.
JARVIS_PA_DOC_PREFIX = "Jarvis-N8N-PA/"
JARVIS_PA_DOC_ROOT   = "/Users/rick/Mounts/Z/DATA/Build Docs/Jarvis-N8N-PA"
WATCH_STATUS   = os.path.expanduser("~/.jarvis_rag_status/library.json")
WATCH_META     = os.path.expanduser("~/.jarvis_rag_watch_meta.json")
try:
    import jarvis_rag_ingest_events as ingest_events
except Exception:
    ingest_events = None

# Only one retrieval/synthesis may use the local model at a time.  The HTTP
# server itself remains concurrent so health, PTT, tools, and operator traffic
# cannot queue behind a slow RAG answer.
RAG_QUERY_GATE = threading.BoundedSemaphore(value=1)

QUERY_CLASS = {
    "parts":   {"topk": 6,  "max_chunk": 700,  "min_score": 0.76},
    "code":    {"topk": 10, "max_chunk": 1000, "min_score": 0.72},
    "default": {"topk": 8,  "max_chunk": 900,  "min_score": 0.74},
}

def lms_loaded_models():
    try:
        req = urllib.request.Request(LMS_BASE + "/models")
        with urllib.request.urlopen(req, timeout=5) as r:
            data = json.loads(r.read())
        return [m.get("id", "") for m in data.get("data", [])]
    except Exception:
        return None

def lms_embed_model_loaded(models):
    if models is None: return False
    return any(EMBED_MODEL in m for m in models)

def lms_chat_model_loaded(models):
    if models is None: return False
    return any(CHAT_MODEL in m for m in models)

def qdrant_health():
    try:
        n = count()
        info = qd("/collections/%s" % COLLECTION, method="GET")
        dim = None
        try: dim = info["result"]["config"]["params"]["vectors"]["size"]
        except Exception: pass
        return True, n, dim
    except Exception:
        return False, -1, None

def build_health():
    models = lms_loaded_models()
    lms_reachable = models is not None
    embed_loaded  = lms_embed_model_loaded(models)
    chat_loaded   = lms_chat_model_loaded(models)
    qdrant_ok, vectors, dimension = qdrant_health()
    ok = lms_reachable and embed_loaded and chat_loaded and qdrant_ok
    payload = {
        "status":               "ok" if ok else "degraded",
        "api_alive":            True,
        "lmstudio_reachable":   lms_reachable,
        "loaded_models":        models if models is not None else [],
        "embed_model_expected": EMBED_MODEL,
        "embed_model_loaded":   embed_loaded,
        "chat_model_expected":  CHAT_MODEL,
        "chat_model_loaded":    chat_loaded,
        "qdrant_reachable":     qdrant_ok,
        "collection":           COLLECTION,
        "vector_count":         vectors,
        "collection_dimension": dimension,
        "port":                 PORT,
    }
    if not chat_loaded:
        payload["status"] = "wrong_model"
        payload["error"]  = "Wrong chat model loaded. Expected: %s" % CHAT_MODEL
        return 503, payload
    if not ok:
        return 503, payload
    return 200, payload

def build_ingest_status():
    """Live ingest event/state for Smedley sidebar and Mk.2 — not idle-only health."""
    if ingest_events is not None:
        try:
            return ingest_events.build_ingest_status()
        except Exception:
            pass
    status = {"status": "unknown", "last_file": None, "last_error": None,
              "quarantined": 0, "quarantine_count": 0, "heartbeat": 0,
              "queue": [], "focus": [], "indicator": "red", "indicator_state": "ALARM"}
    try:
        with open(WATCH_STATUS) as f:
            status.update(json.load(f))
    except Exception:
        pass
    try:
        with open(WATCH_META) as f:
            meta = json.load(f)
            count = len(meta.get("quarantine", {}))
            status["quarantined"] = count
            status["quarantine_count"] = count
    except Exception:
        pass
    return status

RAG_KEYWORDS = re.compile(
    r"\b("
    r"1756|1769|1771|1746|1762|1763|1794|1783|1747"
    r"|controllogix|compactlogix|micrologix|flexlogix|guardlogix|softlogix"
    r"|logix|plc|slc|panelview|powerflex|kinetix|stratix|armorstart"
    r"|honeywell|tdc.?3000|experion|pks|fta|hpm|c300|hc.?900|controledge|uio"
    r"|mu.?tdid|mu.?taih|900[a-z0-9]+"
    r"|nec|nfpa|nema|ieee|ansi|iec|osha|article \d+"
    r"|conduit|raceway|cable tray|junction box|mcc|panel"
    r"|motor|starter|contactor|relay|breaker|fuse|disconnect|vfd|inverter"
    r"|4.?20|analog|digital|i/o|io card|wiring|terminal|tb\d"
    r"|twisted pair|shielded|awg|conductor|cable"
    r"|poe|ethernet switch|managed switch|unmanaged"
    r"|transmitter|sensor|thermocouple|rtd|pressure|flow|level|temperature"
    r"|interlock|p&id|instrument|loop|dcs|scada|hmi"
    r"|coin|morgan|peace dollar|half dollar|quarter|dime|nickel|penny"
    r"|mint|mintmark|vf\b|xf\b|ms\d+|uncirculated|redbook"
    r"|seated liberty|capped bust|walking liberty|barber|buffalo|wheat"
    r"|shipwreck|numismatic|pcgs|ngc"
    r"|part number|cat\.? ?no|catalog|datasheet|spec sheet|manual|drawing"
    r"|vendor|manufacturer|model number|current draw|power supply|wattage|ampere"
    r"|brewton|stevenson|westrock|nutrien|arkansas|clarifier|dewatering"
    r"|gp\b|georgia.?pacific|international.?paper|domtar|sappi|clearwater"
    r"|thunderdome|smedley|hal9000|hal\b|prometheus|guardian|plato"
    r"|ibuypower|mac.?studio|truenas|legion|m1.?ultra"
    r"|machine spec|computer spec|hardware spec|network map|static.?ip|ip.?map"
    r"|digital empire|fleet"
    r"|excavation|backfill|earthwork|grading|compaction|subgrade|embankment"
    r"|trench|trenching|shoring|sheeting|fill material|trench fill|select fill"
    r"|geotechnical|bearing capacity|drainage|erosion|slope"
    r"|concrete|reinforcing|rebar|formwork|footing|foundation|slab|pier"
    r"|structural steel|anchor bolt|grout|epoxy|embed|expansion joint"
    r"|piping|pipeline|pipe spec|valve|flange|gasket|fitting"
    r"|insulation|heat tracing|steam|cooling water|process water|hydraulic"
    r"|pump|compressor|blower|fan|agitator|mixer|centrifuge"
    r"|digester|bleaching|pulp|fiber|kraft|black liquor|white liquor|green liquor"
    r"|tall oil|recovery boiler|lime kiln|causticizer|washer|screen|cleaner"
    r"|headbox|forming|press|dryer|reel|winder|coater|calendar"
    r"|procemex|camera|web break|sheet break"
    r"|0[0-9]{4}[a-z]{0,3}|1[0-9]{4}[a-z]{0,3}|2[0-9]{4}[a-z]{0,3}"
    r"|site.?specific|installation.?standard|design.?criteria|project.?spec"
    r"|specification|rev\s*\d+|revision \d+"
    r"|ground\s*wire|grounding|grounded|ungrounded|equipment ground|egc|gec|bonding|bond wire|neutral|service entrance|service conductor|ampere|200a|400a|100a|60a|voltage drop|ampacity|overcurrent|ocpd|gfci|afci|arc fault|ground fault|wire size|conductor size|gauge|awg|kcmil|mcm|wire gauge"
    r")\b",
    re.IGNORECASE
)

def needs_rag(query):
    """Broad-net RAG gate.

    The corpus covers NEC, NFPA, Allen-Bradley, Honeywell, project specs,
    coins, fleet docs, and more. If a query could plausibly be answered by
    any of those sources, send it to RAG. Only skip RAG for queries that are
    clearly casual conversation with no technical or reference content.

    Rules:
    - Any query with a keyword hit goes to RAG (legacy list kept as fast path)
    - Any query >= 5 words that isn't a pure greeting/chitchat goes to RAG
    - Short queries (< 5 words) require a keyword hit
    """
    q = query.strip()
    if not q:
        return False

    # Fast path: legacy keyword list still catches obvious hits immediately
    if RAG_KEYWORDS.search(q):
        return True

    # Broad net: longer queries that aren't pure chitchat go to RAG.
    # Pure chitchat = no nouns, just greetings or meta questions about Claude.
    words = q.split()
    if len(words) >= 5:
        # Exclude obvious non-corpus queries
        chitchat = re.compile(
            r"^(hi|hello|hey|thanks|thank you|good morning|good afternoon|"
            r"good evening|how are you|what can you do|who are you|"
            r"what are you|tell me a joke|write me a|help me write|"
            r"can you write|please write|draft me|compose a)\b",
            re.IGNORECASE
        )
        if not chitchat.match(q):
            return True

    return False
def get_query_class(query):
    q = query.lower()
    if any(w in q for w in ["part number", "cat no", "catalog number", "part no"]): return "parts"
    if any(w in q for w in ["nec", "nfpa", "article", "cable tray", "conduit fill", "code"]): return "code"
    return "default"

def needs_catalog_clarification(query):
    return None

def expand_query(query):
    q = query.lower()
    extras = []
    if "1756" in q and any(w in q for w in ["rack", "capacity", "slots", "slot"]):
        extras += ["ControlLogix chassis slots", "1756-A4 1756-A7 1756-A10 1756-A13 1756-A17 slot capacity"]
    if ("1756" in q or "controllogix" in q) and any(w in q for w in ["power supply", "pa75", "pa72", "pb75"]):
        extras += ["ControlLogix power supply backplane power", "1756-PA75 1756-PA72 chassis power supply specifications"]
    if "1756" in q and "digital input" in q:
        extras += ["1756-IB16 1756-IA16 1756-IG16 wiring diagram terminal", "ControlLogix digital input module field wiring"]
    if "1756" in q and "digital output" in q:
        extras += ["1756-OB16 1756-OA16 wiring diagram terminal", "ControlLogix digital output module field wiring"]
    if "1756" in q and "analog input" in q:
        extras += ["1756-IF16 1756-IF8 wiring diagram terminal", "ControlLogix analog input module field wiring"]
    if "1756" in q and "analog output" in q:
        extras += ["1756-OF8 1756-OF4 wiring diagram terminal", "ControlLogix analog output module field wiring"]
    if "stratix" in q and any(w in q for w in ["current", "power", "draw", "consumption", "wattage"]):
        extras += ["Stratix power consumption input current", "1783 Stratix switch power requirements watts"]
    if "1756" in q and any(w in q for w in ["enet", "ethernet", "network"]):
        extras += ["1756-ENET 1756-ENBT 1756-EN2T Ethernet communication module"]
    if any(w in q for w in ["fta", "field termination"]):
        extras += ["FTA field termination assembly wiring terminal honeywell"]
    if "cable tray" in q:
        extras += ["NEC Article 392 cable tray fill ampacity conductors"]
    if "conduit" in q and any(w in q for w in ["fill", "capacity", "conductors"]):
        extras += ["NEC Article 358 EMT conduit fill table conductors"]
    if any(w in q for w in ["excavation", "fill", "trench", "earthwork", "grading", "backfill", "compaction", "embankment"]):
        extras += [
            "02315 Excavation and Fill Brewton specification",
            "excavation trench fill subgrade compaction select fill borrow",
            "02300 earthwork grading Brewton civil",
        ]
    if "brewton" in q:
        extras += ["GP Brewton site specification Brewton Mill", "Brewton Specs electrical installation standard"]
    if any(w in q for w in ["thunderdome", "smedley", "hal9000", "prometheus", "guardian", "plato"]):
        extras += ["machine specs computer hardware network fleet", "Digital Empire roles responsibilities"]
    if not extras: return query
    return query + "\n" + "\n".join(extras)

# ---------- pinned source search ----------
PINNED_SOURCE_TRIGGERS = [
    (["excavation", "fill", "trench"],      "02315",  3),
    (["brewton", "electrical"],                       "190275", 3),
]

def pinned_source_hits(query, qv):
    q = query.lower()
    pinned = []
    seen_sources = set()
    for triggers, source_match, limit in PINNED_SOURCE_TRIGGERS:
        if not any(t in q for t in triggers):
            continue
        try:
            body = {
                "vector": qv,
                "limit": limit,
                "with_payload": True,
                "filter": {
                    "must": [
                        {"key": "source", "match": {"text": source_match}},
                        {"is_empty": {"key": "project"}},
                    ]
                }
            }
            hits = qd("/collections/%s/points/search" % COLLECTION, body).get("result", [])
            for h in hits:
                src = h["payload"].get("source", "")
                if src not in seen_sources:
                    pinned.append(h)
                    seen_sources.add(src)
        except Exception as e:
            sys.stderr.write("[rag-api] pinned search error: %s\n" % e)
    return pinned, seen_sources

# ---------- folder-driven category routing (v15) ----------
# Every subfolder of Electrical Resources is a route. The folder IS the category.
# Token matching maps query words -> folder name words. One alias handles the
# only mismatch: people say "NEC" but the folder is "NFPA - Data".
#
# NEC/NFPA alias: any of these tokens in the query -> route to "NFPA - Data"
NEC_TOKENS = {"nec", "nfpa", "nema", "article"}

_FOLDER_CACHE = {"folders": None, "ts": 0}

def elec_folders():
    """Return list of (folder_name, token_set) for subfolders of Electrical Resources.
    Cached 10 minutes. Discovered from disk — adding a folder just works."""
    now = time.time()
    if _FOLDER_CACHE["folders"] is not None and (now - _FOLDER_CACHE["ts"]) < 600:
        return _FOLDER_CACHE["folders"]
    folders = []
    try:
        for d in os.listdir(ELEC_ROOT):
            if os.path.isdir(os.path.join(ELEC_ROOT, d)):
                toks = set(re.findall(r"[a-z0-9]+", d.lower()))
                folders.append((d, toks))
    except Exception as e:
        sys.stderr.write("[rag-api] elec_folders scan error: %s\n" % e)
    _FOLDER_CACHE["folders"] = folders
    _FOLDER_CACHE["ts"] = now
    return folders

def category_for_query(query):
    """Return (folder_name, match_token) if the query names an Electrical Resources
    category folder, else (None, None).

    Priority: NEC/NFPA alias first (explicit), then token overlap with folder names.
    If multiple folders match, pick the one with the longest matching token (most specific)."""
    qtoks = set(re.findall(r"[a-z0-9]+", query.lower()))

    # NEC/NFPA alias — must check before token scan so "nec" doesn't partially
    # match something else before we get to "NFPA - Data"
    if qtoks & NEC_TOKENS:
        # Verify "NFPA - Data" actually exists on disk
        for fname, _ in elec_folders():
            if "nfpa" in fname.lower() or "data" in fname.lower():
                sys.stderr.write("[rag-api] NEC/NFPA alias -> folder '%s'\n" % fname)
                sys.stderr.flush()
                return fname, "nec/nfpa"

    # General token overlap: any folder token that appears in the query
    best_folder, best_tok = None, ""
    for fname, ftoks in elec_folders():
        # Skip stop-words that appear in query but aren't distinctive folder tokens
        overlap = qtoks & ftoks - {"and", "or", "the", "of", "in", "data", "electrical", "schedules", "schedule", "spreadsheets", "spreadsheet", "worksheets", "worksheet", "resources", "gp"}
        if overlap:
            tok = max(overlap, key=len)   # most specific matching token
            if len(tok) > len(best_tok):
                best_folder, best_tok = fname, tok

    if best_folder:
        sys.stderr.write("[rag-api] folder route: query tok '%s' -> '%s'\n" % (best_tok, best_folder))
        sys.stderr.flush()
    return best_folder, best_tok or None

def rag_search(query):
    cls = get_query_class(query)
    cfg = QUERY_CLASS[cls]
    expanded = expand_query(query)
    qv = embed([expanded])[0]

    # A named publication is a document-identity request, not a semantic
    # similarity request.  Resolve it through the validated alias registry and
    # restrict context to that document so a near-family manual cannot answer
    # in its place (for example TD002 when the user asked for TD005).
    exact_publications = _exact_publication_matches(query, cfg["topk"])
    if exact_publications is not None:
        if not exact_publications:
            return [], cls, cfg["max_chunk"], None
        source = exact_publications[0]["source"]
        stem = os.path.splitext(os.path.basename(source))[0]
        body = {
            "vector": qv,
            "limit": cfg["topk"],
            "with_payload": True,
            "filter": {
                "must": [
                    {"key": "source", "match": {"text": stem}},
                    {"is_empty": {"key": "project"}},
                ]
            },
        }
        exact_hits = qd("/collections/%s/points/search" % COLLECTION, body).get("result", [])
        exact_hits = [
            hit for hit in exact_hits
            if hit.get("payload", {}).get("source") == source
        ]
        if exact_hits:
            # A document-identity request that resolved through the validated
            # alias registry is grounded by construction (identity + source +
            # sidecar locator already verified) — it never needs deep-model
            # synthesis, so the caller can bypass model routing entirely and
            # stay well under any client-side timeout.
            return exact_hits, cls, cfg["max_chunk"], exact_publications[0]
        # The registry says the document is indexed but its chunks are not
        # usable.  Fail closed instead of substituting a related publication.
        return [], cls, cfg["max_chunk"], None

    # Pinned source pass — guaranteed doc presence for known queries
    pinned, pinned_sources = pinned_source_hits(query, qv)

    # Folder-driven routing: if the query names a category, pull a large pool and
    # front-load that folder's chunks. Same proven pattern as v14 Brewton boosting.
    folder, match_tok = category_for_query(query)
    pool_limit = 200 if folder else cfg["topk"]
    body = {"vector": qv, "limit": pool_limit, "with_payload": True,
            "filter": {"must": [{"is_empty": {"key": "project"}}]}}
    pool = qd("/collections/%s/points/search" % COLLECTION, body).get("result", [])

    # General results — normal score gating over the top of the pool
    top = pool[:cfg["topk"]]
    gated = [h for h in top if h.get("score", 0) >= cfg["min_score"]]
    general = gated if len(gated) >= 3 else pool[:5]

    # Category folder hits — pulled to front so the right docs are in context.
    # Source paths contain "Electrical Resources/<FolderName>/..." so matching
    # the folder name (lowercased) against the source string is reliable.
    folder_hits = []
    if folder:
        folder_key = folder.lower()
        folder_budget = max(3, cfg["topk"] // 2)
        folder_hits = [
            h for h in pool
            if folder_key in h["payload"].get("source", "").lower()
        ][:folder_budget]
        sys.stderr.write("[rag-api] folder='%s' -> %d chunk(s) front-loaded\n"
                         % (folder, len(folder_hits)))
        sys.stderr.flush()

    # Merge: pinned -> folder -> general (dedup by chunk id)
    merged, seen_ids = [], set()
    for group in (pinned, folder_hits, general):
        for h in group:
            hid = h.get("id")
            if hid not in seen_ids:
                merged.append(h)
                seen_ids.add(hid)
    hits = merged[:cfg["topk"]]

    return hits, cls, cfg["max_chunk"], None

# ---------- model routing (NON-keyword) ----------
MODEL_ROUTE_STRONG_SCORE = 0.74
MODEL_ROUTE_MIN_HITS     = 3

def choose_model(hits):
    if not hits:
        return CHAT_MODEL_DEEP, "no hits -> deep"
    top = hits[0].get("score", 0.0)
    if top >= MODEL_ROUTE_STRONG_SCORE and len(hits) >= MODEL_ROUTE_MIN_HITS:
        return CHAT_MODEL_FAST, "strong top=%.3f hits=%d -> fast" % (top, len(hits))
    return CHAT_MODEL_DEEP, "weak top=%.3f hits=%d -> deep" % (top, len(hits))

def synthesize(question, hits, max_chunk, model=None):
    from api.argus_review_contract import filter_hits, grounded_answer
    grounded = grounded_answer(question, filter_hits(hits, COLLECTION))
    answer = grounded['answer']
    for citation in grounded['citations']:
        answer += "\n\nSource: %s; PDF page %s; source SHA-256 %s; support: %s" % (citation['source'], citation['pdf_page'], citation['source_hash'], citation['support'])
    return answer

def clean_for_speech(text):
    # Strip the Sources block entirely
    text = re.sub(r"\*\*Sources:\*\*.*$", "", text, flags=re.S | re.I)
    # Strip markdown doc links: 📄 [name](url) -> nothing
    text = re.sub(r"📄\s*\[[^\]]+\]\([^)]+\)", "", text)
    # Convert bare bracket citations [filename.pdf] -> spoken stem
    def bracket_to_spoken(m):
        inner = m.group(1).strip()
        fname = inner.split("/")[-1]
        stem = re.sub(r"\.[a-zA-Z0-9]{2,5}$", "", fname)
        stem = re.sub(r"[-_]", " ", stem).strip()
        return stem if stem else ""
    text = re.sub(r"\[([^\]]+)\]", bracket_to_spoken, text)
    text = re.sub(r"\([^)]*https?://[^)]*\)", "", text)
    text = re.sub(r"\*{1,3}([^*]*)\*{1,3}", r"\1", text)
    text = re.sub(r"^\s*\d+\.\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-•·▪▸]\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"^#+\s+", "", text, flags=re.MULTILINE)
    text = re.sub(r"\s+", " ", text)
    return text.strip()
def format_response(answer, hits):
    seen, links = {}, []
    for h in hits:
        src = h["payload"]["source"]
        if src not in seen:
            fname = os.path.basename(src)
            rel = src.replace("\\", "/")
            url = corpus_webui_path(src)
            links.append({"source": src, "url": url,
                           "markdown": "\U0001f4c4 [%s](%s)" % (fname, url),
                           "score": round(h.get("score", 0.0), 3),
                           "plato_unc": plato_unc_for_source(src),
                           "lan_url": corpus_lan_url(src)})
            seen[src] = True
    answer_with_links = answer
    if links:
        answer_with_links += "\n\n**Sources:**\n" + "\n".join(l["markdown"] for l in links)
    return {"rag_needed": True, "answer": answer_with_links, "answer_plain": answer,
            "links": links, "chunks_found": len(hits),
            "top_score": round(hits[0].get("score", 0.0), 3) if hits else 0.0}
def _safe_name(name): return re.sub(r"[^\w\-\. ]", "", name).strip()

def list_projects():
    os.makedirs(PROJECTS_ROOT, exist_ok=True)
    return sorted([d for d in os.listdir(PROJECTS_ROOT) if os.path.isdir(os.path.join(PROJECTS_ROOT, d))])

def create_project(name):
    name = _safe_name(name)
    if not name: raise ValueError("Invalid project name")
    p = os.path.join(PROJECTS_ROOT, name)
    for sub in ["uploads", "sessions", "notes"]:
        os.makedirs(os.path.join(p, sub), exist_ok=True)
    return name

def list_project_files(project):
    ud = os.path.join(PROJECTS_ROOT, _safe_name(project), "uploads")
    if not os.path.isdir(ud): return []
    return sorted([f for f in os.listdir(ud) if os.path.isfile(os.path.join(ud, f))])

def list_sessions(project):
    sd = os.path.join(PROJECTS_ROOT, _safe_name(project), "sessions")
    if not os.path.isdir(sd): return []
    sessions = []
    for f in sorted(os.listdir(sd), reverse=True):
        if f.endswith(".json"):
            try:
                with open(os.path.join(sd, f)) as fh: data = json.load(fh)
                sessions.append({"id": f[:-5], "name": data.get("name", f[:-5]),
                                  "created": data.get("created", ""), "messages": len(data.get("messages", []))})
            except Exception:
                sessions.append({"id": f[:-5], "name": f[:-5], "created": "", "messages": 0})
    return sessions

def save_session(project, name, messages):
    sd = os.path.join(PROJECTS_ROOT, _safe_name(project), "sessions")
    os.makedirs(sd, exist_ok=True)
    ts = time.strftime("%Y-%m-%dT%H:%M:%S")
    slug = re.sub(r"[^\w\-]", "-", name.lower())[:40] if name else "session"
    session_id = "%s_%s" % (time.strftime("%Y-%m-%d_%H%M"), slug)
    with open(os.path.join(sd, session_id + ".json"), "w") as f:
        json.dump({"project": _safe_name(project), "name": name, "created": ts, "messages": messages}, f, indent=2)
    return session_id

def load_session(project, session_id):
    path = os.path.join(PROJECTS_ROOT, _safe_name(project), "sessions", _safe_name(session_id) + ".json")
    if not os.path.isfile(path): raise FileNotFoundError("Session not found: %s" % session_id)
    with open(path) as f: return json.load(f)

_LIBRARY_FOLDER_LIST_CACHE = {"ts": 0.0, "folders": None, "lock": threading.Lock()}
_LIBRARY_FOLDER_TTL_S = 300.0
_LIBRARY_FOLDER_CACHE_FILE = os.path.expanduser("~/.jarvis_rag_status/library_folders.json")
_PREFERRED_LIBRARY_FOLDER = "Vendor Data/Allen Bradley/1756"


def _library_folder_sort_key(name):
    rel = str(name or "")
    if rel == _PREFERRED_LIBRARY_FOLDER:
        return (0, rel.lower())
    if rel.startswith("Vendor Data"):
        return (1, rel.lower())
    if rel.startswith("Electrical Resources"):
        return (2, rel.lower())
    return (3, rel.lower())


def _seed_library_folders():
    folders = []
    if os.path.isdir(LIBRARY_ROOT):
        try:
            with os.scandir(LIBRARY_ROOT) as it:
                for ent in it:
                    if ent.name.startswith("."):
                        continue
                    try:
                        if ent.is_dir(follow_symlinks=False):
                            folders.append(ent.name)
                    except OSError:
                        continue
        except OSError:
            pass
    preferred = _PREFERRED_LIBRARY_FOLDER
    if os.path.isdir(os.path.join(LIBRARY_ROOT, preferred)):
        folders.extend([preferred, "Vendor Data", "Vendor Data/Allen Bradley"])
    return sorted(set(folders), key=_library_folder_sort_key)


def _walk_library_folders():
    """Complete directory-only listing of RAG Pool Library ingest destinations."""
    if not os.path.isdir(LIBRARY_ROOT):
        return []
    folders = []
    queue = [(LIBRARY_ROOT, "", 0)]
    while queue:
        base, rel, depth = queue.pop(0)
        if rel:
            folders.append(rel)
        if depth >= 4:
            continue
        try:
            with os.scandir(base) as it:
                children = [ent for ent in it if not ent.name.startswith(".")]
        except OSError:
            continue
        children.sort(key=lambda ent: (0 if ent.name in {"Vendor Data", "Allen Bradley", "1756", "Electrical Resources"} else 1, ent.name.lower()))
        for ent in children:
            try:
                if not ent.is_dir(follow_symlinks=False):
                    continue
            except OSError:
                continue
            child_rel = ent.name if not rel else rel + "/" + ent.name
            queue.append((ent.path, child_rel, depth + 1))
    preferred = _PREFERRED_LIBRARY_FOLDER
    if os.path.isdir(os.path.join(LIBRARY_ROOT, preferred)):
        folders.extend([preferred, "Vendor Data", "Vendor Data/Allen Bradley"])
    return sorted(set(folders), key=_library_folder_sort_key)


def _load_library_folder_disk_cache():
    try:
        with open(_LIBRARY_FOLDER_CACHE_FILE, encoding="utf-8") as handle:
            payload = json.load(handle)
        folders = payload.get("folders") if isinstance(payload, dict) else None
        if isinstance(folders, list) and folders and all(isinstance(x, str) for x in folders[:8]):
            return folders
    except Exception:
        return None
    return None


def _save_library_folder_disk_cache(folders):
    try:
        os.makedirs(os.path.dirname(_LIBRARY_FOLDER_CACHE_FILE), exist_ok=True)
        tmp = _LIBRARY_FOLDER_CACHE_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump({"updated": time.time(), "folders": folders}, handle)
        os.replace(tmp, _LIBRARY_FOLDER_CACHE_FILE)
    except Exception:
        pass


def list_library_folders(parent=""):
    """Return only immediate RAG Pool directories for the compact picker.

    The folder control is an ingest destination picker, not a corpus browser.
    It must never recursively enumerate the library or return files.
    """
    if not os.path.isdir(LIBRARY_ROOT):
        return []
    rel = str(parent or "").replace("\\", "/").strip("/")
    parts = [part for part in rel.split("/") if part and part not in {".", ".."}]
    target = os.path.abspath(os.path.join(LIBRARY_ROOT, *parts))
    root = os.path.abspath(LIBRARY_ROOT)
    if os.path.commonpath([root, target]) != root or not os.path.isdir(target):
        return []
    try:
        with os.scandir(target) as entries:
            return sorted(
                (entry.name for entry in entries
                 if not entry.name.startswith(".") and entry.is_dir(follow_symlinks=False)),
                key=str.lower,
            )
    except OSError:
        return []


def _refresh_library_folders_background():
    try:
        folders = _walk_library_folders() or _seed_library_folders()
        with _LIBRARY_FOLDER_LIST_CACHE["lock"]:
            _LIBRARY_FOLDER_LIST_CACHE["folders"] = folders
            _LIBRARY_FOLDER_LIST_CACHE["ts"] = time.time()
        _save_library_folder_disk_cache(folders)
    except Exception:
        pass


def create_library_folder(name):
    rel = str(name or "").replace("\\", "/").strip("/")
    parts = [re.sub(r"[^\w\-\. ]", "_", p).strip() for p in rel.split("/") if p and p not in {".", ".."}]
    if not parts:
        raise ValueError("Invalid folder name")
    target = os.path.join(LIBRARY_ROOT, *parts)
    if os.path.isdir(target):
        raise ValueError("Folder already exists: %s" % "/".join(parts))
    os.makedirs(target)
    rel_name = "/".join(parts)
    with _LIBRARY_FOLDER_LIST_CACHE["lock"]:
        current = [x for x in (_LIBRARY_FOLDER_LIST_CACHE["folders"] or []) if isinstance(x, str)]
        if rel_name not in current:
            current.append(rel_name)
        _LIBRARY_FOLDER_LIST_CACHE["folders"] = sorted(current, key=_library_folder_sort_key)
        _LIBRARY_FOLDER_LIST_CACHE["ts"] = time.time()
    _save_library_folder_disk_cache(_LIBRARY_FOLDER_LIST_CACHE["folders"])
    return rel_name

def save_upload(project, filename, data):
    ud = os.path.join(PROJECTS_ROOT, _safe_name(project), "uploads")
    os.makedirs(ud, exist_ok=True)
    fname = re.sub(r"[^\w\-\. ]", "_", os.path.basename(filename))
    with open(os.path.join(ud, fname), "wb") as f: f.write(data)
    return fname

def save_ingest_upload(folder, filename, data):
    rel = folder.replace("\\", "/").strip("/")
    parts = [re.sub(r"[^\w\-\. ]", "_", p).strip() for p in rel.split("/") if p and p not in {".", ".."}]
    if not parts:
        raise ValueError("Invalid folder name")
    target_dir = os.path.join(LIBRARY_ROOT, *parts)
    if not os.path.isdir(target_dir): raise ValueError("Library folder does not exist: %s" % folder)
    fname = re.sub(r"[^\w\-\. ]", "_", os.path.basename(filename))
    dest = os.path.join(target_dir, fname)
    with open(dest, "wb") as f: f.write(data)
    if ingest_events is not None:
        try:
            ingest_events.record_file_event(dest, "detected")
            ingest_events.record_file_event(dest, "queued")
        except Exception:
            pass
    return fname

def parse_multipart(handler):
    ctype = handler.headers.get("Content-Type", "")
    raw = handler.rfile.read(int(handler.headers.get("Content-Length", 0)))
    m = re.search(r"boundary=([^\s;]+)", ctype)
    if not m: raise ValueError("No boundary in Content-Type")
    for part in raw.split(("--" + m.group(1)).encode()):
        if b"filename=" not in part: continue
        fn_m = re.search(rb'filename="([^"]+)"', part)
        if not fn_m: continue
        bs = part.find(b"\r\n\r\n")
        if bs == -1: continue
        # Splitting on the multipart boundary leaves exactly one framing CRLF
        # after the payload.  Remove that delimiter only; rstrip() also removes
        # legitimate trailing bytes from PDFs and other binary uploads.
        payload = part[bs+4:]
        if payload.endswith(b"\r\n"):
            payload = payload[:-2]
        return fn_m.group(1).decode("utf-8", "replace"), payload
    raise ValueError("No file part found in upload")

class RAGHandler(BaseHTTPRequestHandler):

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length", 0))
        return json.loads(self.rfile.read(n)) if n else {}

    def _qs(self):
        if "?" not in self.path: return {}
        params = {}
        for part in self.path.split("?", 1)[1].split("&"):
            if "=" in part:
                k, v = part.split("=", 1)
                params[urllib.parse.unquote_plus(k)] = urllib.parse.unquote_plus(v)
        return params

    def _path(self): return self.path.split("?")[0]

    def _client_is_loopback(self):
        return is_loopback_address(self.client_address[0])

    def _proxy_tools(self, upstream_path, method="GET"):
        data = None
        headers = {}
        if method == "POST":
            data = json.dumps(self._body()).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(
            TOOLS_BASE + upstream_path,
            data=data,
            headers=headers,
            method=method,
        )
        try:
            with urllib.request.urlopen(req, timeout=12) as response:
                self._json(response.getcode(), json.loads(response.read()))
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read())
            except Exception:
                payload = {"error": "tools API HTTP %s" % e.code}
            self._json(e.code, payload)
        except Exception as e:
            self._json(502, {"error": "tools API unavailable", "detail": str(e)})

    def _ptt_get(self, p):
        if not self._client_is_loopback():
            self._json(403, {"error": "loopback only"})
            return True
        if p == "/ptt/active-session":
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            instance = (qs.get("instance") or [None])[0]
            try:
                self._json(200, get_browser_session(instance))
            except PttBridgeError as e:
                self._json(400, {"error": str(e)})
            return True
        if p == "/ptt/audio-route":
            status = get_ptt_status()
            self._json(
                200,
                build_public_route_status(
                    active_route=status.get("active_route"),
                    room_available=bool(status.get("room_available")),
                    headset_available=bool(status.get("headset_available")),
                    route_switching=bool(status.get("route_switching")),
                ),
            )
            return True
        if p == "/ptt/status":
            self._json(200, get_public_ptt_status())
            return True
        if p == "/ptt/speech-meter":
            query = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            known_generation = (query.get("generation") or [""])[0]
            self._json(200, get_argus_speech_meter(known_generation))
            return True
        return False

    def _ptt_post(self, p):
        if not self._client_is_loopback():
            self._json(403, {"error": "loopback only"})
            return True
        if p == "/ptt/active-session":
            try:
                body = self._body()
                session_id = (body.get("session_id") or "").strip()
                if not session_id:
                    self._json(400, {"error": "session_id required"})
                    return True
                instance = body.get("instance") or body.get("ptt_instance")
                self._json(
                    200,
                    post_browser_session(
                        session_id,
                        instance,
                        client_id=body.get("client_id"),
                        claim=body.get("claim", False),
                    ),
                )
            except PttBridgeError as e:
                self._json(400, {"error": str(e)})
            return True
        if p == "/ptt/heartbeat":
            try:
                self._json(200, post_pedal_heartbeat(self._body()))
            except PttBridgeError as e:
                self._json(400, {"error": str(e)})
            return True
        if p == "/ptt/audio-route":
            try:
                body = self._body()
                route = (body.get("route") or "").strip().lower()
                if not route:
                    self._json(400, {"error": "route required"})
                    return True
                if route == "mute":
                    result = set_output_muted(True)
                    stop_speak_async()
                else:
                    result = set_desired_route(route)
                    _apply_macos_route_defaults(route)
                self._json(200, result)
            except PttAudioRouteError as e:
                self._json(400, {"error": str(e)})
            return True
        return False

    def _operator_get(self, p):
        ensure_seed()
        if p == "/operators":
            self._json(200, {"operators": list_operators(), "active": get_active_operator()["operator_id"]})
            return True
        if p == "/operators/active/voice":
            self._json(200, get_active_voice())
            return True
        if p == "/operators/active":
            self._json(200, get_active_operator())
            return True
        if p.startswith("/operators/"):
            operator_id = p[len("/operators/"):].strip("/")
            if not operator_id:
                self._json(404, {"error": "not found"})
                return True
            try:
                self._json(200, get_operator(operator_id))
            except OperatorStoreError as e:
                self._json(404, {"error": str(e)})
            return True
        return False

    def _operator_post(self, p):
        ensure_seed()
        if p == "/operators/active":
            try:
                body = self._body()
                operator_id = (body.get("operator_id") or "").strip()
                if not operator_id:
                    self._json(400, {"error": "operator_id required"})
                    return True
                self._json(200, set_active_operator(operator_id))
            except OperatorStoreError as e:
                self._json(400, {"error": str(e)})
            return True
        if p == "/operators":
            try:
                self._json(200, upsert_operator(self._body()))
            except OperatorStoreError as e:
                self._json(400, {"error": str(e)})
            return True
        return False


    def _corpus_resolve(self, rel_path):
        rel = (rel_path or "").lstrip("/")
        # Isolated Jarvis PA RAG P1 document root (citation-evidence gate). Checked
        # first via an unambiguous prefix; falls through to LIBRARY_ROOT unchanged
        # for every other path.
        if rel.startswith(JARVIS_PA_DOC_PREFIX):
            jp_rel = rel[len(JARVIS_PA_DOC_PREFIX):]
            jp_full = os.path.normpath(os.path.join(JARVIS_PA_DOC_ROOT, jp_rel))
            jp_root = os.path.normpath(JARVIS_PA_DOC_ROOT)
            if jp_full != jp_root and not jp_full.startswith(jp_root + os.sep):
                self.send_error(403, "Forbidden")
                return None
            if not os.path.isfile(jp_full):
                self.send_error(404, "Not found: %s" % rel)
                return None
            return jp_full, os.path.splitext(jp_full.lower())[1], os.path.basename(jp_full)
        full_path = os.path.normpath(os.path.join(LIBRARY_ROOT, rel))
        root = os.path.normpath(LIBRARY_ROOT)
        if full_path != root and not full_path.startswith(root + os.sep):
            self.send_error(403, "Forbidden")
            return None
        if not os.path.isfile(full_path):
            self.send_error(404, "Not found: %s" % rel)
            return None
        return full_path, os.path.splitext(full_path.lower())[1], os.path.basename(full_path)

    def _serve_doc(self, rel_path):
        resolved = self._corpus_resolve(rel_path)
        if resolved is None:
            return
        full_path, ext, fname = resolved
        ct = CONTENT_TYPES.get(ext, "application/octet-stream")
        try:
            size = os.path.getsize(full_path)
            fh = open(full_path, "rb")
        except OSError as e:
            self.send_error(503, "Corpus file unavailable: %s" % e)
            return
        try:
            self.send_response(200)
            self.send_header("Content-Type", ct)
            self.send_header("Content-Length", str(size))
            disp = "inline" if ext == ".pdf" else "attachment"
            self.send_header("Content-Disposition", '%s; filename="%s"' % (disp, fname))
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            if self.command == "HEAD":
                return
            while True:
                chunk = fh.read(CHUNK_SIZE)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        except BrokenPipeError:
            pass
        except Exception as e:
            sys.stderr.write("doc serve error [%s]: %s\n" % (rel_path, e))
            sys.stderr.flush()
        finally:
            try:
                fh.close()
            except Exception:
                pass

    def _serve_preview(self, rel_path):
        import re as _re
        resolved = self._corpus_resolve(rel_path)
        if resolved is None:
            return
        full_path, ext, fname = resolved
        if ext in (".doc", ".docx", ".rtf", ".txt"):
            try:
                result = subprocess.run(
                    ["/usr/bin/textutil", "-convert", "html", "-stdout", full_path],
                    capture_output=True,
                    timeout=30,
                )
                if result.returncode == 0:
                    raw = result.stdout.decode("utf-8", "replace")
                    body_match = _re.search(r"<body[^>]*>(.*?)</body>", raw, _re.S | _re.I)
                    body_content = body_match.group(1) if body_match else raw
                    body_content = _re.sub(r"color\s*:\s*#[0-9a-fA-F]+\s*;?", "", body_content)
                    body_content = _re.sub(r"color\s*:\s*rgb\([^)]+\)\s*;?", "", body_content)
                    page = """<!doctype html><html><head>
<meta charset="utf-8"><meta name="color-scheme" content="light"><title>{fname}</title>
<style>html,body{{background:#fff !important;color:#111 !important}}
body{{font:14px/1.7 Arial,sans-serif;padding:32px;max-width:960px;margin:0 auto}}
table{{border-collapse:collapse;width:100%;margin:1em 0}}
th{{background:#f0f0f0;padding:8px 12px;border:1px solid #ccc}}
td{{padding:7px 12px;border:1px solid #ccc}}
.dh{{border-bottom:2px solid #333;margin-bottom:20px;padding-bottom:10px}}
.dl a{{color:#0b57d0}}
</style></head><body>
<div class="dh"><b>📄 {fname}</b><br>
<span style="font-size:11px;color:#666">{rel_path}</span>
<div class="dl" style="margin-top:8px;font-size:12px">
<a href="{download}">Download original</a>
</div></div>
{body_content}</body></html>""".format(
                        fname=fname,
                        rel_path=rel_path,
                        body_content=body_content,
                        download="%s/doc/%s"
                        % (
                            WEBUI_CORPUS_SIDECAR,
                            urllib.parse.quote(rel_path.replace("\\", "/")),
                        ),
                    )
                    encoded = page.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(encoded)))
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Access-Control-Allow-Origin", "*")
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(encoded)
                    return
            except Exception as e:
                sys.stderr.write("preview error [%s]: %s\n" % (rel_path, e))
                sys.stderr.flush()
        self._serve_doc(rel_path)


    def do_HEAD(self):
        p = self._path()
        if p.startswith("/doc/"):
            self._serve_doc(urllib.parse.unquote(p[len("/doc/"):]))
        elif p.startswith("/preview/"):
            self._serve_preview(urllib.parse.unquote(p[len("/preview/"):]))
        else:
            self.send_error(404, "not found")

    def do_GET(self):
        p = self._path(); qs = self._qs()
        if p == "/health":
            code, payload = build_health(); self._json(code, payload)
        elif p == "/tools/health":
            self._proxy_tools("/health")
        elif p == "/ingest-status":
            if qs.get("monitor") == "1":
                try:
                    if ingest_events is None:
                        raise ValueError("Watcher status reader unavailable")
                    self._json(200, ingest_events.build_monitor_status())
                except Exception:
                    self._json(503, {"error": "Watcher status unavailable"})
            else:
                self._json(200, build_ingest_status())
        elif p == "/ingest-queue":
            self._json(200, build_ingest_status())
        elif p == "/projects":
            try: self._json(200, {"projects": list_projects()})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/project-files":
            proj = qs.get("project","").strip()
            if not proj: self._json(400, {"error": "project required"}); return
            try: self._json(200, {"files": list_project_files(proj)})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/sessions":
            proj = qs.get("project","").strip()
            if not proj: self._json(400, {"error": "project required"}); return
            try: self._json(200, {"sessions": list_sessions(proj)})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p.startswith("/sessions/"):
            sid = p[len("/sessions/"):]; proj = qs.get("project","").strip()
            if not proj: self._json(400, {"error": "project required"}); return
            try: self._json(200, load_session(proj, sid))
            except FileNotFoundError as e: self._json(404, {"error": str(e)})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/library-folders":
            try:
                parent = qs.get("parent", "")
                raw = list_library_folders(parent)
                folders = [str(x) for x in (raw or [])]
                self._json(200, {"parent": parent, "folders": folders})
            except Exception as e:
                self._json(500, {"error": "folder-list: %s: %s" % (type(e).__name__, e)})
        elif self._ptt_get(p):
            return
        elif self._operator_get(p):
            return
        elif p == "/rag/warm":
            # GET so WebUI can warm without CSRF on POST.
            self._json(200, warm_models(ping=True))
        elif p == "/rag/warm-status":
            states = _lms_model_states()
            hermes = HERMES_DEFAULT_MODEL
            self._json(200, {
                "hermes_model": hermes,
                "hermes_loaded": _lms_is_gpu_loaded(hermes, states),
                "embed_loaded": _lms_is_gpu_loaded(EMBED_MODEL, states),
                "loaded": sorted([m for m,s in states.items() if s=="loaded"]),
            })
        elif p.startswith("/doc/"):
            self._serve_doc(urllib.parse.unquote(p[len("/doc/"):]))
        elif p.startswith("/preview/"):
            self._serve_preview(urllib.parse.unquote(p[len("/preview/"):]))
        else: self._json(404, {"error": "not found"})

    def do_POST(self):
        p = self._path(); qs = self._qs()
        n = int(self.headers.get("Content-Length", 0))
        if p == "/rag/retrieve": self._retrieve()
        elif p == "/rag/warm":
            body = self._body()
            models = body.get("models") if isinstance(body, dict) else None
            ping = True if not isinstance(body, dict) else body.get("ping", True)
            self._json(200, warm_models(models=models, ping=bool(ping)))
        elif p.startswith("/tools/"):
            self._proxy_tools(p, method="POST")
        elif p == "/rag": self._rag()
        elif p == "/speak": self._speak()
        elif p == "/speak/stop": self._speak_stop()
        elif p == "/projects":
            try:
                body = self._body(); name = (body.get("name") or "").strip()
                self._json(200, {"project": create_project(name), "status": "created"})
            except Exception as e: self._json(400, {"error": str(e)})
        elif p == "/sessions":
            try:
                body = self._body()
                proj = (body.get("project") or "").strip()
                if not proj: self._json(400, {"error": "project required"}); return
                sid = save_session(proj, (body.get("name") or "").strip(), body.get("messages", []))
                self._json(200, {"session_id": sid, "status": "saved"})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/library-folders":
            try:
                body = self._body(); name = (body.get("name") or "").strip()
                self._json(200, {"folder": create_library_folder(name), "status": "created"})
            except Exception as e: self._json(400, {"error": str(e)})
        elif p == "/upload":
            proj = qs.get("project","").strip()
            if not proj: self._json(400, {"error": "project required"}); return
            try:
                fn, data = parse_multipart(self)
                self._json(200, {"filename": save_upload(proj, fn, data), "status": "uploaded",
                                  "destination": "project reference (not ingested)"})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/ingest-upload":
            folder = qs.get("folder","").strip()
            if not folder: self._json(400, {"error": "folder required"}); return
            try:
                fn, data = parse_multipart(self)
                self._json(200, {"filename": save_ingest_upload(folder, fn, data), "status": "queued",
                                  "destination": "Library/%s (watcher will ingest)" % folder})
            except Exception as e: self._json(500, {"error": str(e)})
        elif p == "/ingest-rescan":
            try:
                body = self._body()
                folder = (body.get("folder") or qs.get("folder") or "").strip()
                if ingest_events is None:
                    self._json(500, {"error": "ingest events unavailable"}); return
                self._json(200, ingest_events.request_rescan(folder))
            except Exception as e: self._json(400, {"error": str(e)})
        elif p == "/ingest-retry":
            try:
                body = self._body()
                path = (body.get("path") or "").strip()
                if ingest_events is None:
                    self._json(500, {"error": "ingest events unavailable"}); return
                self._json(200, ingest_events.retry_quarantine(path))
            except Exception as e: self._json(400, {"error": str(e)})
        elif self._ptt_post(p):
            return
        elif self._operator_post(p):
            return
        else: self._json(404, {"error": "not found"})

    def _retrieve(self):
        """Return library matches without synthesis or corpus mutation."""
        try:
            response = build_retrieve_response(
                self._body(), embed_fn=embed, qd_fn=qd, collection=COLLECTION
            )
            self._json(200, response)
        except RequestValidationError as e:
            self._json(400, {"error": str(e)})
        except Exception as e:
            import traceback; sys.stderr.write(traceback.format_exc())
            self._json(500, {"error": str(e)})

    def _rag(self):
        t0 = time.time()
        gate_acquired = False
        try:
            body = self._body()
            query = (body.get("query") or "").strip()
            if body.get("project") or body.get("source"):
                from api.argus_review_contract import project_answer
                result = project_answer(query, body.get("project"), body.get("source"),
                                        collection=COLLECTION, embed_fn=embed, qd_fn=qd)
                result.update(rag_needed=True, answer_plain=result["answer"],
                              chunks_found=len(result["retrieval"]), collection=COLLECTION)
                self._json(200, result)
                return
            speak = bool(body.get("speak", False))
            if not query: self._json(400, {"error": "query required"}); return
            if not needs_rag(query):
                self._json(200, {"rag_needed": False, "answer": None,
                                  "reason": "Not a corpus query — answer directly from your knowledge."}); return
            if not RAG_QUERY_GATE.acquire(blocking=False):
                self._json(503, {
                    "error": "RAG query already in progress",
                    "retryable": True,
                })
                return
            gate_acquired = True
            clarification = needs_catalog_clarification(query)
            if clarification:
                if speak: speak_async(clean_for_speech(clarification))
                self._json(200, {"rag_needed": True, "answer": clarification, "answer_plain": clarification,
                                  "links": [], "chunks_found": 0, "top_score": 0.0,
                                  "elapsed_seconds": round(time.time() - t0, 1)}); return
            # IFM-to-I/O compatibility is safety-critical catalog data.  Until
            # the pairing table is deterministically extracted, do not let a
            # semantic hit turn a cable number into an IFM part number.  The
            # agreed fallback is the live Wiring Diagram Knowledgebase index.
            if re.search(r"\bifm\b", query, re.I) and re.search(r"\b1756[-\s]?[a-z0-9]+\b", query, re.I):
                index_source = (
                    "Vendor Data/Allen Bradley/"
                    "Wiring Diagram Knowledgebase Technote IDs by Part Number 1-11-2021.xlsx"
                )
                index_hit = {"payload": {"source": index_source}, "score": 1.0}
                answer = (
                    "I cannot verify an exact IFM pairing from a part-validated "
                    "library excerpt, so I will not substitute a cable or a near-family part. "
                    "The Wiring Diagram Knowledgebase index is a lookup reference; the requested pairing is unverified."
                )
                resp = format_response(answer, [index_hit])
                resp["elapsed_seconds"] = round(time.time() - t0, 1)
                resp["query_class"] = "ifm_pairing_index"
                if speak:
                    speak_async(clean_for_speech(resp["answer_plain"]))
                self._json(200, resp); return
            hits, query_class, max_chunk, exact_alias = rag_search(query)
            if not hits:
                if speak: speak_async("No corpus matches found.")
                self._json(200, {"rag_needed": True, "chunks_found": 0, "top_score": 0.0, "links": [],
                                  "answer": "No matches found in corpus for: %s" % query,
                                  "answer_plain": "No corpus matches found."}); return
            if exact_alias is not None:
                # Document-identity request already resolved through the
                # validated publication-alias registry: identity, source, and
                # sidecar locator are grounded by construction. Skip model
                # routing/synthesis entirely so this always completes in a
                # fraction of a second, never the 30-60s+ deep-model path.
                answer = "I do not have sufficient grounded information from the requested source."
                resp = format_response(answer, hits)
                resp["elapsed_seconds"] = round(time.time() - t0, 1)
                resp["query_class"] = query_class
                resp["model_used"] = None
                resp["retrieval"] = "exact_publication_alias"
                resp["document_identity"] = exact_alias.get("document_identity") or exact_alias.get("identity")
                sys.stderr.write("[rag-api] route: exact_publication_alias (%.1fs) for: %s\n" % (
                    resp["elapsed_seconds"], query[:60])); sys.stderr.flush()
                if speak:
                    spoken = clean_for_speech(resp["answer_plain"])
                    if spoken: speak_async(spoken)
                self._json(200, resp); return
            model_used, route_reason = choose_model(hits)
            answer = synthesize(query, hits, max_chunk, model=model_used)
            if not answer.strip():
                # Never hand the operator a blank response after a successful
                # retrieval.  Keep this deliberately factual: the source is
                # available, but no ungrounded content is inferred from it.
                answer = "I do not have sufficient grounded information from the requested source."
            resp = format_response(answer, hits)
            resp["elapsed_seconds"] = round(time.time() - t0, 1)
            resp["query_class"] = query_class
            resp["model_used"]  = model_used
            sys.stderr.write("[rag-api] route: %s (%.1fs) for: %s\n" % (
                route_reason, resp["elapsed_seconds"], query[:60])); sys.stderr.flush()
            if resp["elapsed_seconds"] > 10:
                sys.stderr.write("[rag-api] SLOW %.1fs [%s/%s] for: %s\n" % (
                    resp["elapsed_seconds"], query_class, model_used, query[:80])); sys.stderr.flush()
            if speak:
                spoken = clean_for_speech(resp["answer_plain"])
                if len(spoken) > 800: spoken = spoken[:800].rsplit(" ", 1)[0] + "..."
                if spoken: speak_async(spoken)
            self._json(200, resp)
        except Exception as e:
            import traceback; sys.stderr.write(traceback.format_exc())
            self._json(500, {"error": str(e)})
        finally:
            if gate_acquired:
                RAG_QUERY_GATE.release()

    def _speak(self):
        # Fixed before the body is read: a Stop that lands while this request
        # waits anywhere downstream cancels it.
        admission_generation = current_speak_generation()
        try:
            body = self._body()
            text = (body.get("text") or "").strip()
            if not text: self._json(400, {"error": "text required"}); return
            voice_id = (body.get("voice_id") or "").strip() or None
            identity = str(body.get("assistant_identity") or "").strip().lower()
            require_jarvis = bool(body.get("require_jarvis_voice")) or identity == "jarvis"
            if voice_id and not _VOICE_ID_RE.fullmatch(voice_id):
                self._json(400, {"error": "invalid voice_id"}); return
            speech_ticket = str(body.get("speech_ticket") or "").strip() or None
            if speech_ticket and not _SPEAK_TICKET_RE.fullmatch(speech_ticket):
                self._json(400, {"error": "invalid speech_ticket"}); return
            if require_jarvis:
                jarvis_id = _JARVIS_SPEAK_VOICE_ID
                if not voice_id or voice_id != jarvis_id:
                    try:
                        sys.stderr.write(
                            "[rag-api] /speak fail-closed JARVIS_VOICE_CONFIGURATION_UNAVAILABLE "
                            "assistant_identity=jarvis tts_provider=elevenlabs selected_voice_id=%s "
                            "fallback_used=false terminal_status=JARVIS_VOICE_CONFIGURATION_UNAVAILABLE\n"
                            % (voice_id,)
                        )
                        sys.stderr.flush()
                    except Exception:
                        pass
                    self._json(409, {
                        "error": "JARVIS_VOICE_CONFIGURATION_UNAVAILABLE",
                        "assistant_identity": "jarvis",
                        "tts_provider": "elevenlabs",
                        "selected_voice_id": voice_id,
                        "fallback_used": False,
                        "terminal_status": "JARVIS_VOICE_CONFIGURATION_UNAVAILABLE",
                    })
                    return
            tts_provider = _SPEAK_PROVIDER_ELEVENLABS
            voicestudio_voice = None
            requested_provider = str(body.get("tts_provider") or "").strip().lower()
            if requested_provider not in ("", _SPEAK_PROVIDER_ELEVENLABS):
                if speech_provider is None:
                    self._json(503, {
                        "error": "VOICESTUDIO_HELPER_UNAVAILABLE",
                        "tts_provider": _SPEAK_PROVIDER_VOICESTUDIO,
                        "fallback_used": False,
                    })
                    return
                try:
                    route = speech_provider.resolve_speak_route(
                        body,
                        voice_id=voice_id,
                        identity=identity,
                        require_jarvis=require_jarvis,
                    )
                except speech_provider.SpeechProviderError as exc:
                    self._json(exc.http_status, {"error": exc.code, "fallback_used": False})
                    return
                tts_provider = route.provider
                voicestudio_voice = route.voicestudio_voice
            wait_complete = bool(body.get("wait") or body.get("wait_complete"))
            try:
                sys.stderr.write(
                    "[rag-api] /speak assistant_identity=%s voice_id=%s tts_provider=%s "
                    "fallback_used=false terminal_status=queued wait=%s text_prefix=%r\n"
                    % (
                        identity or ("jarvis" if require_jarvis else "unspecified"),
                        voice_id or "DEFAULT_AUSTIN",
                        tts_provider,
                        wait_complete,
                        text[:80],
                    )
                )
                sys.stderr.flush()
            except Exception:
                pass
            if wait_complete:
                result = speak_and_wait(
                    text,
                    voice_id=voice_id,
                    tts_provider=tts_provider,
                    voicestudio_voice=voicestudio_voice,
                    admission_generation=admission_generation,
                    speech_ticket=speech_ticket,
                )
                payload = result if isinstance(result, dict) else {"status": "completed", "waited": True}
                payload.setdefault("tts_provider", tts_provider)
                self._json(200 if payload.get("status") == "completed" else 503, payload)
            else:
                speak_async(
                    text,
                    voice_id=voice_id,
                    tts_provider=tts_provider,
                    voicestudio_voice=voicestudio_voice,
                    admission_generation=admission_generation,
                    speech_ticket=speech_ticket,
                )
                self._json(200, {"status": "queued", "tts_provider": tts_provider})
        except Exception as e: self._json(500, {"error": str(e)})

    def _speak_stop(self):
        try:
            try:
                tickets = self._body().get("cancel_tickets") or ()
                if not isinstance(tickets, list):
                    tickets = ()
            except Exception:
                tickets = ()
            stop_speak_async(tickets)
            self._json(200, {"status": "stopped"})
        except Exception as e:
            self._json(500, {"error": str(e)})

    def log_message(self, fmt, *args):
        sys.stderr.write("[rag-api] %s\n" % (fmt % args)); sys.stderr.flush()


class ResponsiveThreadingHTTPServer(ThreadingHTTPServer):
    """Serve independent API requests without waiting behind model work."""

    daemon_threads = True
    allow_reuse_address = True

if __name__ == "__main__":
    os.makedirs(PROJECTS_ROOT, exist_ok=True)
    sys.stderr.write("smedley-rag-api v15: port=%d expected_model=%s\n" % (PORT, CHAT_MODEL))
    sys.stderr.write("  projects root: %s\n  library root:  %s\n" % (PROJECTS_ROOT, LIBRARY_ROOT))
    sys.stderr.write("  elec folders:  %s\n" % [f for f, _ in elec_folders()])
    threading.Thread(target=list_library_folders, name="library-folder-warm", daemon=True).start()
    model_used, note = ensure_model_loaded(CHAT_MODEL)
    if note:
        sys.stderr.write("[startup] ensure_model_loaded: %s (using %s)\n" % (note, model_used))
    else:
        sys.stderr.write("[startup] ensure_model_loaded: %s ready\n" % model_used)
    code, h = build_health()
    sys.stderr.write("[startup] health=%d lmstudio=%s chat_model_loaded=%s qdrant=%s vectors=%s\n" % (
        code, h["lmstudio_reachable"], h["chat_model_loaded"], h["qdrant_reachable"], h["vector_count"]))
    if code == 503: sys.stderr.write("[startup] WARNING: %s\n" % h.get("error", "degraded state"))
    sys.stderr.flush()
    try:
        warm_models(models=[HERMES_DEFAULT_MODEL, EMBED_MODEL], ping=True)
        _warm_keepalive_loop()
        print("[rag-api] warm keepalive started", flush=True)
    except Exception as _wk_exc:
        print(f"[rag-api] warm keepalive failed: {_wk_exc}", flush=True)
    ResponsiveThreadingHTTPServer(("0.0.0.0", PORT), RAGHandler).serve_forever()
