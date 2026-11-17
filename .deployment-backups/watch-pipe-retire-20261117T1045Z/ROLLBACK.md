# Old watch pipeline retired from the WebUI — record and rollback

Installed 2026-11-17 04:53 CST by Claude on Rick's direction ("Let's get the repairs in place and get rid of the old pipeline").
Repo `/Users/rick/hermes-webui`, branch `fix/v6-embed-console-cleanup`, HEAD `4a35aa565`. **Uncommitted.**

## What changed
- `api/retired_watch_pipe.py` (new): answers the two old route families.
  - `GET /api/phone-watch/ptt/presentation` -> 200 `{"turn": null, "retired": true}` (keeps already-loaded pages quiet; the old watch panel never opens).
  - everything else under `/api/phone-watch/ptt/` and `/api/biggy/voicegate/` -> 410 Gone.
- `api/routes.py`: the GET and POST dispatch for both prefixes now goes to the retired handler; the separate voicegate POST block is removed. 25 lines differ from the backup.
- `static/index.html`: the `biggy-voicegate.js` script tag is removed (stops the feed poll that was returning 502).
- `tests/test_retired_watch_pipe.py` (new): 2 tests, pass via `./scripts/test.sh`.

## Verified (server side only)
Restarted `ai.biggy.webui` 04:53 CST, health 200 after 3 s. Retired routes answer as above; `/api/crons`, `/api/voicemodule/v1/status`, `/api/profiles` 200; served page carries no voicegate tag; voice service up. No tracebacks after restart.
**Not owner-verified** at time of writing: Rick's reload + Watch > Troubleshoot check.

## Not done (follow-up)
- `static/biggy-live-dialog.js` still contains the old watch view code and still polls `presentation` every 2 s (it now gets "no turn"). Removing it means changing the `?v=` string held in `static/biggy-brand.js`, because `?v=` URLs are cached for a year. Not touched without Rick's word.
- Old files remain on disk and are still imported by other modules for other purposes: `api/phone_watch_ptt/` (used by `api/biggy_realtime.py`, `api/opencode_runtime.py`, `api/local_voice_route.py`, `integrations/watch-comms/tests`), `api/biggy_voicegate_view.py`, `static/biggy-watch-output.js`, `static/biggy-voicegate.js`.
- `static/voicemodule-glue.js` Troubleshoot fallback unchanged.

## Rollback
Copies of the pre-change files are in this folder (`api/routes.py`, `static/index.html`; `static/voicemodule-glue.js` and `static/biggy-live-dialog.js` were backed up but not changed).
1. `cp -p <this folder>/api/routes.py /Users/rick/hermes-webui/api/routes.py`
2. `cp -p <this folder>/static/index.html /Users/rick/hermes-webui/static/index.html`
3. Restart `ai.biggy.webui` (tell Rick first). `api/retired_watch_pipe.py` and the test can stay or be removed.
Note: the old voice gate service (`ai.biggy.voicegate`) is itself retired, so a rollback brings the 502 feed errors back.

---
## Second pass, 2026-11-17 ~05:00 CST (Rick: "Yes clear two items left undone on watch work"; he confirmed the Watch menu works)

### Changed
- `static/biggy-live-dialog.js`: the old watch view is removed (helper functions, watch state, output-control mount, render branch, owner-open policy, `showWatchConversation`, `queueWatchTurn`, `clearWatchPresentation`, the 2 s `presentation` poll and its timers). `activeWatchProfile` renamed `activeDialogProfile`. 39,062 -> 29,980 bytes. `module.exports` is now `{transcript, createContractorStore}`. `sessions.js` and `panels.js` call `clearWatchPresentation?.()` with optional chaining, so they are unaffected.
- `static/biggy-brand.js`: ONE line, the dialogue script version `?v=38dc3ad047710b29` -> `?v=d222df74298a70f5` (line 13670). File hash 4bba899e03b4f9cf -> 194f7c1a68100dbb. The page computes brand.js's own `?v=` from its content, so browsers pick it up on reload.
- Moved to `retired/` in this folder (nothing references them any more): `static/biggy-watch-output.js`, `static/biggy-voicegate.js`, `api/biggy_voicegate_view.py`, `integrations/watch-comms/tests/test-home.js` (it tested the removed dialogue helpers; this one was git-tracked).

### Verified (server side)
No restart needed (static files only). Served page loads brand.js `?v=194f7c1a68100dbb`; served brand.js names dialogue `?v=d222df74298a70f5`; served dialogue file has no `pollWatchTurn`/`phone-watch`; `/static/biggy-watch-output.js` -> 404; node syntax OK on both JS files; `tests/test_retired_watch_pipe.py` 2 pass.
`tests/test_biggy_cockpit_layout.py` + `tests/test_storm_glass_routing.py`: 57 pass, 13 fail. The 13 assert CSS strings, brand.js code strings, a `messages.js` version string and storm routing; none reads the dialogue file or anything changed here. Not re-run against the pre-change files, so "pre-existing" is by inspection.
**Not owner-verified** at time of writing.

### Still NOT removed: `api/phone_watch_ptt/` (684K) and the rest of `integrations/watch-comms/`
The package is still imported by live code for the OLD voice stack:
- `api/biggy_realtime.py` builds `DeviceOutput` in its constructor (the shared voice lease).
- `api/opencode_runtime.py` adds `watch_turn_context` to Biggy's prompt.
- `api/local_voice_route.py` reads `ExistingReceiptSources` for local Voice status.
Deleting it now would break those at start-up. It goes when the old voice stack itself is retired; that is a separate, tested job.

### Rollback of this pass
Copy back `static/biggy-live-dialog.js` and `static/biggy-brand.js` from this folder, and move the four files in `retired/` back to their paths. No restart needed.
