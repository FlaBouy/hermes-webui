"""First bounded chunk is synthesized before later chunks (no batch-all-first)."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
API = ROOT / "candidate" / "api"
if str(API) not in sys.path:
    sys.path.insert(0, str(API))

import biggy_smedley_tts_provider as provider


def test_iter_synthesizes_sequentially_not_batch_first():
    calls: list[str] = []

    def fake_synth(text, **kwargs):
        calls.append(text)
        return b"\x00" * 2500

    long_text = ("Alpha sentence. " * 260) + "Omega."
    with patch.object(provider, "synthesize_voicestudio_wav_chunk", side_effect=fake_synth):
        seen = []
        for index, total, wav in provider.iter_voicestudio_synth_play_chunks(
            long_text,
            voice="expr-voice-2-m",
            model="kittentts",
            base_url="http://127.0.0.1:3900",
            should_cancel=lambda: False,
        ):
            seen.append((index, total, len(wav)))
            if index == 0:
                assert len(calls) == 1
            if index == 1:
                assert len(calls) == 2
    assert seen[0][0] == 0
    assert "".join(provider.chunk_text_for_voicestudio(long_text)) == long_text
