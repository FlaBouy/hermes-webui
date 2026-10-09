# t_420720ff — Gulf tracking map delivery (status)

**Branch:** `fix/v6-embed-console-cleanup` → `private` (`FlaBouy/hermes-webui-smedley`)  
**Repair commits:** `450d4139` (handoff baseline), `6894afb1` (handoff rule string + this doc).  
**Root activation (reviewed):** `450d4139` — API responding; idle / active0 / unacked0.

## Owner acceptance (actual PTT — satisfied)

Rick reported **“Good pass.”** after a real physical pedal turn. **Trusted owner acceptance** — no repeat required.

| Field | Value |
|--------|--------|
| Pedal request | `10999e99-e802-4f26-b132-3bc75fa1a4ff` |
| Transcript | “Hey Biggy, ask Argus to get me a tracking map for the storm and gulf.” |
| Session | `ca595fa093e1` |
| Plan | Native GPT — maps; **ARGUS** final actor |
| Correlation | `biggy-ask-jarvis-20261009T054037Z-e667db02` |

**Root-observed GUI proof (same correlation):**

- Live Biggy **“On it”** receipt on actual GUI.
- Matching `client_render_ack` at **2026-10-09T10:40:41Z**: `positive=true`, `map_rendered=true`, `dialog_visible=true`, `layout_slot=noaa_nowcoast_dialog`.

**After pass:** subsequent actual GUI **Home** → new session `d78708d27342` (no Root Home click). **Tablet / Windows not separately retested** — qualification limited to this Smedley live GUI pedal pass.

## Completion-receipt audit limitation (same correlation)

Timing for final Argus TTS on this correlation shows **HTTP 503** and **no `playback_started`**. Sidecar logs: active Argus meter generation `argus-78399-1791542441748324000`, then **speak 503**, then speak/stop.

- **Backend full clip completion is NOT proven** (possible cancellation; not conclusively diagnosed).
- Do **not** assert a silent voice failure against Rick’s confirmation, or assert clean backend full playback.
- Owner **Good pass** + subsequent Home are accepted; this doc retains the TTS audit gap only for engineering honesty.

## Prior symptoms (pre-`450d4139` / failed df2-class turns)

- NOAA nowCOAST dialog missing on map-class turns.
- No Argus final heard on some failed completions.
- Biggy delegation-only ack without verified GUI delivery.

Those drove the repair; the accepted pass above is the current gate for map + GUI receipt on activated stack.

## Committed repair source (`450d4139` + `6894afb1`)

- **16 files** (+1091 / −28) at `450d4139`: guarded nowCOAST open, PTT hydration linkage, native `owner_visible_delivery_evidence`, governed Argus server TTS `timing_path`, semantic VM/py tests.
- `6894afb1`: `WORKSPACE_AGENT_HANDOFF_RULE` — absent `client_render_ack` = unverified; matching negative receipt = failed.
- Does **not** claim emergency live-weather routing or that `queued: true` TTS equals audible proof.

## Evidence / reports (out of repo)

- Root worker report: `~/Documents/Codex/.../dialog-schedule-20261009/cursor-tracking-delivery-reopen-report.md`
