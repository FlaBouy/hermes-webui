# Dialog schedule — governed quick ack (2026-10-09)

Qualified task **t_420720ff** (Hermes WebUI). Governed dialog quick-ack lane on `fix/v6-embed-console-cleanup`.

## Deployed scope (2026-10-09)

- Branch `fix/v6-embed-console-cleanup` on private `hermes-webui-smedley`; Root verified private **`f6a8b12b`** exact `HEAD` before this doc follow-up.
- **Root activation (2026-10-09 09:58Z):** scoped WebUI + pedal stack at idle after review.
- **Chief tracker `t_cd5a145c` (completed, Root):** static green **CHIEF** / no tooltip / unwired fleet pill only — separate from PTT repair; **t_420720ff PTT repair remains open** (owner pedal reply pending).

## Root glass verification (2026-10-09, bounded)

**Quick receipt on glass (passed):** After clean HOME reload, typed Send with request `66f9589a-1c99-4881-a7a0-1f9869750362`. Within ~1.5s, native Chrome showed **BIGGY // WORKING** with `Working · 0s` and **On it.** in the live conversation lane (not a final assistant bubble). Full GPT then completed with history acknowledged; ARGUS/Alistar final and Gulf map dialog rendered below the top rail with layers collapsed.

**Prior speech-order evidence (passed, separate request):** Request `c6f6677a-d3d2-43aa-8bc1-0bfb4ab9b9f9` — Austin `/speak` (`wait:true`, HTTP 200) completed before ARGUS Alistar playback in service trace; no stale speech replay on reload; blank HOME confirmed before send.

**Clean HOME + Chief (2026-10-09, actual Chrome):** blank HOME at boot; static green **CHIEF** fleet pill visible (no tooltip), unwired. Screenshot: `outputs/clean-home-chief-20261009.png`.

**ACTUAL typed GUI — final verification (2026-10-09, Root, native Chrome):** natural-language Send; request **`28602a1e-d797-4822-b79c-2ddebfc861e5`** — `completed`, `history_acknowledged`, `handoff_consumed`; ack lane `browser_client`; **`physical_PTT`: false**. On glass: owner prompt, **Biggy “On it.”**, **ARGUS final dialog**, and **Gulf NowCast auto-opened below the rail with layers collapsed**. Proof: orchestrator `work/ptt-release-20261009/final-GUI-request-proof.json` (2026-10-09T10:00:35Z). Screenshots: `outputs/gui-map-quick-receipt-20261009.png`, **`outputs/gui-map-final-20261009.png`**.

**Earlier production pedal evidence (transcript / service trace, not physical PTT):** request `4c533…` path — completed turn + server audio-ownership proof from live pedal functions and traces; **not** physical pedal press or acoustic acceptance.

**Direct NowCast button:** separate physical UI proof available; UI weather data freshness is **not** weather advice.

**Not claimed for this typed-GUI pass:** physical PTT, acoustic hearing, Windows/tablet remote acceptance, complete production/fleet-wide deploy proof, or **t_420720ff** closure — **real owner pedal reply still pending**. Typed GUI success does not substitute for physical pedal acceptance.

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

## PTT physical transport (2026-10-09, Root review)

- **Owner rule:** native GPT interprets the raw prompt; **no** utterance-keyword endpoint or intent shortcuts for Biggy physical PTT.
- **Rejected:** late journal reconcile / unlocked `conversation.json` overwrite; `_is_ask_jarvis_prompt` selecting `/api/chat/start` on the pedal; Biggy keyword RAG-skip / story-stream / local working-filler ack before native accept.
- **Pedal (launchd `com.flabo.smedley.jarvis-pedal`):** `_post_chat` always `POST /api/chat` with `ptt_owned_tts: true` + `voice_transport: jarvis_physical_pedal`; `_biggy_server_owns_final_voice` fail-closed receiver (no Austin on ARGUS/server-owned/speech-failed finals). `ask_webui` emits `processing` heartbeat **after** session validate/rotate/replace (and again after session replacement on 404/500). GUI completion hydration is **`completion_timestamp`-gated** (not `completion_generation`).
- **Quick ACK GUI receipt (pedal/smedley_server):** journal + server Austin queue unchanged; additionally publish `governed_quick_ack` to `biggy_sync_progress` with `client_playback: false` so cockpit can show “On it.” without double-speaking. Bind via `bindPedalProcessingQuickAck` on current processing turn/session only.
- **WebUI sync:** `_physical_biggy_pedal_sync` (transport + Biggy profile) bypasses keyword hard-bind/document shortcuts; Smedley preimage keeps document lane with the same transport flags; `composer_requires_biggy_gpt_gate` forces native GPT for physical pedal on Biggy only; physical Biggy sync uses profile-default voice personality (not prompt-regex); `/api/chat/start` governed returns honor body pedal flags + journal `request_id`.
- **Tracked runtime snapshot (no live git):** `docs/repair/runtime/jarvis-webui-voice-pedal.py` + `jarvis-webui-voice-pedal.manifest.md` (SHA-256, launchd label, restore limits). Live path `/Users/rick/jarvis-pedal/jarvis-webui-voice-pedal.py` unchanged after capture.

