# USPS expected physical mail

Workspace → Email shows a compact **Mail watch** control beside **Email filters**. No idle card or zero-count badge is displayed. A count includes only fresh important releases and uncertain previews; source failures, stale coverage, paused and quiet states are visibly distinct. **Email filters → USPS mail**
opens the current previews, relevant/junk corrections, important/ignore sender cues,
and quiet hours. The default quiet period is 21:00–08:00 America/Chicago, including
DST. Uncertain items remain available during quiet hours; important heads-up notices
are deferred until the next existing Email intake outside that period.

The existing `scripts/email_subscriptions_tick.py` job continues every 15 minutes.
There is no new scheduler, LaunchAgent, provider, OAuth scope, or package tracker.
The USPS rule can run while the paid-subscription rule is paused. Failure of USPS
preview collection does not stop the subscription rule. Both use the existing
profile/account boundary and private lock/atomic state file.

Only exact USPS Daily Digest subjects from the exact Informed Delivery sender with
recipient Gmail's first aligned passing DKIM/DMARC authentication result qualify.
The scanner covers seven received days, excludes Sent/Spam/Trash, and paginates
20 digests per tick. This verifies available Gmail evidence, not a guarantee against
all email forgery. Source failures, missing digests/previews, stale checks and source
age are visible. An empty check never means all physical mail is unimportant.

Recognized USPS HTML preview IDs resolve only MIME `cid:` JPEG/PNG attachments
through the same authorized Gmail client. Remote pictures, tracking pixels, links,
share buttons, package information, and supplemental ride-along artwork are not
fetched or executed. Installed Tesseract reads local temporary rasters; only words
with OCR confidence at least 55 contribute. No external vision/model service receives
images. New/unsupported layouts remain reviewable gaps. Private JPEG thumbnails and
bounded OCR evidence are retained with at most 100 previews / 10 days; source Gmail
messages remain unchanged. The current API exposes thumbnails/reasons, not OCR text.

Classification starts with conservative government/VA, bills/account notices,
insurance/medical correspondence and legal/tax cues. Strong advertising cues suppress
obvious marketing; conflicting cues require review. Sender list rules use visible
source sender cues / initial OCR lines. These are tunable substring cues, not verified
identities. A relevant/junk correction overrides the rules for that preview and may
be reset. Rule edits immediately reclassify retained previews. Optimistic revisions
reject stale saves. Mailpiece keys include account, digest date and image hash;
alias digests or repeated scans cannot create a second same-day preview alert.

Notices say **expected mail**. Images cannot establish contents, urgency, actual
arrival, delivery, receipt, or even all pieces in the source inventory. Current
campaign representatives may include digital-only USPS promotions. Source sender
labels describe the digest's cue, not an independently verified sender. Important
heads-ups expire after 48 hours; older evidence remains marked stale for review.
No email/SMS/push messages are sent and no Gmail labels, mail, or sender relationships
are changed. Existing package tracking remains separate.

Deployment: back up touched source files and private email-automations state, verify
pre-change hashes to preserve concurrent work, install only the scoped files, reload
only the idle Biggy WebUI service, enable USPS through its existing authenticated
Email UI, and run the existing tick once. Roll back source files from that backup;
restore state only while intake is idle and only if intervening owner changes have
been reviewed. Credentials and shared-record state are outside this feature.

Important released previews also appear in the Daily Brief's existing Mail collection
and its current display-supplement flow. The supplement reads the saved local intake
evidence on opening Brief, qualifies the existing profile/account, and labels its
clock separately from the immutable Brief snapshot. It never rewrites a Core receipt,
recollects mail images or creates a scheduler. Quiet/stale/paused/failing evidence
cannot produce an important row; junk and uncertainty remain in Mail watch review.
Stable mailpiece IDs deduplicate repeated evidence and display refreshes.
