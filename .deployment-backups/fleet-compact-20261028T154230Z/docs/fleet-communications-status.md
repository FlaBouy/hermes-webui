# Fleet communications status

The existing Biggy Settings **NATS status** panel lists the machines in the
existing fleet machine registry (`api.biggy_fleet._REGISTRY_ROOT/machines.json`).
Opening it reads retained evidence. **Refresh status** performs one bounded batch
of read-only checks; it does not dispatch an agent or start background probes.
The existing HTTP/NATS selection and `/api/biggy/fleet-nats/` routes remain unchanged.

HAL, Smedley, TD and Prometheus use their existing commissioned FleetComms
`get_system_status` workers. Success requires correlated ACKNOWLEDGED and
COMPLETED receipts from the expected worker, addressed to Smedley, within the
original request window. The panel shows both receipt times, correlation, terminal
receipt identity and failure details. An ACK alone is not success. Only a recent
existing worker heartbeat permits a new probe; an offline machine is not sent a
queued check that might execute after it returns. Prometheus is a laptop, so its
absence is reported per machine rather than classified as a fleet-wide outage.

PLATO is a TrueNAS storage/service host. It uses the existing key-authenticated
SSH reporting connection to read hostname, pool health and running container
status. It is not required to host a NATS worker. A port opening or HTTP 200 cannot
satisfy this report. The panel shows pool/service counts and unhealthy status;
the exact bounded report stays in the helper's transport evidence journal.
SSH runs noninteractively with strict existing host-key checking; no new access
or trust is provisioned.

Other registry entries remain visible as uncommissioned/unsupported until a
separately approved existing transport is inventoried. Registry availability and
identity errors hold new checks rather than falling back to a fabricated fleet.

Each new batch freezes its own correlations. A lost/uncertain result holds new
checks and offers **Check existing request**. Trace retrieves the original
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
machine scope and issue time. The panel distinguishes last-result source time
from evidence-read time and calls the recovery action **Trace previous check**.
