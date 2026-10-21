# October 21 production checkpoint

This checkpoint preserves the installed shared backend, Workspace integration,
Daily Brief repairs and first Workspace Email automation. It is a source checkpoint
on the private deployment branch; it does not deploy or restart services.

## Installed behavior

- Shared task authority connects Workspace task operations and the finite native
  tool contract. Shared records preserve identifiers, history and operation receipts.
- Content artifacts retain their source, approved assets, revisions and export paths.
- Calendar color selection survives the reviewed Workspace script transformation.
- Daily Brief places Collect now beside Close Brief. The original four preferred
  YouTube channels and their graphics are restored. Preferred-channel reads remain
  bounded and truthfully report partial coverage.
- Workspace Email exposes Subscriptions and Email filters. Paid subscriptions and
  trials enter a persistent worksheet in the existing shared Records database.
  Fields include received/source date, provider, service/type, amount/currency,
  billing cycle, management link, status and review reasons.

## Subscription operation

The existing account-qualified Email acquisition feeds a local classifier. An
existing Hermes no-agent job runs scripts/email_subscriptions_tick.py every fifteen
minutes, including while the pane is closed. The profile copy uses the existing
cron environment bootstrap, explicitly binds the configured Biggy request profile,
and clears that binding on exit. Preserve the existing account identity checks.
The application files alone do not provision a scheduler or credentials on a new host.

The rule reads message bodies through the existing Gmail source; it does not execute
HTML, fetch email links, read attachments, send/move/delete mail, manage payments or
cancel subscriptions. It uses no external model. Account-bound cursors resume across
pages/restarts; store writes preserve receipts and optimistic revisions. Pause/resume
and review are owner-authenticated operations with conflict handling. The existing
Records write-disable guard remains authoritative.

Known provider/service identities can consolidate billing-domain variants. Uncertain
identities remain review candidates. Free newsletters, ordinary purchases, promotions
and legal settlement notices are excluded. Unknown currency, cycle, dates and manage
links stay unknown. Signed tracking links are not rewritten into management links.
A cancellation email is historical evidence, not current account state.

## Verification and evidence limits

The completed twelve-month received-mail check covered October 21, 2025 through
October 21, 2026: 220 full messages, excluding Sent, Spam and Trash. Six initial matches
were reviewed into three visible records; a legal notice and duplicate supporting rows
were recoverably archived. Sources and history were preserved. An initial provider
rate-limit response was resumed with pacing; it was not an authentication failure.
The three records require review of unresolved facts. Personal amounts, email bodies,
message identifiers and account details are intentionally absent from this repository.

Nineteen targeted tests passed (fifteen subscription/intake and four existing Mail
cases). Tests use disposable storage and block sockets. Production worksheet display,
rule controls, pause/resume and restart persistence were inspected during the session.
Four existing Calendar-related failures in the broader source suite remain outside
this release; this checkpoint does not claim a fully passing repository suite.

Run the portable subscription and neighboring Mail checks from the repository root:

```sh
./scripts/test.sh tests/test_email_subscriptions.py tests/test_biggy_pa_sources.py -k 'subscription or mail' -q
```

The manifest records exact included runtime source hashes, the deployed Workspace
image/schema and Core version. Workspace source snapshots are under
releases/2026-10-21-production/workspace/; changed Core code nodes are under core/.
These snapshots preserve source and are not automatic deployment instructions.
Core exports omit credentials, settings, pinned data and execution payloads.

## Recovery and next work

Retain readers for records already committed. Do not downmigrate the Workspace
schema or restore pre-release databases over new owner writes. A source revert is
not authorization to undo account state, delete history or replay old operations.
Private runtime databases, OAuth material, cron state, deployment backups and raw
mail evidence remain outside Git and require their established private backup path.

The subscription rule remains enabled. Further email filters are held until the
Perplexity Pro Hybrid Security Gate review. Review the gate with the owner before
expanding filters or sending mail content to another service. Accepted Visual
Lighting, Calendar colors, preferred channels and the user's audio settings remain
protected. No new feature work is authorized by this checkpoint.
