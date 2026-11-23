# Fleet communications status

The existing Biggy Settings **NATS status** panel lists the machines in the
existing fleet machine registry (`api.biggy_fleet._REGISTRY_ROOT/machines.json`).
Opening it reads retained evidence. **Check fleet now** performs one bounded batch
of read-only checks; it does not dispatch an agent or start background probes.
The existing HTTP/NATS selection and `/api/biggy/fleet-nats/` routes remain unchanged.

HAL, Smedley, TD and Prometheus use their existing commissioned FleetComms
`get_system_status` workers. Success requires correlated ACKNOWLEDGED and
COMPLETED receipts from the expected worker, addressed to Smedley, within the
original request window. The normal pane shows a compact status, short freshness
indicator and status-retrieval timing for each machine. Exact receipt times,
correlations and identities remain in the protected response and evidence journal;
they are not repeated in the pane. An ACK alone is not success. Only a recent
existing worker heartbeat permits a new probe; an offline machine is not sent a
queued check that might execute after it returns. Prometheus is a laptop, so its
absence is reported per machine rather than classified as a fleet-wide outage.

PLATO is a TrueNAS storage/service host. It uses the existing key-authenticated
SSH reporting connection to read hostname, pool health and running container
status. It is not required to host a NATS worker. A port opening or HTTP 200 cannot
satisfy this report. The pane identifies PLATO as NAS/SSH, with report status and
a short health reason when needed; exact pool/service details remain in the
helper's transport evidence journal.
SSH runs noninteractively with strict existing host-key checking; no new access
or trust is provisioned.

Other registry entries remain visible as uncommissioned/unsupported until a
separately approved existing transport is inventoried. Registry availability and
identity errors hold new checks rather than falling back to a fabricated fleet.

Each new batch freezes its own correlations. A lost/uncertain result holds new
checks and offers **Trace previous check**. Trace retrieves the original
identities and never republishes; old two-worker batches remain traceable. SSH
trace reads its retained report and does not execute another command. Read-only
SSE reconnects only project retained observations. Stale results are labeled.

The private runtime config continues to pin the helper package digest. Updating
these sources requires a matching digest plus a coordinated reload of the existing
WebUI process. Do not replace unresolved journals or clear an uncertainty fence to
activate a changed source. Preserve preimages and update only the scoped files;
other concurrent application changes remain owned by their existing tasks.

Receipt validation uses the same bounded five-second cross-machine clock budget
as the runtime validator, while retaining exact correlation, sender, recipient,
ACK and completion checks. Partial results remain visible during uncertainty;
unknown state still holds new checks. The saved request exposes its original
machine scope and issue time in the evidence response. The pane uses source-result
age and the unchanged recent/stale classification, not the time of a later trace,
to describe freshness. Recovery starts with **Trace previous check**. An explicit owner decision may close an unresolved check as described below.

All five registered machine rows fit at desktop and narrow widths. Controls stay
above the list; overflow is confined vertically to the list on unusually short
viewports. Normal display omits backend subjects, raw identifiers, ISO timestamps,
repeated roles and connection narration. Short actionable error/recovery messages
remain visible. Static presentation updates need a cache-version change, not a
service restart. Evidence, authorization and replay holds are unchanged.

## Closing an unresolved check without replay

A batch may survive a helper timeout without per-role intent records. Trace now
returns an individual `unknown_correlation_no_io` observation for each missing
NATS record; a missing NAS report remains unknown. Existing correlated completions
in the same batch stay visible. Missing evidence never becomes success or an
automatic resend.

After a retained trace, the authenticated owner may choose **Close unresolved
check** and confirm that its outcome remains unknown. This uses the same signed
owner, Biggy profile, same-origin provenance and CSRF checks as existing checks.
The explicit `abandon_unknown` POST mode requires the original request ID and a
recovery token bound to the immutable batch and latest reviewed trace. A newer
trace, another owner, a running helper, or an invalid token prevents the decision.

The only new durable layer is an exclusive append-only owner-decision record in
`receipts/owner-decisions`. Original batch, role and trace evidence remains byte
for byte unchanged. The projected state is `abandoned_unknown`, with
`outcome_known:false` and `replay:false`; it is never `completed`. Malformed or
identity-mismatched decision evidence retains a hold. Repeated submissions of the
same decision are idempotent. An unresolved check in another owner session still
holds new checks.

Closing does not dispatch anything. **Check fleet now** requires a separate owner
click and a fresh request UUID. A consumed old UUID can never dispatch again,
even after closing. Reads and SSE reconnects do not create decisions or checks.
The decision remains effective across process reload without deleting journals.

Deployment changes the private helper package digest and therefore needs a scoped
digest update and coordinated existing WebUI service reload; retain the current
journals and preimages. Refresh the NATS asset cache version without changing
canonical CSS. Until that deployment is approved, the running GUI is unchanged.

## Fleet pane disposition control restored · November 23, 2026

The existing pane exposes **Close unresolved check** only for the current owner’s
eligible retained trace and recovery token. It asks for confirmation, preserves
normal **Close**, and labels a closed check’s outcome as unknown. A lost decision
response holds actions until saved-state readback; feed reconnects cannot repeat
the decision or start a check. A new check still requires a separate click.

This release restores static UI against the already installed owner-decision
contract; the helper, private runtime configuration and journals are unchanged.
Static cache invalidation is sufficient and no service restart is required.
