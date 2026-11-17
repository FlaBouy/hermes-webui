#!/usr/bin/env python3
"""
speak_on_smedley.py — Hermes TTS command provider.
Reads text from a file path (Hermes command provider contract) or argv.
Calls ElevenLabs Austin and plays through the selected Smedley PTT output.

Volume config: ~/.jarvis_speak_volume (single float 0.0-1.0, default 0.42)
To change volume: echo "0.6" > ~/.jarvis_speak_volume
"""
import sys
import os
import re
import tempfile
import json
import math
import time
from array import array
import subprocess
import urllib.request

VOICE_RUNTIME_DIR = os.environ.get("JARVIS_VOICE_RUNTIME_DIR", "/Users/rick/jarvis-pedal")
if VOICE_RUNTIME_DIR not in sys.path:
    sys.path.insert(0, VOICE_RUNTIME_DIR)

from audio_playback import (
    decode_audio_file,
    play_file_to_verified_system_output,
    play_pcm_to_device,
)
from ptt_audio_route import PTT_AUDIO_ROUTE_URL, VALID_ROUTES, resolve_route

ELEVENLABS_KEY_FILE = os.path.expanduser("~/.jarvis-ptt/elevenlabs.key")
DEFAULT_VOICE_ID = "Bj9UqZbhQsanLzgalpEG"   # Austin — Biggy PTT default
JARVIS_VOICE_ID = "rvugSNzdY0NcpG2PKe4B"    # Alistar — ARGUS final only
ARGUS_VOLUME = 0.45                       # Argus final gain: another 20% below 0.5625
# Modest low-mid body lift for the ARGUS final voice: +3 dB peak ~180 Hz (140–220 band),
# alimiter prevents clip. ARGUS-only — never applied to Biggy/Austin.
FFMPEG_BIN = os.environ.get("SMEDLEY_FFMPEG", "/opt/homebrew/bin/ffmpeg")
JARVIS_BODY_EQ_AF = "equalizer=f=180:width_type=h:width=80:g=3,alimiter=limit=0.95"
_VOICE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
MODEL_ID = "eleven_turbo_v2_5"
MAX_CHARS = 800
VOLUME_FILE = os.path.expanduser("~/.jarvis_speak_volume")
DEFAULT_VOLUME = 0.42
ARGUS_SPEECH_TELEMETRY_FILE = os.path.expanduser(
    os.environ.get(
        "ARGUS_SPEECH_TELEMETRY_FILE",
        "~/.jarvis-ptt/argus-speech-envelope.json",
    )
)
ARGUS_ENVELOPE_SAMPLE_MS = 40


def _write_argus_speech_telemetry(payload):
    os.makedirs(os.path.dirname(ARGUS_SPEECH_TELEMETRY_FILE), exist_ok=True)
    temp_path = "%s.%s.tmp" % (ARGUS_SPEECH_TELEMETRY_FILE, os.getpid())
    with open(temp_path, "w", encoding="utf-8") as stream:
        json.dump(payload, stream, separators=(",", ":"))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temp_path, ARGUS_SPEECH_TELEMETRY_FILE)


def clear_argus_speech_telemetry(generation=None):
    """Clear only this playback generation so an older cleanup cannot win a race."""
    try:
        if generation:
            with open(ARGUS_SPEECH_TELEMETRY_FILE, encoding="utf-8") as stream:
                current = json.load(stream)
            if str(current.get("generation") or "") != str(generation):
                return
        os.unlink(ARGUS_SPEECH_TELEMETRY_FILE)
    except FileNotFoundError:
        pass
    except Exception as exc:
        sys.stderr.write("speak_on_smedley telemetry cleanup warning: %s\n" % exc)


