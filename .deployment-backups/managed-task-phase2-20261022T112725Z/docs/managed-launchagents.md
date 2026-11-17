# Existing launchd jobs in Tasks

The Tasks list can project explicitly registered macOS LaunchAgents alongside
Hermes cron jobs. The adapter never schedules or launches a second script.
Register services in the private WebUI state directory's
`managed-launchagents.json` with a `services` array containing `id`
(`launchagent:<label>`), `label`, `name`, `owner_profile`, `plist`, `snapshot`,
`log`, and optionally `stale_after_seconds` (default 60).
Registration is a trusted local operator action; HTTP clients cannot register
services, supply commands, or change paths. Existing authentication and profile
selection apply. Foreign-profile rows remain read-only, including server-side
control rejection. No launchd permissions, credentials, or persistent overrides
are changed.

State comes from `launchctl print`; a loaded interval job normally waits between
runs. Snapshot freshness is independent of last exit status. Unknown state,
inspection failures, stale/missing snapshots, and nonzero exits are shown explicitly.
Log text is escaped and its tail is bounded. Refresh obtains current observations;
this panel is not an alerting service or proof that downstream HAL consumed a file.

Run uses `kickstart` without `-k`. Pause uses `bootout` and lasts until Resume or
next login. Resume uses `bootstrap` only if absent. Calls serialize, repeated
pause/resume are idempotent, and controls verify loaded state after the command.
A run acknowledgment means requested, not successful publication. Never edit,
duplicate, delete, or reschedule a launchd row through the Hermes cron controls.

Retiring a legacy cron entry requires preserving its definition, output history,
and execution ledger before using the supported removal API. Retain a private
archive with a restore procedure; do not purge the archive or execution history.

Tasks opens in All Profiles view on every opening and reload. The existing
single-profile toggle remains available for the current visit. This is a display
default only; hidden profiles stay hidden and foreign controls stay read-only.
