# Security gate monitor

Settings → Session Controls → **Security Gate: On/Off** shows or hides a read-only
privacy gate overlay, alongside Round Trip and Dialogue. It defaults to Off and
stores visibility in browser local storage. Closing or hiding it never disables
enforcement or authorizes transmission. No model, audio, calendar or mail setting
is changed by this control.

The overlay shows the current fixed gate phase, declared coverage, inspected /
blocked / approved / sent counts and up to twelve recent metadata-only decisions.
It never displays prompts, mail contents, filenames, account identities, source IDs,
credential values, detector spans or approval tokens. Event phases and reasons are
finite backend vocabularies; arbitrary event text cannot enter the projection.

## Authority and freshness

`GET /api/biggy/security-gate/monitor` uses the existing authenticated application
middleware, requires the Biggy profile and returns `Cache-Control: no-store`.
There is no telemetry writer or enable/disable endpoint over HTTP.
Separate authenticated local-review endpoints do not authorize external export.
A trusted gate runtime owns one opaque internal publisher lease. A producer may
attach as production only after its actual policy and export controls are ready;
the monitor itself does not install or verify those controls. Coverage is an
explicit finite list (email inspection, email export and/or Records export), never whole-fleet proof.

A missing runtime is inactive. An expired ten-second publisher lease is stale and
cannot claim enforcement. Local-review runtimes are labelled “Local inspection · external export disabled”
and always project enforcement as false. Isolated runtimes are explicitly labelled as tests and
always project production enforcement as false. HTTP failures, invalid payloads,
profile refusal or missing routes clear previously displayed active evidence and
show **protection unverified**. Browser polling occurs only while visible, pauses
while the tab is hidden, times out and cancels old requests. Visibility and gate
state remain separate.

## Placement and lifecycle

The desktop overlay occupies the right side below the cockpit rail / Round Trip
panel when needed. Below 600px, it sits above the composer with bounded scrolling.
It has an accessible close control and synchronizes the Settings switch across
browser contexts. Reload restores visibility. Page teardown cancels requests and
timers; back-forward cache restore reinitializes observation.

## Current release boundary

The owner verified the overlay operational on October 22, 2026. The running app
now serves the monitor endpoint and local-only review integration. No restart was
performed by this task. The **Review** button opens the private sign-in/review
modal without selecting or acquiring any email. The visibility switch still
controls display only.

The local runtime publishes `local-only`, coverage `mail-inspection`, and
`enforcing=false`. Actual Mail-pane browser testing used disposable mail and
authentication with the pinned local model, and recorded one local review with
zero sends. Earlier component tests verified stale/lost feeds, bounded metadata,
390px/768px layouts and lease handling. They do not establish full mobile-cockpit
acceptance or whole-system egress protection.

See [local review workflow and boundaries](security-gate-local-review.md).
Actual owner sign-in remains an owner verification step. Existing account metadata
qualification does not grant any external destination or prove outbound coverage.


## Separate public-query purpose
Reviewed public DuckDuckGo search is a separate explicit GUI workflow and ledger. It does not enable email export, automatically forward private context, release native/Core holds, or prove fleet-wide coverage. See [public search](security-gate-public-search.md). The overlay labels public search enrollment separately; stale telemetry clears that declaration.
