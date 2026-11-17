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

## Application observations and safe controls

Registrations can specify `observer: json_publisher` with `output_schema`.
This verifies bounded JSON, schema, explicit observation, file freshness and the
embedded timestamp. Numeric totals are displayed separately. Partial source
coverage is explicit and does not claim another host was observed.

`observer: operator_executor` reads a bounded log sample, last completed pass,
current-pass failures, log byte size/activity and bounded queue directory counts.
It never loads or executes queued records. Optional `board_db` queries failing
target statuses through SQLite read-only mode. These are sampled observations,
not a new executor ledger. Missing queues, missing outcomes and stale activity
remain errors/unknown, never zero-success results. Queue entries include skipped
and filtered records and are not necessarily eligible actions.

`control_actions: []` makes the executor monitoring-only, enforced in the API
before any launchctl command and reflected in the GUI. Other registrations retain
the existing publisher controls. Runtime OS ownership and execution scope are
shown separately from the existing default-profile management boundary. Host
LaunchAgents have no intrinsic Hermes profile; no runtime is reassigned and no
foreign-profile controls are granted. Registration does not change a job's
arguments, permissions, cadence, credentials or functional behavior.

### Monitoring inventory

Trusted local registries can project up to 100 unique user LaunchAgents. The
`service_only` observer never runs application probes, reads raw log content or
enables controls. It reports actual launchd state, configured cadence, prior
process exit, log metadata and an explicit unknown application outcome. A prior
zero exit or currently running process does not establish successful work.
Missing log metadata does not by itself imply application failure. Startup and
on-demand jobs report idle when loaded but stopped; not-loaded is distinct from
an intentional user pause. Profile visibility and owner control boundaries apply
to these rows exactly as to existing adapters.

The display coverage count describes the registered local user LaunchAgents and
visible Hermes jobs. It does not claim a complete OS/system daemon or crontab
inventory. Newly inventoried services remain monitoring only pending separate
review of safe controls and useful application health probes. No service or
scheduler is created by adding a display registration.

### Email and executor recovery

Email ingestion diagnoses authorization failures without exposing credentials.
A message disappearing with HTTP 404 after listing is recorded as unavailable
and does not fail the batch or mark that message ingested. Other provider errors
remain failures; account fences, cursor preservation, deduplication and the
existing non-overlapping scan lock remain authoritative.

The local executor reconciles verified already-archived targets idempotently,
retaining exact original request bytes and receipts. Its wrapper preserves
application exit failures. Active output is bounded to 8 MiB segments and quieter
skip logging; rotated archives are retained without automatic deletion. Total
archive storage therefore remains an explicit operational retention decision.

### Scoped health evidence

Monitoring registrations can declare bounded, read-only loopback JSON/text or
known-file delivery probes, or timestamped local receipts. Probe reads never
invoke subprocesses, follow redirects, inject credentials, change service state,
consume queued work or send test messages. HTTP assertions must match actual
application fields; timestamps must be finite, timezone-aware when textual, and
fresh. Readiness is scoped to the documented endpoint/receipt rather than whole
application functionality. A fresh project root with failed stored receipts is
degraded. A fresh Cursor checkpoint with current malformed-input warnings is
also degraded.

Every inspected service includes purpose, dependencies, inspection time and a
verification limit or next step. Inspected-only findings are labelled as such;
without a safe probe they are not continuous health assertions. Hardware,
external delivery and application transactions remain unverified when excluded.
A historical nonzero process exit remains visible separately from current
application health. No newly monitored service gains controls.
