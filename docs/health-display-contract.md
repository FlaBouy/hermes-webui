# Health display v1

`biggy.health-display.v1` is the shared ephemeral observation/display contract for
Biggy's Health panel and a later Watch GUI consumer. It grants no access and starts
no collection. It contains no owner/account/record/device identifiers. The existing
Biggy authenticated router and active Biggy profile protect its read-only endpoint,
`GET /api/biggy/health/display`, with `Cache-Control: no-store`.

The response has `schema`, aware `generated_at`, `sources`, `observations`,
`blood_pressure_trend`, and explicit `gaps`. No inputs choose sources or profiles;
query overrides are rejected. No persistence, audit readings, browser storage,
external export, new credentials, OAuth, Samsung permission, or device action occurs.

A source has `id`, owner-facing `label`, `state` (`available`, `stale`, `empty`,
`unavailable`, `not_exposed`), nullable `observed_at`, nullable `last_sync_at`,
nullable `age_seconds`, nullable `stale_after_seconds`, and nullable stable `reason`.
Here `last_sync_at` is the HAL cache update time, explicitly labeled **Cache synced**.
It does not establish provider measurement time. Future clocks are rejected.

An observation has `metric`, `source_id`, `value`, `unit`, nullable aware
`measured_at`, aware `observed_at`, `derivation` (`source` or `derived`), and `state`
(`available` or `stale`). Unknown/missing observations are absent, never zero.
Source clocks/units are preserved; a display conversion of source duration seconds
into hours/minutes is explicitly labeled. Zero is allowed when valid for that
metric. Ambiguous duplicate streams are displayed unavailable rather than merged.

Current metrics: `current_hr` in bpm; `sleep_score` and `readiness_score` in
score / 100; `total_sleep_duration` in seconds; `resilience_level` as one existing
source enum (limited/adequate/solid/strong/exceptional), without a numeric unit.
HRV is reserved in ms but has no source observation in this first slice. Stress
values are omitted because current cache stress is missing and derived numeric
semantics are not qualified by the existing summary contract.

BP is one atomic observation: metric `blood_pressure`, value object containing
both numeric `systolic` and `diastolic`, unit `mmHg`, one source and known measured
and observed times. Neither component is independently selected, joined or imputed.
The future adapter helper enforces this shape; no BP adapter is activated here.
`blood_pressure_trend` is currently empty. A future display needs at least two
paired timestamped source observations, no duplicate timestamps, and one source;
it shows a paired table with units and no diagnosis. No clinical threshold colors
or recommendations are inferred.

Oura source reuse: existing fixed HAL static cache transport in
`pa_brief_hal_display.fetch_cache('oura', deadline)`, followed by existing Brief
`project_hal_oura` and `valid_summary` admission. Numeric allowlisted values are
read directly from the admitted cache, without parsing rendered fact prose. The
same source's resilience enum is preserved. Cache freshness uses that envelope's
TTL and stale status; metric sample clocks remain unknown. Cache errors/auth
failures are unavailable. BP and HRV explicitly explain their remaining dashboard
adapter gaps, independently of Watch voice transport.

The parent GUI owns the child surface. Health's dynamically inserted button follows
Brief in the current same-origin Workspace iframe. The controller keeps that frame
mounted, hides it during Health, restores its display/title/labels/focus, owns one
history marker, and disposes the request/timer/listeners/style/entry on teardown.
Close, Escape, in-panel Back and browser Back restore Workspace. Requests are
aborted on disposal; late completions cannot paint. A new open is deferred while
programmatic history Back completes. Repeated selection is idempotent. Existing
Brief keeps its own child lifecycle and cannot replace an active Health child.

This staged source requires parent-coordinated integration into the current
`biggy-brand.js` and `api/routes.py`, plus the three new assets/module. The parent
must update the brand loader content pin. There is no separate PLATO Workspace
asset change: the parent inserts Health into the existing frame after load.
Source tests and synthetic screenshots do not prove installed or owner acceptance.
