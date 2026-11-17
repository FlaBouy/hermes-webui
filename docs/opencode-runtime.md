# OpenCode in Biggy

Owner-directed direct integration, October 27, 2026. The existing Hermes/Biggy
browser UI remains the workbench. New Biggy conversations select OpenCode by
default; previously persisted runtime selections remain with their conversations.

`api/opencode_runtime.py` translates native OpenCode events to existing GUI text,
reasoning, tool, clarification and terminal events. OpenCode owns its inference,
agent loop, tools, context and native session history. The GUI stores the native
session identifier plus its own transcript and journal. It does not run Hermes's
agent loop for these conversations. The selected model and workspace come from
the existing Biggy resolvers. Profile identity and memory files are supplied as
native OpenCode instructions.

`api/opencode_transport.py` connects to the native `ai.biggy.opencode` launchd
service on authenticated loopback port 4096. The private connection record is
`~/.config/opencode/biggy-runtime.json`; never expose its management password. It uses
the installed OpenCode binary, not a substitute harness. No extra tool allowlist,
agent-step limit, test-only permission profile or CLI question/plan suppression is
configured. Native permissions remain available through the GUI's existing
clarification dialog. That dialog retains its existing response-expiry behavior;
an unanswered permission is rejected, never automatically granted. Multi-question
requests are shown sequentially. Multiple labels can be entered on separate lines.

The engine remains running across GUI turns and GUI restarts. Native session
history persists in OpenCode's normal store and is resumed on the next turn. Stop
requests native abort for that session and closes its event connection; it does
not terminate the engine's other sessions or the shared LM Studio service.
Every advanced native feature is not certified by this initial integration.

`static/biggy-opencode.js` provides the per-conversation selection and keeps native
questions above the cockpit. The legacy realtime typed-send interceptor yields
to the ordinary GUI sender for OpenCode. Legacy pedal telemetry cannot overwrite
OpenCode's conversation outcome. Existing explicit voice, Planner, fleet and ARGUS
services retain their separate routes; this change does not replace their policy,
publish new adapters or confer worker-dispatch eligibility.

Recovery uses the private pre-install source/profile-state checkpoint recorded in
the task's recovery manifest. Restore only the affected files and configuration,
after preserving subsequent work and stopping an active turn. Never reset the
whole dirty checkout or overwrite an open database. Installation and GUI use do
not establish acceptance of every native capability or full-system recoverability.


OpenCode turns reserve a durable per-profile recovery record before submission.
If the connection closes, cancellation fails, or the WebUI restarts, further
chat tasks for that profile are held. The recovery controls can inspect native
parent and child sessions or request abort; the hold clears only when the
submitted turn has a terminal native reply and no reported native task or tool
is active. A private snapshot of native history and statuses is retained. If
submission cannot be confirmed or the service is unavailable, the hold remains
for manual investigation. No prompt is replayed. Existing DeepSeek Harness
conversations remain readable; new Harness execution is disabled. The selected
model is passed to OpenCode; Biggy reasoning settings are not forwarded and
OpenCode uses its native defaults.

Office Planner read: the Biggy-specific native plugin exposes
`office_planner_read`. The WebUI bridge binds the native session to one active
Biggy OpenCode stream before reading the existing profile-local Office Planner
SQLite store in read-only mode. It returns its source, observation time, count,
and tasks; it cannot change tasks or initialize a missing store. This is the
Office Planner source, not Workspace tasks or the fleet board. It does not by
itself establish NATS or ARGUS integration. Models can misstate or invent
results; the native tool output is the evidence and failures must remain
visible as failures.

OpenCode response text and reasoning are buffered until the native turn settles;
tool progress and permission prompts remain live. When the Office Planner tool
runs, Biggy puts a source-labeled snapshot count and status breakdown before the
complete model response. Failed or malformed tool results are labeled unverified.
The model response remains unverified and may conflict with the source check;
the check is not validation of its narrative, other Planner sources, or a cure
for hallucinations. A direct link to a saved OpenCode conversation shows its
history while the explicit HOME action clears the view.

