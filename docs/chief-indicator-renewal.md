# Chief indicator renewal

The Fleet Chief dot shows verified native-call readiness. Its state comes from
the nonce-qualified server receipt and still expires at the returned deadline.
It is independent of the OpenCode/Hermes composer runtime.

The browser renews at half the receipt's remaining lifetime, bounded to a
50–750 ms delay. It schedules after a completed poll and permits only one poll
in flight. A stalled or failed request cannot extend green. Hidden pages stop
renewing; expiry still clears their indicator. Visible/pageshow resumes a fresh
read, including when an older read is still finishing.

This changes display polling only. The 1500 ms physical stream freshness fence,
observer identity, canonical abandoned-text policy, authentication, Call/Send
admission and all audio services are unchanged. Actual expired observations must
remain grey. A physical output heartbeat lapse can therefore still cause a
truthful readiness interruption; this correction removes avoidable polling gaps.

Regression: `node integrations/smedley-chief/tests/test_indicator_timing.cjs`.
The isolated VM executes the real browser adapter with deterministic timers; it
covers short leases, expiry, stalled/failed reads, disconnect/recovery, hidden
pages, teardown and pending reads across pageshow. It never controls the owner's
browser or sends a Call/message. Native rendered acceptance remains separate.
