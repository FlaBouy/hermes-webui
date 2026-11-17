# Biggy Workspace embed — Atlas deployment handoff

**Task:** `smedley-whiteboard-wiring-20260911`  
**Scope:** Authenticated same-origin Open Workspace (no separate owner login in GUI iframe)  
**Deploy/restart PLATO:** **not authorized for Cursor** — Atlas inventories ops and deploys after review.

## What shipped (code only)

### biggy-workspace (`inception/local-foundation`)
- `POST /api/v1/session/hermes-bridge` — S2S mint of owner session using bridge secret (not owner password, not DEV credential)
- `BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET` / `_FILE`
- `BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS` — exact `https://` Hermes GUI origin(s) for mutation CSRF
- Relative static assets + `EMBED_ROOT` API prefix for `/biggy-workspace/` mounting
- Tests: `tests/test_hermes_bridge.py`

### hermes-webui (`fix/v6-embed-console-cleanup`)
- Same-origin proxy `/biggy-workspace/*` gated by existing Hermes `check_auth`
- Server-side session mint + Cookie inject to upstream (token never in URL / browser logs)
- Open Workspace iframe → `/biggy-workspace/`
- Visual Planner View path unchanged (local office-planner)
- Tests: `tests/test_biggy_workspace_embed.py`, updated whiteboard contracts

## Required secrets (never commit; never put in URLs)

Generate one shared bridge secret (≥16 chars, not a placeholder). Install **identical** values:

| Host | Variable | Notes |
| --- | --- | --- |
| PLATO (Workspace) | `BIGGY_WORKSPACE_HERMES_BRIDGE_SECRET_FILE` | Prefer file `chmod 600`; not the owner password |
| Smedley (Hermes/Biggy GUI) | `HERMES_WEBUI_BIGGY_WORKSPACE_BRIDGE_SECRET_FILE` | Same secret bytes as PLATO |

Also set:

| Host | Variable | Example / rule |
| --- | --- | --- |
| Smedley | `HERMES_WEBUI_BIGGY_WORKSPACE_UPSTREAM` | `https://plato.tail061f03.ts.net` (origin only) |
| PLATO | `BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS` | Exact Hermes GUI origin, e.g. `https://<smedley-gui-host>` (comma-separated if multiple) |
| PLATO | Owner already configured | Bridge returns `setup_required` if owner password never set — **do not** invent passwords in this handoff |

Owner password login on direct PLATO URL remains intact. This bridge does **not** disable Workspace auth or Hermes auth.

## Deploy order (Atlas)

1. Deploy/restart **Workspace** on PLATO with bridge secret + embed origins (preserve existing DB/state, revision2 / seven tasks untouched).
2. Configure Hermes env on Smedley (upstream + same bridge secret).
3. Restart **Hermes/Biggy GUI only** after env is present (not a PLATO restart from this card).
4. Smoke (owner browser, already GUI-authenticated): Open Workspace → planner UI, **no** Owner sign-in panel; session probe authenticated; Close Workspace still works.
5. Confirm Visual Planner **View** still opens local whiteboard; saved Local-First revision2 / 7 waiting tasks unchanged.

## Rollback

- Unset Hermes upstream/bridge env → `/biggy-workspace/` returns 503 (fail closed); GUI otherwise unchanged.
- Unset Workspace bridge secret → mint returns `bridge_not_configured`; direct PLATO owner login unchanged.
- File backups: `hermes-webui/backups/workspace-session-embed-20260911-074736/`

## Missing inputs for Atlas (if unknown)

1. Exact Hermes GUI public origin string(s) for `BIGGY_WORKSPACE_HERMES_EMBED_ORIGINS`
2. Confirmation Upstream is Tailscale Serve origin `https://plato.tail061f03.ts.net` vs loopback `http://127.0.0.1:18765` from Hermes host
3. Path to secret files on each host (outside Git)
4. Whether owner password is already configured on the live Workspace DB

## Non-claims

No PLATO deploy/restart performed. No production state mutation. No owner-facing login steps generated. No new standalone service or dependency added.