ARGUS travel: `argus_travel_read` hands the current owner turn, unchanged, to
Biggy's existing ARGUS transport and route-contract checks. It uses the same
signed-owner/native-session binding as fleet status, retains one durable receipt
per stream, and reads that receipt on repeat tool calls instead of replaying the
handoff. The native model receives the existing configured origin and active-trip
context. Its generic tools cannot establish an ARGUS result. Returned source
models and calendar evidence are appended as the final ARGUS message for the
existing Travel renderer; native model text remains in the transcript. No speech
is queued by this adapter. Pending or failed evidence remains unverified.

The model-facing ARGUS result is a compact source summary with route metrics,
all category counts/names and calendar status. Geometry and complete display
models stay in the durable receipt and pass unchanged to the Travel renderer.
The final ARGUS message summarizes those models, including all returned categories.
The existing PA `Prepare Calendar Window` node preserves supplied windows and
its explicit-date parser. An unresolved travel date returns `date_required`
clarification evidence, with no calendar window or calendar-provider lookup;
it never substitutes today for an undated trip. An explicit today request and
ordinary non-travel calendar reads retain their existing behavior.

For turns that used only `argus_travel_read`, the visible answer comes from the
returned source models and calendar evidence. Native model prose/reasoning is
retained in `opencode_native_messages` and native history, so an unsupported
paraphrase cannot replace the source answer. Mixed-tool turns retain their
existing answer presentation plus the ARGUS source message. Calendar summaries
include the exact queried bounds; a window is not a verified game date.

Explicit ARGUS travel turns emit the existing quick Biggy acknowledgment before
model setup. Returned ARGUS evidence and its existing server-owned Alistar speech
are published at tool completion, before native final prose; native inference,
history and all other tools continue unchanged. The durable receipt marks source
publication to prevent duplicate speech. Final messages retain source voice and
hard-bind metadata. Explicit silent verification suppresses acknowledgment and
final speech; browser auto-read honors suppress_speech and cannot fall back to Austin.
The existing schedule resolver also selects the earliest eligible upcoming Auburn
home fixture from actual home/away, neutral, status and date fields; stale or
ambiguous results remain unresolved. Model pre-tool latency remains observable;
no runtime caps, model setting changes or governance bypass were introduced.
Server-owned finals retain their complete utterance in server_spoken_text and
leave browser spoken_text/spoken_reply empty. This also prevents a duplicate
clip in already-open browsers that predate the suppress_speech guard; no owner
tab reload is needed. Voice ID, personality and hard-bind metadata are retained.

Admission reservations remain held during ordinary native execution. The start
recovery banner distinguishes that duplicate-prevention hold from uncertainty:
it omits recovery controls only when the same retained request, native request
and stream IDs match a live starting/submitted worker and this browser's OPEN
EventSource. Missing identity, lost connection, unresolved worker state or failed
status reads retain the warning. No reservation is released by this UI decision.

Queued static-map hydration now resolves to the final retry's render boolean,
not Promise.finally's preserved first result. Camera-fit rerenders return their
promise to the same acknowledgment path. Failed route acknowledgments include
the panel's existing status/error text through the existing error field. These
changes correct render settlement; they do not prove historical or current
pixels. The installed Biggy extension uses /static/biggy-brand.js?v=auto and
the existing asset loader fingerprints its bytes on normal page load. No index
script override, extension trust setting or forced browser reload is needed.

ARGUS owner identity propagation preserves the strict signed-cookie path. The
strict capture predicate is recorded first with finite redacted reason codes.
Only missing_signed_cookie can enter the approved ARGUS transport alternative.
That alternative requires the existing configured Tailscale Serve middleware
owner/device admission and unchanged profile, origin and CSRF checks; arbitrary
headers, invalid signed cookies and generic LAN/local-socket identities cannot
create it. An immutable server-owned snapshot is bound to request/session/stream,
reclassified against current policy at each use and released with the stream.
Only argus_travel_read accepts that binding; fleet and other tools retain signed
cookie requirements. No new credentials, cookies, devices, origins or access
settings are created. Both previously settled TD requests remain untouched.

