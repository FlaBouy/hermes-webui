# Cursor evidence — frozen candidate v2 (t_3af99402)

**Status:** Root review fixes applied; publication **not** executed.  
**Runtime facts:** `CURRENT-RUNTIME-FACTS.txt` — VoiceStudio 0.5.7 on `127.0.0.1:3900`, active engine **kittentts**, default preset **expr-voice-2-m**, model alias **tts-1**.

## Tests

```bash
./scripts/test.sh work/voicestudio-selector-t_3af99402/tests/ -q
# 14 passed
```

## Production preimage SHA-256

| File | SHA-256 |
|------|---------|
| `smedley-rag-api.py` | `8ed7d3412e2672cf07c97e2cc100ca4237abed90f7ae0b6b8de063c407cf1f72` |
| `speak_on_smedley.py` | `6b54a08bf77271c98407efc4a65e4349739ad80faa4c7e340a8fbfa6afd51cb3` |
| `biggy-brand.js` | `567dda0df37789a9d50610b820ef4ffda308cfa64c4f15f7e0a70273849a23eb` |
| `panels.js` | `8c971876dcfa8db484258a08a1e3fb1d31635a70cbb388c11dc6b1af33c95ccf` |
| `index.html` | see `MANIFEST.json` (preimage captured 2026-10-27) |

## Fix summary (v2)

1. **Engine/model:** `tts-1` default alias + optional `kittentts`; preset voices `expr-voice-*`; no voxcpm2/profile-only gate.
2. **Chunking:** `chunk_text_for_voicestudio` reconstructs full text ≤4080 per request; server sequences WAV chunks; no silent `[:4000]` slice.
3. **Utterance ownership:** Client snapshots provider once per answer (`snap` + `utterance_id`); server binds provider per utterance; provider switch applies on **next** utterance.
4. **GUI errors:** `reportSmedleyRoomTtsFailure` + `postSmedleySpeakRequest` always surface `showToast` (or console error).
5. **Loopback only:** `resolve_voicestudio_base_url` rejects non-loopback hosts; HTTP via `ProxyHandler({})`.
6. **Cancel:** `bump_cancel_generation` + `stop_speak_async(preserve_utterances=…)`; stale generation returns `VOICESTUDIO_CANCELLED`.
7. **Loader path:** default `/Users/rick/jarvis-pedal/biggy_tts` (not candidate tree).

## Live service observation (read-only)

- `smedley-rag-api.py` PID **37913** (python from docling-venv), listening path `/speak` on **5004** per existing contract.
- **No restart** performed in this task.

## Artifacts

- `MANIFEST.json` — publication map + env
- `diff-*.patch` — unified diffs vs preimage
- `ENDPOINT-CONTRACT.md`

## Rollback

Restore `preimage/*` to publication targets listed in `MANIFEST.json`.
