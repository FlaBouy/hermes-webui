# t_420720ff — Gulf tracking map delivery (status)

**Branch:** `fix/v6-embed-console-cleanup` → `private` (`FlaBouy/hermes-webui-smedley`)  
**Root activation (reviewed):** commit `450d4139` — API responding; idle / active0 / unacked0 at handoff.  
**Owner real PTT / HAL glass verification:** **OPEN** (not satisfied).

## Current owner-visible symptoms (actual, pre-PTT proof)

- NOAA **nowCOAST dialog missing** on live map-class turns.
- **No Argus final** heard on failed df2-class completions.
- Biggy **delegation-only ack** (“you asked Argus”) without new governed plan when prior GUI delivery did not verify.

## Committed repair source (handoff baseline `450d4139`)

- **16 files** (+1091 / −28 lines): GUI guarded nowCOAST open, PTT hydration linkage, native `owner_visible_delivery_evidence`, governed Argus server TTS `timing_path`, semantic VM/py tests.
- Does **not** claim live weather emergency routing or audible TTS proof (`queued: true` ≠ heard).

## Evidence / reports (out of repo)

- Root worker report: `~/Documents/Codex/.../dialog-schedule-20261009/cursor-tracking-delivery-reopen-report.md`

## Next gate

Owner PTT on activated stack after Root deploy; correlate `client_render_ack` and timing JSON — absent ack = unverified, negative matching ack = failed.
