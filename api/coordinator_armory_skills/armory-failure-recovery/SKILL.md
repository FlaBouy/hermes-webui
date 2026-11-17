---
name: armory-failure-recovery
description: Triage stale observations, failed verification and uncertain submissions into a preserved incident and recovery recommendation.
---

Use `Armory.supervise`, `Armory.incident`, and receipt verification. Distinguish stale data, missing access, failed execution and uncertain outcome. Record exact task/request IDs, source timestamps, evidence, impact, containment recommendation and next action.

Preserve unknown submissions; reconcile their existing IDs without resend or new dispatch. Failure does not grant restart, repair, credential, transport or permission changes. Do not clear journals or reopen pending slots to pass a test.

Create a `recovery` proposal only when uncertainty has been resolved and the canonical revision still matches. Armory's refusal is a blocker to report, not an invitation to bypass the lifecycle owner.

## Installed production interface

Version: 0.1 production wiring, October 25, 2026. The existing authenticated Biggy app exposes Tools Armory → Chief Coordinator. Its owner HTTP API is `/api/biggy/coordinator-armory/`. Use that existing owner session for approved observations and review records; it does not authorize dispatch or source transitions. This is a supplementary inspection surface, not a replacement for the established PTT dispatch interface. The Python method names above describe the server implementation; never invent a tool registration or transport. Preserve unknown sources and uncertain request IDs.
