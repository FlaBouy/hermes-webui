# Local email security review

The current integration is **local review only** in the Biggy profile. It does
not authorize cloud export, send email, change the mailbox, or protect unrelated
Chat/Core, voice, media, tools or fleet relay paths. Additional email filters
remain held for the broader gate review. Existing subscription intake is unchanged.

## Owner workflow

The default review is a readable email: subject, From/To/Date, message text and
highlighted redactions. Prefer the plain-text alternative when present; otherwise
extract inert HTML text without executing code or loading images/resources. Links
are shown as text under a separate disclosure. **What the gate checked** shows message/part counts, inspected-text size, redaction
categories, processing timing and masked headers/MIME structure as readable fields.
The escaped raw payload is no longer displayed. Complete HTML/MIME source remains
in the inspected and hash-bound private candidate; it is not discarded from scanning.
Processing receipts are attached to their exact scan result, so a concurrent warm
check cannot replace an email inspection's timing.

The readable presentation is generated from the exact scanner offsets, stored
under the private candidate HMAC and included by hash in the review binding.
Changing the readable text invalidates the old review hash. Legacy raw-only
previews require a new inspection. No content summary is substituted for the
message, and no private raw body is sent to an external formatter.

The inspection dialog defines its own opaque surface, text, border and control
colors. It does not depend on cockpit theme variables being present in the
embedded Workspace document. CSS and both module entry paths are versioned
together when this component changes.

Workspace and PA Mail imports carry the local-gate version tag. A Workspace
opened before installation must reload once to replace its in-memory ES module.
A failed account qualification does not qualify retained summaries for inspection;
refresh the account before choosing an inspection.

Open the monitor's **Review** control, or `/static/security-gate-review.html`,
and sign in with the existing Biggy password. This creates a separate private
15-minute gate session. Then open Workspace → Email tools and select **Inspect
locally** beside a Recent inbox message. Confirm inspection to acquire that
explicit thread through the existing enrolled Gmail account.

Read the complete masked preview. Masking can miss sensitive details. Checking
“I reviewed this local preview” and confirming the existing password records a
local review only. It creates no send permission or external destination. Reopening
an unchanged retained preview reuses it; changed source or scanner policy requires
a new inspection. Unsupported content stays held. Closing clears the private modal;
signing out invalidates the gate session. No password belongs in a chat message.

## Data and authentication boundaries

The reader obtains complete bounded RFC822 messages, headers and MIME leaves,
with account, profile, authorization-generation, thread membership and freshness
checks. Text/plain and text/html leaves in multipart mixed, alternative and related
containers are inspected. HTML remains inert, entity-decoded source; every tag,
attribute, comment and script/style string stays in the scan, with no DOM rendering
or remote resource acquisition. Attachments, binary inline parts, unsupported
encodings, malformed or oversized inputs are held. Limits include 20 messages,
1 MiB per message and 2 MiB per thread;
classification enforces a 4 MiB canonical-text and 512,000 aggregate-token ceiling.
The 120-second and 5 GiB worker limits remain unchanged. Content is never silently
truncated to qualify a review.

The pinned MIT PII-Tracer runs locally in an isolated Python child with
OS network denial. It uses Apple MPS when available, otherwise CPU. MPS has a
4 GiB allocator cap in addition to the supervisor's 5 GiB RSS and 120-second
limits. This MPS path has not repeated the earlier expanded CPU accuracy study.
It scans serialized content and all decoded JSON strings;
source-offset mapping preserves escaped characters. A conservative ASCII email
rule supplements the model. Exact repeated windows are reused only within one child request (at most 256
entries); nothing is shared across messages or persisted. The base model's
expanded synthetic benchmark had
91.71% character recall, not perfect detection. The combined scanner's broader
accuracy has not yet been measured. Negative private scans are held rather than
interpreted as permission to export.

The supervisor enforces a 120-second timeout, samples a 5 GiB RSS ceiling and
1 GiB available-memory floor, and terminates its owned process group on failure.
Raw source travels through a local stdin pipe, not command arguments or logs.
Model, reader, transport, shared-limit and worker/policy hashes are bound into
inspection provenance. MIME leaf ranges point into a single complete body copy,
avoiding duplicate large HTML strings in the scanner payload.

A separate HttpOnly, SameSite=Strict cookie is registered server-side for 900
seconds and bound to owner/profile/auth generation. Legacy trusted-local sessions
cannot substitute. Exact configured loopback Host/Origin, CSRF, strict request
schemas and a persistent five-attempts-per-minute verifier quota protect writes.
Review additionally requires fresh password verification and the exact preview.

Private state resides under the existing Biggy `webui-state/security-gate`
directory: folder mode 0700, configuration/key/databases mode 0600. Retained masked
previews and signed audit/identity rows are private local state. These controls do
not establish encrypted-at-rest storage, complete retention/backup guarantees,
or protection from a compromised local account. Do not publish that directory.
No export route or external connector is available in this mode.

Local review uses a separate trusted preparation purpose. Ordinary private
routing addresses in mail headers must be fully masked before a local preview
can be staged. The default outbound policy still refuses those sources even
when masked. Both the local gateway and local policy refuse transmission. Secret
or engineering content and incomplete/negative private scans remain held. A local
review record is never an export approval. Policy errors expose fixed explanations
without source values; no private address appears in the error message.

