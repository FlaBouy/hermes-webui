# Content creation lifecycle and recovery

Creation requests retain exact operation identity before submission. Receipts
separate running, complete, failed and unknown. Running requires a matching
active-operation marker plus the held workflow lock; a stale/orphan receipt is
unknown, never silently failed or replayed. Explicit terminal generation and
preflight failures remain in history and can release only their exact client
pending marker. A generation transport timeout or interrupt acknowledgment alone
does not prove terminal failure. Image journals retain request/thread/turn IDs;
repeated calls for an existing image-operation directory never regenerate it.

The browser preserves drafts even before initial loading, leaves text editable
while work is running, and does not apply old generated copy over newer edits.
Response cleanup checks the currently stored operation identity. A stale callback
cannot remove a newer marker. Closed-page requests retain their identity for
read-only reconciliation. HTTP time bounds release client waiting only; they do
not declare the underlying generation failed or authorize a second submission.

The modal preserves its existing iframe on Close. Reopening sends a same-origin,
source-checked reconciliation message, so a known terminal receipt can release
a stalled client wait without reload or duplicate generation. Unknown outcomes
remain protected; the browser does not clear global storage or start a new job.
Failed-request retirement stores an operation-history summary before removing
that exact pending marker. Existing approvals/artifacts/operation history remain.

Simple workflow exceptions may follow partial local or image work; generic
field-conflict no-effect markers are not used to retire those requests. Exact
read-only workflow outcomes own their recovery classification. Capability checks
occur after the request receipt is reserved, so a preflight failure is retained
and resolvable instead of leaving an untraceable client request.

These checks are isolated fixture evidence, not proof of a specific remote
Windows browser's pending identity or final pixels. Activation must preserve
owner work and coordinate shared service use. No generation, upload or public
post is part of lifecycle regression testing.
