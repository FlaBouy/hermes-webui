# Dialog schedule — governed quick ack (2026-10-09)

Qualified task **t_420720ff** (Hermes WebUI). Governed dialog quick-ack lane on `fix/v6-embed-console-cleanup`.

## Deployed scope (2026-10-09)

- Branch `fix/v6-embed-console-cleanup` on private `hermes-webui-smedley`; main governed quick-ack source at commit `c0279f99`.
- Client glass follow-up (clean HOME lane reveal) activated on `ai.biggy.webui` at clear-journal gate; scoped to that host only.

## Root glass verification (2026-10-09, bounded)

**Quick receipt on glass (passed):** After clean HOME reload, typed Send with request `66f9589a-1c99-4881-a7a0-1f9869750362`. Within ~1.5s, native Chrome showed **BIGGY // WORKING** with `Working · 0s` and **On it.** in the live conversation lane (not a final assistant bubble). Full GPT then completed with history acknowledged; ARGUS/Alistar final and Gulf map dialog rendered below the top rail with layers collapsed.

**Prior speech-order evidence (passed, separate request):** Request `c6f6677a-d3d2-43aa-8bc1-0bfb4ab9b9f9` — Austin `/speak` (`wait:true`, HTTP 200) completed before ARGUS Alistar playback in service trace; no stale speech replay on reload; blank HOME confirmed before send.

**Not claimed:** physical hearing, Windows/tablet remote audio, fleet-wide acoustic proof, or owner acceptance beyond scoped UI verification.

Workspace Ask Biggy GPT discussion and schedule delivery were verified on earlier Root passes; pre-submit quarantine markers clear only on exact match.

## Intent

After native GPT `turn/start` is **accepted**, emit one Biggy receipt (`"On it."`) per `request_id` before ARGUS final audio. Receipt must not block map/text HTTP responses or replace the final assistant answer.

## Server

- **`api/governed_quick_ack.py`** — Lane selection (`browser_client` vs `smedley_server`), journal row `governed_quick_ack`, lock-free journal read for HTTP/history fields, honest `tts_ack_client_intent` / `tts_ack_played`.
- **`api/biggy_gpt.py`** — Queue ack after accept; `_result()` carries `governed_quick_ack_receipt` + HTTP fields on the GPT primary return.
- **`api/argus_route.py`** — ARGUS final TTS waits on ack playback in the background thread (`wait_ack_correlation_id`); ack `/speak` errors do not mark playback complete.
- **`api/routes.py` / `api/native_gpt_entry.py`** — Merge ack metadata using journal scope, inline receipt, or unlocked read.

## Client

- **`static/messages.js`** — `_armChatStartGovernedSyncPoll` / `_releaseChatStartGovernedSyncPoll` at send scope (poll + binding cleared on success and error).
- **`static/biggy-brand.js`** — Browser ack requires **non-empty** bound `session_id` + `request_id` (exact match); no replay on reload without binding. `sessionStorage` disposition; mute at dispatch. Pedal/server sync-progress presentation unchanged when binding does not match.
- **Clean HOME glass** — `revealConversationLaneForOutgoingTurn` / `clearHomeDismissForOutgoingTurn` clear `homeHidden` and home-dismiss baseline for the current send; `isHomeDismissedTurn` honors `_ts` / `_pending` owner rows and `governedOutgoingQuickReceiptActive` so sync-progress `"On it."` renders in the live lane while GPT runs (not a fake final assistant turn).

## Sync progress lifecycle

- **`api/biggy_sync_progress.py`** — `set_governed_quick_ack` does not re-enter `_LOCK` via `start()`. `finish_governed_browser_ack_progress(sid, request_id)` ends only the matching `queued_browser` ack turn.
- **`api/routes.py`** — `_return_biggy_fast_voice_route` calls finish after persist/map work (all exit paths), so typed `chat/start` does not leave `Working` / `On it.` active after the answer returns.

## Verification (focused)

```bash
./scripts/test.sh tests/test_governed_quick_ack.py tests/test_governed_chat_start_sync_poll.py tests/test_governed_quick_ack_lifecycle.py tests/test_governed_quick_receipt_glass.py tests/test_governed_fast_voice_server_tts.py tests/test_biggy_gpt_thread_lifecycle.py tests/test_governed_chat_handler_entry.py
```

## Not claimed

- Acoustic proof of ack or ARGUS final
- Pedal binary changes
- Full-repo pytest green or production deploy without Root allowlist

Focused batch (2026-10-09, incl. glass receipt): **53 passed** via the command above. Not a full-suite green claim.
