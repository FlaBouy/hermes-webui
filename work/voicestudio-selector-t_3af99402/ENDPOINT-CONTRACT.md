# Endpoint contract — VoiceStudio 0.5.7 + Biggy /speak (frozen candidate)

## VoiceStudio local TTS (observed 2026-10-27)

| Item | Value |
|------|--------|
| Base | `http://127.0.0.1:3900` only (loopback enforced in candidate) |
| Models | `GET /v1/models` — use `tts-1` (active-engine alias) or explicit `kittentts` |
| Voices | `GET /v1/audio/voices` — OpenAI aliases + engine presets (`expr-voice-2-m`, etc.) |
| Synthesis | `POST /v1/audio/speech` JSON: `model`, `input` (≤4096), `voice`, `response_format: wav` |
| Response | Full WAV body (buffered, not true streaming) |
| Active runtime | **kittentts** mini 0.8 weights; **VoxCPM2 not installed** |

## Biggy `/speak` additive fields

- `tts_provider`: `elevenlabs` | `voicestudio` (default elevenlabs)
- `voicestudio_voice`: preset id (default `expr-voice-2-m`)
- `voicestudio_model`: `tts-1` | `kittentts` | `tts-1-hd`
- `utterance_id`, `utterance_index`, `utterance_total` — provider ownership across chunks
- `fallback_used`: always false on errors

## Typed errors (no ElevenLabs fallback)

`VOICESTUDIO_UNAVAILABLE`, `VOICESTUDIO_ENDPOINT_REJECTED`, `VOICESTUDIO_CANCELLED`, `VOICESTUDIO_CHUNK_REFUSED`, `VOICESTUDIO_UTTERANCE_PROVIDER_MISMATCH`, etc.