## Verification and remaining qualification

The running app reports a matching loaded package build, local-review-only mode
and external_export=false. No restart was performed by this task. The owner has
accepted the monitor overlay. The actual Mail-pane path passed browser testing
with disposable authentication/mail fixtures and the real pinned model: masked
preview → fresh confirmation → local review recorded; sent=0. Current focused
repo tests also cover failure, freshness, replay, identity and process boundaries.

Actual owner sign-in and a supported real-email inspection remain owner steps;
no real mailbox bodies were read during this qualification. Broader adversarial
accuracy, complete outbound mediation, all-source integration and explicit
production release qualification remain outstanding. A local review is not a
whole-system privacy wall. See [monitor contract](security-gate-monitor.md).

### Resident detector and Hermes Scheduled Job

The existing app runtime now owns a resident offline PII-Tracer child. Model and
 tokenizer weights remain loaded; each request constructs its own text, token
windows, spans and exact-window cache. No email content is persisted by the
worker. This is memory reuse, not a guarantee of forensic memory erasure.

The child retains OS network denial, 4 GiB Metal allocator policy, 5 GiB sampled
RSS ceiling, 1 GiB available-memory floor and a 120-second per-operation deadline.
Timeout, malformed/cross-correlated responses, resource failure and owner process
exit terminate the owned process group. Ten idle minutes evict the child; a
subsequent operation reloads it. Code-version changes require app restart.

`security_gate_warm_tick.py` is a Hermes **no-agent script job**, scheduled every
five minutes under the Biggy profile. Its only command is `warm` over a private
0600 Unix socket inside the private gate directory. It accepts no email, source
identity, password, approval or export request. A filesystem lock prevents two
runtime owners. If the app has restarted and its socket is absent, the job uses
the existing fixed loopback access route to initialize the configured runtime;
it does not bypass owner review authentication. The detector has no mailbox
credentials or network access. No new LaunchAgent or LM Studio model is needed.

Pausing/removing the Hermes job stops keep-warm checks; the app then unloads the
model after ten idle minutes. Restarting/stopping the existing app also removes
the owned detector. The job does not scan the inbox, mark anything reviewed or
send anything. Full source-freshness and fresh owner-confirmation rules remain.

Short synthetic measurements before deployment: cold 15.52 s; successive warm
reviews 0.72 s and 0.37 s. These are model-path observations, not an email-size
latency guarantee; complete Gmail reads and long scans still take time.

### Outbound containment wiring — WebUI scope

Rick selected both web research and GPT/Core, with private requests held locally.
The first containment stage now places direct holds before the Biggy GPT journal,
Core auth/HTTP and legacy briefing handoff, and native thread/turn/tool-result IPC.
For enrolled Biggy, source-provided `scope: public`, a negative scan, a local
review record or an existing Core admission cannot permit transmission. All
unreviewed outbound payloads are therefore held; no public-send grant exists yet.
The fixed response says the request stayed local, suppresses speech, and is a
terminal privacy decision rather than provider-unavailable/fallback permission.

WebUI agent entry installs guards on the installed Hermes web search/extract
functions before provider selection, cache/rescue dispatch and query logging.
The main streaming/non-streaming model dispatch and iteration summary are checked
again on retries/fallbacks: only the existing exact loopback LM Studio transport
and chat-completions API mode are admitted. Initial fallback configuration is
also checked. The light-model urllib path refuses redirects and proxy routing.
Native/Core checks bind to Biggy enrollment even if the active GUI profile changes.
Removing/corrupting config inside an existing gate directory does not disable the
hold. Other unenrolled profiles retain their existing behavior.

The read-only monitor separately lists **Outbound held locally** and records
only fixed boundary labels, never query text, source IDs or detector spans.
Missing/stale runtime evidence removes the current hold declaration. Its global
`enforcing` flag stays false: this is not complete system egress protection.

Limits: this stage intentionally holds GPT/Core and WebUI web queries until an
exact destination/public-payload approval path is enrolled. It does not provide
a public web-search Send action. Hermes scheduled-agent/CLI processes, browser
network/media/realtime, arbitrary terminal/browser tools, auxiliary model calls,
telemetry, relay internals and all SDK redirect behavior are not fully mediated.
Local transport checks do not prove arbitrary local services perform local
inference. Do not describe this as a fleet-wide security wall or enable additional
mail automations on that assumption. Existing local email inspection/paid
subscription intake remain distinct from outbound permission.

Verification: direct spies prove no native RPC/Core auth/HTTP/vendor calls occur
for the tested private/unclassified inputs, including forged public fields,
profile switch, remote fallback and opaque native tool replies. Installed Hermes
web and model helper modules were exercised with synthetic requests using the
actual app interpreter; all held before provider/client creation. Repo test
Python lacked a transitive psutil dependency for that installed-module proof;
the existing app interpreter was used without installing anything. The broader
routing set has21 failures identical to a saved-source baseline; these are not
claimed passing or repaired here.


## Separate public-query purpose
Reviewed public DuckDuckGo search is a separate explicit GUI workflow and ledger. It does not enable email export, automatically forward private context, release native/Core holds, or prove fleet-wide coverage. See [public search](security-gate-public-search.md). The overlay labels public search enrollment separately; stale telemetry clears that declaration.