Physical-pedal map handoffs retain their existing realtime durable reservation,
validated read plan and governed selected-read entry. A currently owned physical
handoff with matching SID/RID, active native_pending ownership, live matching
lease and exact transcript is not intercepted as a new OpenCode submission.
It continues to native_gpt_entry/realtime_tool_handoff and its existing atomic
source receipt. Ordinary OpenCode, foreign/stale/mismatched handoffs, client-only
flags, attachments and write plans retain normal admission rules. No OpenCode
reservation is invented and no retained uncertain handoff is automatically
replayed or marked complete. Voice services/configuration are unchanged.

Admission-status reads distinguish a missing/invisible GUI session (404) from
an unavailable journal/native status (503). Only the session lookup's KeyError
is classified as missing; later status exceptions retain the uncertainty hold.
The browser reports session missing without clearing retained request markers,
cancelling, resending, creating or switching sessions, or changing drafts.
New unsaved session shells are process-local under the existing session model;
a reload may remove them. Asset version skew and session recovery are separate.

ARGUS's display/spoken source summary formats returned calendar bounds in
America/Chicago (Central time), including local day/date and times where needed.
Local midnight-to-midnight windows use whole days and retain the provider's
exclusive end. Exact ISO bounds, coverage and event data remain unchanged in
calendar evidence and the model tool result. Event dates are labeled separately
from the calendar period checked; a wider returned query is not a claim of
travel-day-only coverage. Missing/naive/invalid bounds are not guessed.

Biggy Voice consumes one correlated completed handoff_to_pa_core function call
from the Realtime response through its existing durable handoff. The exact saved
current owner transcript and only the supplied scoped arguments are forwarded;
prior saved conversation/venue facts remain context. Empty, malformed, multiple
or foreign responses never become a completed blank reply or automatic replay.
Finite provider status/output-kind diagnostics contain no arguments or secrets.
An active server-registered browser maps_read handoff, like the physical pedal
map path, uses the existing governed selected-read executor instead of a new
OpenCode admission. Client flags, old receipts, transport mismatches, writes or
missing map plans cannot take that branch. Ordinary TD/OpenCode stays unchanged.
The optional manual ARGUS composer shortcut uses existing voice styling and is
hidden without a draft/idle owned voice session; retained recovery/error controls
are unaffected. Existing providers/models/voice settings are unchanged.

Biggy Voice activation from an empty cockpit creates a conversation through
the existing newSession flow, preserving composer text/files and chosen runtime
before claiming voice ownership. Repeated clicks share one activation attempt.
Busy, insecure-origin, creation, draft/runtime-change and connection failures
are visible in the voice strip; no microphone permission or provider change is
made. A page must load the fingerprinted client asset to receive this correction.

Browser Voice's live generated answer uses the existing owned presentation
helper and an ephemeral exact-SID/turn projection. Pending/temporarily empty
refreshes preserve it, including when the host's typed runtime is OpenCode.
Canonical messages are not modified or submitted by this projection. Terminal
reads, cancellation/error, new turn/session/profile and Home dismiss retire it.
This changes display retention only; audio generation, playback, response timing
and provider/endpointing settings are unchanged. Literal viewport movement is
not diagnosed or claimed fixed by this correction.

Conversation geometry is owned by the existing lane boundary helper. The
optional round-trip diagnostic monitor does not write the conversation's left
or top position, even while hidden or during speech/presentation updates.
The boundary helper clamps visible lane bounds to the viewport after content
changes and resize, retaining valid inline positions and accounting for ancestor
scroll offsets and fractional CSS dimensions. Long responses continue to scroll
inside the lane. This is presentation only; voice, model and playback timing are
unchanged. Offline DOM tests cover desktop/narrow/mobile bounds, ancestor scroll,
stale inline coordinates and speaking/completion/interruption/error transitions.
Actual owner-tab geometry and loaded asset versions require separate observation.


