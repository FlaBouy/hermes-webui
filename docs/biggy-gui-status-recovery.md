# Biggy status recovery

The fleet rail uses one availability-color writer, `cockpit-rail-status.js`.
`biggy-brand.js` provides evidence and validated launch details. Fleet evidence
expires by elapsed monotonic time since receipt, conservatively including request
latency and response-clock source age. Browser wall-clock skew does not turn a
fresh response red. Stale or unavailable observations are neutral/unknown;
explicit negative observations remain red. Cached launch metadata never renews
availability. Chief remains after the machine entries and retains its separate
native Call readiness qualification; grey must not be overridden cosmetically.

The Workers monitor retains absent identities when a successful response says
its underlying sources are incomplete, unavailable or truncated. Retained rows
have unknown activity and no verified runtime. A qualified complete inventory
can remove missing rows. A finite fetch deadline releases single-flight reads;
late timed-out responses cannot replace newer metadata. Session storage contains
metadata, not drafts, credentials or operation output.

Native worker samples are independent from task-card tracking. A persisted
`continuous_feed` or collector `running` flag does not prove freshness. The UI
must expire native activity using sample time. A task-context-bound exporter is
not a durable production status service; no new exporter, access grant, worker
operation or Call is installed by these frontend corrections.

Run `node tests/biggy_status_recovery.mjs` for isolated behavioral regressions.
Actual owner-window geometry, current Observer attachment and neighboring GUI
flows still require rendered acceptance; these tests do not establish them.


## Recovery checkpoint (2026-10-31)

This checkpoint is a selective source commit, not a declaration that all affected
services recovered. It includes the portable monitor core and status/Brief/session
repairs. The monitor host loader, private application gateway, native-operation
backend, and host-specific observer integration remain outside this commit:
their existing local scaffolding contains uncommitted dependencies and deployment
bindings that cannot be safely bundled with these portable repair hunks. The
monitor core requires an explicitly supplied read-only snapshot source; adding
these modules does not install, start, or dispatch a worker/application.

A bounded RAG scan/heartbeat experiment was installed, failed live adoption at
the existing startup guard, and was rolled back. None of that five-file candidate
is included here. Source rollback and reader-process recovery were verified, but
that does not establish that the Library producer is operational. Its last
qualified observation was a waiting guard with no fresh producer heartbeat.
Native worker telemetry and missing native bindings remain unresolved. Some
blocked diagnostic processes were not verified terminated; do not infer cleanup
from their observer commands ending. No further diagnosis, service lifecycle,
filesystem recovery, or access change is part of this commit.

Isolated behavior checks cover metadata retention, finite deadlines, neutral
expired Fleet status, explicit negative status, stable Chief order, authenticated
middleware-session precedence, and explicit fresh Brief scope without replay.
Earlier owner-browser checks covered monitor navigation and responsive layouts;
these do not replace ongoing live-source qualification. Brief rendering after the
rollback was unverified during a paused browser document response. Live message
sending/stream/history persistence, microphone/playback, Chief Call, collection,
publication and provider synchronization were not exercised as final acceptance.
This commit neither clears held/uncertain outcomes nor repeats any operation.

Focused checks (no live requests):

```sh
node tests/biggy_status_recovery.mjs
node tests/biggy_fleet_recovery.cjs
node tests/biggy_brief_recovery_scope.cjs static/biggy-brand.js
node tests/test_brief_failure_ui.cjs
python3 tests/check_session_cookie_precedence.py
```

Keep private deployment receipts, runtime state, credentials, screenshots and
incident logs outside the source commit. Preserve unrelated local changes.