def build_argus_audio_envelope(path, *, sample_ms=ARGUS_ENVELOPE_SAMPLE_MS):
    """Return a compact, normalized RMS envelope from the exact rendered audio."""
    sample_rate = 16000
    command = [
        FFMPEG_BIN,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        path,
        "-f",
        "s16le",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        "pipe:1",
    ]
    completed = subprocess.run(command, capture_output=True, check=True, timeout=45)
    samples = array("h")
    samples.frombytes(completed.stdout or b"")
    if sys.byteorder != "little":
        samples.byteswap()
    if not samples:
        raise RuntimeError("rendered Alistar audio contained no PCM samples")

    frames_per_window = max(1, int(sample_rate * (float(sample_ms) / 1000.0)))
    rms_values = []
    for start in range(0, len(samples), frames_per_window):
        window = samples[start:start + frames_per_window]
        if not window:
            continue
        mean_square = sum(float(value) * float(value) for value in window) / len(window)
        rms_values.append(math.sqrt(mean_square))
    ordered = sorted(rms_values)
    floor = ordered[min(len(ordered) - 1, int(len(ordered) * 0.12))]
    ceiling = ordered[min(len(ordered) - 1, int(len(ordered) * 0.96))]
    span = max(1.0, ceiling - floor)
    envelope = []
    smoothed = 0.0
    for rms in rms_values:
        level = max(0.0, min(1.0, (rms - floor) / span))
        level = math.pow(level, 0.72) if level > 0.025 else 0.0
        coefficient = 0.78 if level >= smoothed else 0.34
        smoothed = (coefficient * level) + ((1.0 - coefficient) * smoothed)
        envelope.append(round(smoothed, 3))
    return {
        "sample_ms": int(sample_ms),
        "duration_ms": int(round((len(samples) / float(sample_rate)) * 1000.0)),
        "envelope": envelope,
    }


def resolve_voice_id(override=None):
    """Austin by default; optional per-call override (e.g. Ask Jarvis)."""
    for candidate in (override, os.environ.get("SPEAK_VOICE_ID", "")):
        value = (candidate or "").strip()
        if value and _VOICE_ID_RE.fullmatch(value):
            return value
    return DEFAULT_VOICE_ID

def get_volume():
    try:
        v = float(open(VOLUME_FILE).read().strip())
        return max(0.0, min(1.0, v))
    except Exception:
        return DEFAULT_VOLUME

def get_elevenlabs_api_key():
    key = os.environ.get("ELEVENLABS_API_KEY", "").strip()
    if key:
        return key
    try:
        return open(ELEVENLABS_KEY_FILE).read().strip()
    except Exception:
        return ""

def selected_audio_route(sd_module, opener=urllib.request.urlopen):
    with opener(PTT_AUDIO_ROUTE_URL, timeout=3) as response:
        status = json.loads(response.read())
    # Prefer desired_route so a just-clicked HEADSET/ROOM toggle wins even
    # before the pedal finishes applying active_route.
    route_name = str(
        status.get("desired_route") or status.get("active_route") or ""
    ).strip().lower()
    if route_name not in VALID_ROUTES:
        raise RuntimeError("selected Smedley audio route is unavailable")
    route = resolve_route(route_name, list(sd_module.query_devices()))
    if route is None:
        raise RuntimeError(f"selected Smedley {route_name} output is unavailable")
    return route


def selected_output_device(sd_module, opener=urllib.request.urlopen):
    """Compatibility helper retained for focused route-resolution tests."""
    return selected_audio_route(sd_module, opener=opener).output_index