## Sync progress lifecycle

- **`api/biggy_sync_progress.py`** — `set_governed_quick_ack` does not re-enter `_LOCK` via `start()`. `finish_governed_browser_ack_progress(sid, request_id)` ends only the matching `queued_browser` ack turn.
- **`api/routes.py`** — `_return_biggy_fast_voice_route` calls finish after persist/map work (all exit paths), so typed `chat/start` does not leave `Working` / `On it.` active after the answer returns.

## Verification (focused)

```bash
./scripts/test.sh \
  tests/test_governed_quick_ack.py \
  tests/test_governed_chat_start_sync_poll.py \
  tests/test_governed_quick_ack_lifecycle.py \
  tests/test_governed_quick_receipt_glass.py \
  tests/test_governed_fast_voice_server_tts.py \
  tests/test_biggy_gpt_thread_lifecycle.py \
  tests/test_governed_chat_handler_entry.py \
  tests/test_ptt_governed_quick_ack.py \
  tests/test_ptt_gui_hydration_semantic.py \
  tests/test_biggy_physical_pedal_transport.py \
  tests/test_ptt_pedal_quick_ack_bind_semantic.py \
  tests/test_argus_world.py::test_ptt_completion_is_retryable_and_rehydrates_dialogs_and_cards
node --check static/biggy-brand.js
```

## Candidate changes (2026-10-09 final binding review)

- **`static/biggy-brand.js`** — `pttProcessingTurnFloor` on processing-phase edge in `bindLiveTurnFromStatus`; `bindPedalProcessingQuickAck` fail-closed unless Biggy `ptt_instance`/`instance`, visible session match, active sync-progress, `started` ≥ floor, queued `smedley_server` ack with `client_playback: false`, and journal disposition allows bind. Server-lane receipt still via `maybePlayGovernedQuickAckFromSync` (no `speakOnSmedley`).
- **`api/biggy_sync_progress.py`** — `snapshot()` exposes `started` for client freshness (existing run field; no new route).
- **Semantic tests** — `tests/fixtures/run_ptt_pedal_quick_ack_bind_vm.mjs` + `tests/test_ptt_pedal_quick_ack_bind_semantic.py` (production bind helpers); `tests/test_ptt_gui_hydration_semantic.py` executes production `ask_webui` with mocks (validate/replace/rotate before heartbeat; 404 retry re-heartbeat). Prior string-order mirror removed.

## Chief fleet visual (glass spec, unwired)

- Static **CHIEF** pill appended on fleet strip (`data-fleet-chief-static="true"`, `data-testid="biggy-fleet-chief"`): always **online** green, **no** dynamic tooltip/title, not driven by fleet status API failures. Decorative only — no launch/handler wiring. Root closed **`t_cd5a145c`** on this feature alone; does not close PTT repair **`t_420720ff`**.

## Validation limits (this pass)

- **87 passed, 3 subtests** on the focused command above (Root-reviewed candidate, 2026-10-09) including pedal-bind VM + AST `ask_webui` heartbeat tests; `node --check` on `static/biggy-brand.js`.
- Tests prefer live pedal path on Rick Mac; CI uses `docs/repair/runtime/jarvis-webui-voice-pedal.py` when live path absent.
- Does **not** claim physical HAL/PTT acceptance, deploy/restart, acoustic proof, or full-repo pytest green. Typed GUI map/dialog for `28602a1e-…` is Root-qualified on glass; **PTT repair not owner-accepted** (pedal reply pending).

## Not claimed

- Acoustic proof of ack or ARGUS final
- Pedal binary changes
- Full-repo pytest green or production deploy without Root allowlist
- Owner physical **pedal** acceptance, fleet-wide deploy, or whole-task closure (**t_420720ff** open)
