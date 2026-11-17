# Cursor evidence v3 — Codex V2 remediation (t_3af99402)

**Classification:** Candidate frozen in `work/voicestudio-selector-t_3af99402/`. **Not published.** Pytest/Node pass is worker evidence only; root independent review + live GUI after placement is required.

## Input

- `CODEX-REVIEW-V2.txt` (eight release blockers)
- v2 frozen copy: `preimage/v2-rejected/` (regression proof)

## Blocker → fix map

| # | Remediation |
|---|-------------|
| 1 | `postSmedleySpeakRequest` uses **`proxyJson`** (not raw `fetch`); `biggy-smedley-tts-client.js` parses HTTP/network failures and reports toasts. Node fixture loads **actual** client module. |
| 2 | `candidate/api/config.py`: `biggy_smedley_tts_provider`, `biggy_voicestudio_voice` in defaults, `_SETTINGS_SPEECH_KEYS`, validation in `save_settings`. |
| 3 | `capture_admission_generation()` at `_speak` entry; `stop_speak_async()` bumps generation; `SpeakLaunchGate` + `run_serialized_speak`; client `smedleySpeechGeneration` tail invalidation. Tests: `test_speak_queue_admission.py`, `test_speak_queue_serial_race.py` (queued+launch race). |
| 4 | `is_elevenlabs_locked_route` (Argus personality, Alistar voice id, jarvis identity). Jarvis bypasses serial lock. `test_regression_v2_argus_route.py` fails on v2 module, passes v3. |
| 5 | `resolve_voicestudio_base_url` only when provider is VoiceStudio; `NoRedirect` opener; loopback-only. `test_voicestudio_redirect_blocked.py`. |
| 6 | `iter_voicestudio_synth_play_chunks` — synth/play per chunk. `test_voicestudio_synth_order.py`. |
| 7 | Tests import **candidate modules** (provider, queue, config, client.mjs); no copied-algorithm stubs (utterance bind moved to `biggy_smedley_speak_queue.py`). |
| 8 | Utterance bind/clear in speak_queue; validation at admission; known preset regex; UUID persist temps in provider. |

## UI (narrow)

- Label **Biggy speech provider**; preset `<select>` for stock voices; default model `kittentts` on speak body when VoiceStudio selected (not `/health` readiness).
- `index.html` loads `biggy-smedley-tts-client.js` before `panels.js`.

## Preimage SHA-256 (production bytes, unchanged)

| File | SHA-256 |
|------|---------|
| `preimage/smedley-rag-api.py` | `8ed7d3412e2672cf07c97e2cc100ca4237abed90f7ae0b6b8de063c407cf1f72` |
| `preimage/speak_on_smedley.py` | `6b54a08bf77271c98407efc4a65e4349739ad80faa4c7e340a8fbfa6afd51cb3` |
| `preimage/biggy-brand.js` | `567dda0df37789a9d50610b820ef4ffda308cfa64c4f15f7e0a70273849a23eb` |
| `preimage/panels.js` | `8c971876dcfa8db484258a08a1e3fb1d31635a70cbb388c11dc6b1af33c95ccf` |
| `preimage/index.html` | `d2c68f7551de86af1b4bae5644447f1a435ec43ce7795e869f335945406b367a` |
| `preimage/config.py` | `daa52f88364b3b72957f39130ff3e63b0c00c9f1343fa52cd266d1fee160319a` |

## Candidate SHA-256 (v3)

See `candidate-sha256-v3.txt` in this tree.

## Tests (2026-10-27)

```bash
./scripts/test.sh work/voicestudio-selector-t_3af99402/tests/ -q   # 28 passed
node work/voicestudio-selector-t_3af99402/tests/test_biggy_smedley_tts_client.mjs
```

## Publication map (owner only — not executed by worker)

| Candidate | Target |
|-----------|--------|
| `candidate/api/biggy_smedley_tts_provider.py` | `/Users/rick/jarvis-pedal/biggy_tts/biggy_smedley_tts_provider.py` |
| `candidate/api/biggy_smedley_speak_queue.py` | `/Users/rick/jarvis-pedal/biggy_tts/biggy_smedley_speak_queue.py` |
| `candidate/bin/smedley-rag-api.py` | `/Users/rick/bin/smedley-rag-api.py` |
| `candidate/bin/speak_on_smedley.py` | `/Users/rick/bin/speak_on_smedley.py` |
| `candidate/api/config.py` | `/Users/rick/hermes-webui/api/config.py` |
| `candidate/static/biggy-smedley-tts-client.js` | `/Users/rick/hermes-webui/static/biggy-smedley-tts-client.js` |
| `candidate/static/biggy-brand.js` | `/Users/rick/hermes-webui/static/biggy-brand.js` |
| `candidate/static/panels.js` | `/Users/rick/hermes-webui/static/panels.js` |
| `candidate/static/index.html` | `/Users/rick/hermes-webui/static/index.html` |

**Env:** `BIGGY_SMEDLEY_TTS_PROVIDER_DIR=/Users/rick/jarvis-pedal/biggy_tts`

## Rollback

Restore files from `preimage/` (and `preimage/config.py`) to the targets above; restart smedley-rag service using the **LaunchAgent label** discovered at publish time (`launchctl list | rg -i smedley` / `ps aux | rg smedley-rag-api`) — do not pin rollback to a observed PID.

## Runtime (read-only observation)

- VoiceStudio `127.0.0.1:3900`, engine **kittentts** per `CURRENT-RUNTIME-FACTS.txt`
- smedley-rag listen `127.0.0.1:5004` — refresh process identity at publish