def play_routed(
    path,
    volume,
    *,
    sd_module=None,
    on_playback_started=None,
    on_playback_finished=None,
):
    if sd_module is None:
        import sounddevice as sd_module
    route = selected_audio_route(sd_module)
    output_index = route.output_index
    # Reconcile the real macOS mixer with the PTT route contract.  The RAG API
    # has already rejected playback when the operator's persisted speech mute
    # is enabled; reaching this sink therefore means audible output is wanted.
    # A stale macOS mute must not turn a successful /speak response into silence.
    unmute = subprocess.run(
        [
            "/usr/bin/osascript",
            "-e",
            "set s to get volume settings",
            "-e",
            "if (output volume of s) is 0 then",
            "-e",
            "set volume output volume 35 without output muted",
            "-e",
            "else",
            "-e",
            "set volume without output muted",
            "-e",
            "end if",
        ],
        capture_output=True,
        text=True,
        timeout=4,
    )
    if unmute.returncode != 0:
        detail = (unmute.stderr or unmute.stdout or "").strip()
        raise RuntimeError(f"could not reconcile macOS output mute: {detail or unmute.returncode}")
    # Room and headset both play through afplay on the macOS default device.
    # Route selection is enforced by SwitchAudioSource inside
    # play_file_to_verified_system_output / ensure_macos_default_device.
    lease = None
    try:
        if getattr(route, 'name', '') == 'room':
            try:
                from media_speech_lease import SpeechLease
                lease = SpeechLease()
            except Exception:
                pass  # Optional media service cannot prevent speech.
        play_file_to_verified_system_output(
            path,
            output_index,
            sd_module=sd_module,
            volume=volume,
            on_playback_started=on_playback_started,
            on_playback_finished=on_playback_finished,
        )
    finally:
        if lease:
            lease.close()


