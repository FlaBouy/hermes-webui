---
name: armory-worker-command
description: Prepare a scoped worker assignment for Chief review using existing task identity and observed worker state. Does not dispatch workers.
---

Read `Armory.fleet`, `Armory.supervise`, and `Armory.route` under host-supplied grants. Route results describe configured paths, not verified availability. Heartbeat observation does not establish a running Hermes assignment or physical card visibility.

Build a `worker-command` proposal naming actual worker/thread, host, objective, limits, evidence, expected revision, stop conditions and next reviewer. Preserve one-worker/one-card governance; report unresolved physical display gates. Armory never activates, publishes or dispatches a worker. Existing lifecycle and bridge owners alone implement execution after their guards.

On uncertain request IDs, trace existing receipts through the supported source; never propose retry, reassignment or a new submission. Do not treat a supervisor timeout as worker failure or cancellation.

## Installed production interface

Version: 0.1 production wiring, October 25, 2026. The existing authenticated Biggy app exposes Tools Armory → Chief Coordinator. Its owner HTTP API is `/api/biggy/coordinator-armory/`. Use that existing owner session for approved observations and review records; it does not authorize dispatch or source transitions. This is a supplementary inspection surface, not a replacement for the established PTT dispatch interface. The Python method names above describe the server implementation; never invent a tool registration or transport. Preserve unknown sources and uncertain request IDs.
