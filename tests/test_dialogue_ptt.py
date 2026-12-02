"""On-screen dialogue PTT: speech -> draft text only, independent of VoiceModule's client."""
import io
import pathlib
import wave

import pytest

from api import dialogue_ptt

ROOT = pathlib.Path(__file__).resolve().parents[1]


def wav(seconds, rate=16000, channels=1):
    buf = io.BytesIO()
    with wave.open(buf, 'wb') as w:
        w.setnchannels(channels); w.setsampwidth(2); w.setframerate(rate)
        w.writeframes(b'\x00\x00' * int(seconds * rate) * channels)
    return buf.getvalue()


class FakeRecognizer:
    def __init__(self, text): self.text, self.calls = text, 0
    def transcribe(self, raw): self.calls += 1; return self.text


def test_transcript_returned_and_never_sent():
    r = dialogue_ptt.transcribe(wav(1.0), FakeRecognizer('  open the c-more screen  '))
    assert r == {'ok': True, 'text': 'open the c-more screen', 'seconds': 1.0, 'sent': False}


def test_silence_is_reported_not_sent():
    assert dialogue_ptt.transcribe(wav(1.0), FakeRecognizer(''))['ok'] is False


@pytest.mark.parametrize('raw,reason', [(wav(0.1), 'too short'), (wav(1, rate=44100), '16 kHz'),
                                        (wav(1, channels=2), '16 kHz'), (b'not audio', 'not a WAV')])
def test_bad_audio_rejected_before_recognizer(raw, reason):
    fake = FakeRecognizer('x')
    with pytest.raises(ValueError, match=reason):
        dialogue_ptt.transcribe(raw, fake)
    assert fake.calls == 0


def test_voicemodule_client_and_glue_not_coupled_to_dialogue():
    client = (ROOT / 'static/voicemodule-client.js').read_text()
    glue = (ROOT / 'static/voicemodule-glue.js').read_text()
    for name in ('attendedDraft', 'draftBegin', 'draftAudio', 'BiggyDialogue', 'cancelDraftCapture'):
        assert name not in client and name not in glue


def test_dialogue_pane_has_own_ptt_and_no_pedal_or_voicemodule_hooks():
    pane = (ROOT / 'static/biggy-dialogue-pane.js').read_text()
    assert '/api/biggy/dialogue-ptt/transcribe' in pane and 'getUserMedia' in pane
    # Send to Biggy is a VoiceModule Core turn (one Biggy, Rick 2026-12-01) through its public sendText only;
    # the pane's PTT never touches VoiceModule's microphone path.
    assert 'vm.sendText(text)' in pane and pane.count('__voicemodule') == 1
    for hook in ('pttDown', 'pttUp', 'startVoice', 'attendedDraft'):
        assert hook not in pane
    assert 'attended-voice' not in pane and 'pedal' not in pane.lower()
    assert 'nativeSend' not in pane and "root.send(" not in pane
    routes = (ROOT / 'api/routes.py').read_text()
    assert '/pedal/' not in routes.split('dialogue-ptt')[0][-4000:]
    assert 'attended_voice' not in routes