def apply_jarvis_body_lift(src_path: str) -> str:
    """Jarvis-only ffmpeg peaking EQ before afplay. Returns processed temp path."""
    out = tempfile.NamedTemporaryFile(suffix=".mp3", delete=False)
    out_path = out.name
    out.close()
    cmd = [
        FFMPEG_BIN,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-i",
        src_path,
        "-af",
        JARVIS_BODY_EQ_AF,
        "-codec:a",
        "libmp3lame",
        "-q:a",
        "2",
        out_path,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
    if proc.returncode != 0:
        try:
            os.unlink(out_path)
        except OSError:
            pass
        detail = (proc.stderr or proc.stdout or "").strip()[:300]
        raise RuntimeError(f"jarvis body EQ ffmpeg failed: {detail or proc.returncode}")
    sys.stderr.write(
        f"speak_on_smedley: Jarvis body EQ applied af={JARVIS_BODY_EQ_AF!r} path={out_path}\n"
    )
    return out_path


def play_routed_maybe_jarvis(path, volume, *, jarvis: bool, sd_module=None):
    """Final playback sink. Jarvis gets body-lift EQ; Biggy/Austin play source as-is."""
    eq_path = None
    play_path = path
    telemetry_generation = None
    try:
        if jarvis:
            eq_path = apply_jarvis_body_lift(path)
            play_path = eq_path
        try:
            envelope = build_argus_audio_envelope(play_path)
        except Exception as exc:
            # The orb pulse is cosmetic; it must never cost the spoken reply.
            sys.stderr.write(f"speak_on_smedley: speech envelope skipped: {exc}\n")
            envelope = None
        if envelope:
            # The cockpit names the speaker on the orb from this prefix.
            speaker = "argus" if jarvis else "biggy"
            telemetry_generation = "%s-%s-%s" % (speaker, os.getpid(), time.time_ns())

        def playback_started(started_at):
            # Per-process response evidence; never include spoken text or owner data.
            # This is the playback sink's callback, not proof of physical audibility.
            try:
                print("ARGUS_PLAYBACK_STARTED " + json.dumps({"at": float(started_at)}), flush=True)
            except (OSError, ValueError, TypeError):
                pass
            if not envelope or not telemetry_generation:
                return
            _write_argus_speech_telemetry({
                "active": True,
                "generation": telemetry_generation,
                "started_at": float(started_at),
                "updated_at": time.time(),
                **envelope,
            })

        def playback_finished():
            if telemetry_generation:
                clear_argus_speech_telemetry(telemetry_generation)

        play_routed(
            play_path,
            volume,
            sd_module=sd_module,
            on_playback_started=playback_started,
            on_playback_finished=playback_finished,
        )
    finally:
        if telemetry_generation:
            clear_argus_speech_telemetry(telemetry_generation)
        if eq_path:
            try:
                os.unlink(eq_path)
            except OSError:
                pass


def strip_markdown(text):
    text = re.sub(r'```[\s\S]*?```', '', text)
    text = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', text)
    text = re.sub(r'https?://\S+', '', text)
    text = re.sub(r'\*\*(.+?)\*\*', r'\1', text)
    text = re.sub(r'\*(.+?)\*', r'\1', text)
    text = re.sub(r'`(.+?)`', r'\1', text)
    text = re.sub(r'^#+\s*', '', text, flags=re.MULTILINE)
    text = re.sub(r'^\s*[-*]\s+', '', text, flags=re.MULTILINE)
    text = re.sub(r'📄.*?\n', '', text)
    text = re.sub(r'\n{2,}', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    return text.strip()

def _load_ack_cache_module():
    """Return the ack-cache module, or None so the caller uses one normal synthesis."""
    import importlib.util

    module_path = os.environ.get(
        "AUSTIN_ACK_CACHE_PY",
        "/Users/rick/Projects/argus-gui/api/austin_ack_cache.py",
    )
    try:
        spec = importlib.util.spec_from_file_location("austin_ack_cache", module_path)
        if spec is None or spec.loader is None:
            return None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    except Exception as exc:
        sys.stderr.write(
            "speak_on_smedley ack cache unavailable: %s\n" % type(exc).__name__
        )
        return None


def _play_cached_fixed_ack(text, voice_id, volume, output_path=None):
    """Play the fixed Austin ack from cache. Other speech returns False and is unchanged."""
    if output_path:
        return False
    module = _load_ack_cache_module()
    if module is None or not module.is_fixed_ack(text, voice_id):
        return False
    cache = module.AckAudioCache(os.environ.get(
        "AUSTIN_ACK_CACHE_DIR",
        os.path.expanduser("~/.jarvis-ptt/austin-ack-cache"),
    ))

    def synthesize():
        api_key = get_elevenlabs_api_key()
        if not api_key:
            raise RuntimeError("ElevenLabs key unavailable; refusing unknown-route fallback")
        url = "https://api.elevenlabs.io/v1/text-to-speech/%s" % voice_id
        payload = json.dumps({
            "text": text,
            "model_id": MODEL_ID,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75},
        }).encode()
        req = urllib.request.Request(url, data=payload, headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg",
        })
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.read()

    def play(audio):
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as handle:
            handle.write(audio)
            tmp = handle.name
        try:
            play_routed_maybe_jarvis(tmp, volume, jarvis=False)
        finally:
            os.unlink(tmp)

    result = module.deliver_fixed_ack(
        text=text,
        voice_id=voice_id,
        synthesize=synthesize,
        play=play,
        cache=cache,
        model_id=MODEL_ID,
    )
    if result.get("reason") == "cache_unavailable" and not result.get("synthesized"):
        sys.stderr.write("speak_on_smedley ack cache unavailable: OSError\n")
        return False
    return True


def _load_tts_provider_module():
    provider_dir = os.environ.get(
        "BIGGY_SMEDLEY_TTS_PROVIDER_DIR",
        os.path.join(
            os.environ.get("JARVIS_VOICE_RUNTIME_DIR", "/Users/rick/jarvis-pedal"),
            "biggy_tts",
        ),
    )
    if provider_dir not in sys.path:
        sys.path.insert(0, provider_dir)
    import biggy_smedley_tts_provider as mod

    return mod


def _admission_cancelled():
    mod = _load_tts_provider_module()
    from biggy_smedley_speak_queue import cancel_generation

    expected = os.environ.get("SPEAK_ADMISSION_GENERATION")
    if expected is None:
        return False
    try:
        return int(expected) != int(cancel_generation())
    except ValueError:
        return False


