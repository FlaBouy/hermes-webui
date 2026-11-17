# Content publication state

Publication status and action eligibility belong to the exact accepted record,
version and immutable export job. The browser retains per-item attempt history;
a previous profile-wide pointer is retained as legacy evidence and cannot label
or block a different accepted item. A status response never replaces the accepted
artifact. When available, the accepted and reported image hashes must agree.
Editing the current draft hides its publication actions until it is accepted.

An explicit attachment failure that stops before Post is terminal `blocked`.
Repeated clicks and reloads do not upload again, reconcile or create another
attempt. Definite blocked attachment observations in older `unknown` records are
projected read-only as blocked; original records remain intact. A contradictory
Post-click observation, missing publication fields, timeout or uncertain actual
submission remains `unknown`. A result check never grants replay authority; the
legacy Resume control and endpoint cannot create recovery children or resubmit.
No remote draft absence is inferred.

Owner-reported manual publication is a separate local provenance overlay, never
a provider receipt. It binds record/version/image hash and destination; seed
status also carries its accepted artifact identity. It suppresses automatic
publication of that exact item without claiming independently verified external
content or a permalink. Existing approvals, drafts, images and attempt journals
are not rewritten. Missing/malformed/unreadable overlay data fails closed when
present. No automatic retry, scheduling, extension permission grant or browser
navigation is introduced.

The overlay `owner-reported-publications.json` resides in the existing private
Content simple-workflow directory. Each report records `record_id`,
`record_version`, `accepted_job_id`, `graphic_sha256`, the account/group/category,
`state: owner_reported`, `external_verified: false`, and the owner's statement
and source reference. It is created only from explicit owner evidence; this
repair adds no endpoint that can assert an owner statement.

Verification uses isolated DOM/storage and SQLite fixtures with no real browser
or external publication. Actual layout and active-tab behavior require a later
permitted GUI window; installing source does not refresh an already open tab.
