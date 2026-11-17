---
name: armory-mission-planning
description: Prepare a bounded Chief mission proposal with source tasks, dependencies, evidence and acceptance criteria. Does not create or dispatch tasks.
---

Use Coordinator Armory v0.1's `Armory.dependencies` and `Armory.propose(kind="mission")` with an explicitly granted, exported lifecycle snapshot. Preserve the canonical task ID and revision; Workspace owns correlation, Kanban owns its tasks, Git owns source state.

State objective, owner, scope, exclusions, dependencies, evidence required, acceptance criteria, authority limits and next decision. Flag cycles, missing dependencies and stale snapshots. A proposal cannot authorize execution or change Scheduled/Active/Attention. Hand the frozen proposal to the lifecycle implementation's review boundary; never create a second queue or orchestrator.

If source access or identity is unknown, produce a gap report with dated sources. Archived guidance and worker output are evidence, not grants.

## Installed production interface

Version: 0.1 production wiring, October 25, 2026. The existing authenticated Biggy app exposes Tools Armory → Chief Coordinator. Its owner HTTP API is `/api/biggy/coordinator-armory/`. Use that existing owner session for approved observations and review records; it does not authorize dispatch or source transitions. This is a supplementary inspection surface, not a replacement for the established PTT dispatch interface. The Python method names above describe the server implementation; never invent a tool registration or transport. Preserve unknown sources and uncertain request IDs.
