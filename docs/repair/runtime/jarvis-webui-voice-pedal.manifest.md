# jarvis-webui-voice-pedal — repair runtime snapshot

Captured **2026-10-09** for task **t_420720ff** (no git repo at live path).

| Field | Value |
|--------|--------|
| **Tracked snapshot** | `docs/repair/runtime/jarvis-webui-voice-pedal.py` |
| **SHA-256** | `003a3857b5a5fd108d5560105ab2b7152c8e53123a537acf45123e53c76372aa` |
| **Live runtime path (Smedley)** | `/Users/rick/jarvis-pedal/jarvis-webui-voice-pedal.py` |
| **LaunchAgent label** | `com.flabo.smedley.jarvis-pedal` (gui/`launchctl kickstart` per pedal header comments) |

## Restore (operator)

1. Diff tracked snapshot against live path; copy only after review.
2. `chmod`/`launchctl kickstart` per comments in the snapshot — **not** automated from this repo.
3. This file is **source reference + CI**; it does **not** deploy or restart services.

## Limitations

- No credentials, `.env`, plist secrets, or owner session files are stored here.
- Snapshot is Python source only; live pedal may diverge until manually re-captured.
- Tests prefer live path when present (`/Users/rick/jarvis-pedal/...`); otherwise use this snapshot.

## Secret check (capture)

Pre-add scan: no literal API keys, bearer tokens, or password assignments in the snapshot body.