Browser Voice maps/calendar plans may select calendar_window_resolution=
`event_or_travel_date` instead of fabricating calendar_window timestamps. This is
valid only for maps plus calendar reads; ordinary calendar-only plans retain the
bounded ISO-window contract. ARGUS's existing calendar/venue resolver determines
the event date from fresh source evidence, preserves supplied travel windows and
returns date_required when unresolved. Next Auburn football games use actual
home/away/venue markers, never a blanket home-stadium assumption. Lynn Haven,
Florida is the departure default; explicit owner origin wins.

A completed tool-only provider response is recorded as transferred, with no
claim of interrupted or completed speech. Failed plan validation logs only SID,
request ID, fixed reason/validation codes and reservation presence, never the
lease, transcript or tool arguments. A matching not_admitted response is emitted
only for a pre-reservation invalid plan with no existing identity. The client
releases that idle voice owner and resumes its normal connection for the next
explicit push-to-talk input, only if release succeeded and session/epoch still
match. Unknown, foreign, duplicate or ownership-conflicting outcomes retain
checking and never resend work. Results stay bound to the original conversation;
a completion notice can identify it without changing the selected conversation.


The coordinated Browser Voice lifecycle correction normalizes a verified ARGUS
map result to one specialist identity before final publication. Speech resolves
the existing configured ARGUS voice, including a verified retained map's older
Alistar binding conflict, and reports the selected speaker to the result player.
A client-supplied voice ID cannot replace that configured selection. Ordinary
Biggy speech keeps its existing voice/provider/model/settings.

After a completed governed result (or a genuine displayed-only result), the
client resumes its normal connection only after a matching SID/request/state
terminal receipt. The same session, epoch and explicit voice intent must remain.
It never opens the microphone automatically. Stop, reset/disconnect, session
switch, unknown audio outcome, lost/foreign receipt or unsettled work prevents
continuation. A conclusive pre-reservation rejection may resume only after
confirmed owner release. Existing work is never replayed.

OpenCode status-fetch failure without a known work identity is displayed as a
status-check problem. A local or previously observed native request retains its
exact uncertainty warning across failed checks; profiles are isolated and
request/draft records are not cleared merely because transport failed.

Backend and client changes are one coordinated activation bundle: load the
updated backend before clients load the new fingerprinted voice/recovery files.
This does not authorize a reload. Preserve current drafts/sessions and establish
actual voice idle before an independently approved activation. Offline fake
RTC/transport/player regression coverage does not establish physical audibility
or acceptance on the actual TD client.


### Browser Voice specialist reads and terminal handoff status

The Browser Voice read-only catalog requires at least one selected read tool. Its schema must not inherit the zero-tool allowance used by the separate Notes write contract. General specialist requests without a matching declared read use the existing full governed handoff with the specialized read plan omitted; malformed/empty read plans are never converted into a fallback submission.

`clock_read` exposes only existing PA Core runtime-clock metadata. The read carries an IANA timezone (default America/Chicago), an observed UTC instant, and a natural date/time response. It does not read or modify calendars, change the system clock, connect a source or grant private-data/action authority. Only the Browser Voice selected-read lane enables this clock extension; the ordinary native tool catalog is unchanged. Mixed reads retain each other source's status; clock evidence does not establish calendar/mail completeness. The selected assistant metadata controls the existing configured result voice, including explicit ARGUS non-map replies.

A model tool-only transfer is not admission or execution. The subsequent handoff carries its original voice turn ID. The server verifies the exact retained owner text, session, lease and transferred turn before recording disposition. A conclusive pre-reservation refusal is persisted on that exact row as not admitted. Unknown outcomes retain the durable request fence and do not release ownership or trigger replay. A retained completed result settles the transfer while audio uncertainty stays separate. Disposition refreshes preserve active composer input and do not navigate to a different conversation. Failed persistence is reported rather than claimed durable.

Old request identities are never replayed or silently rewritten by this protocol change. Any historical-status backfill requires a separately qualified canonical reconciliation; it is not part of client adoption.