def speak_voicestudio(text, output_path=None, profile_id=None):
    mod = _load_tts_provider_module()
    voice = mod.validate_voicestudio_voice(
        profile_id or os.environ.get("VOICESTUDIO_VOICE") or mod.DEFAULT_VOICESTUDIO_VOICE
    )
    model = mod.normalize_voicestudio_model(os.environ.get("VOICESTUDIO_TTS_MODEL"))
    base_url = mod.resolve_voicestudio_base_url(os.environ.get("VOICESTUDIO_BASE_URL"))
    volume = get_volume()
    jarvis = False
    played = 0
    try:
        for _index, _total, audio in mod.iter_voicestudio_synth_play_chunks(
            text,
            voice=voice,
            model=model,
            base_url=base_url,
            should_cancel=_admission_cancelled,
        ):
            played += 1
            if output_path and played == 1 and _index == 0 and _total == 1:
                with open(output_path, "wb") as handle:
                    handle.write(audio)
                play_routed_maybe_jarvis(output_path, volume, jarvis=jarvis)
                return
            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as handle:
                handle.write(audio)
                tmp = handle.name
            try:
                play_routed_maybe_jarvis(tmp, volume, jarvis=jarvis)
            finally:
                os.unlink(tmp)
    except mod.VoiceStudioError as exc:
        sys.stderr.write("speak_on_smedley error: %s\n" % exc.code)
        raise RuntimeError(exc.code) from exc


def speak(text, output_path=None, voice_id=None):
    text = strip_markdown(text)
    if not text:
        return

    provider = str(os.environ.get("SPEAK_TTS_PROVIDER") or "elevenlabs").strip().lower()
    if provider == "voicestudio":
        speak_voicestudio(text, output_path=output_path, profile_id=voice_id)
        return

    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS].rsplit(' ', 1)[0] + '...'

    voice_id = resolve_voice_id(voice_id)
    volume = get_volume()
    # ARGUS (Alistar) only — absolute final afplay gain; Biggy/Austin unchanged.
    if voice_id == JARVIS_VOICE_ID:
        volume = min(1.0, max(0.0, float(ARGUS_VOLUME)))

    if _play_cached_fixed_ack(text, voice_id, volume, output_path):
        return

    api_key = get_elevenlabs_api_key()
    if not api_key:
        raise RuntimeError("ElevenLabs key unavailable; refusing unknown-route fallback")

    try:
        url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
        payload = json.dumps({
            "text": text,
            "model_id": MODEL_ID,
            "voice_settings": {"stability": 0.5, "similarity_boost": 0.75}
        }).encode()

        req = urllib.request.Request(url, data=payload, headers={
            "xi-api-key": api_key,
            "Content-Type": "application/json",
            "Accept": "audio/mpeg"
        })

        with urllib.request.urlopen(req, timeout=15) as resp:
            audio = resp.read()

        jarvis = voice_id == JARVIS_VOICE_ID
        if output_path:
            with open(output_path, 'wb') as f:
                f.write(audio)
            play_routed_maybe_jarvis(output_path, volume, jarvis=jarvis)
        else:
            with tempfile.NamedTemporaryFile(suffix='.mp3', delete=False) as f:
                f.write(audio)
                tmp = f.name
            try:
                play_routed_maybe_jarvis(tmp, volume, jarvis=jarvis)
            finally:
                os.unlink(tmp)

    except Exception as e:
        sys.stderr.write(f"speak_on_smedley error: {e}\n")
        raise

if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit(0)

    arg = sys.argv[1]
    output_path = sys.argv[2] if len(sys.argv) > 2 else None

    # Check if arg is a file path (command provider passes input_path)
    if os.path.isfile(arg):
        text = open(arg).read().strip()
    else:
        text = arg

    speak(text, output_path)
