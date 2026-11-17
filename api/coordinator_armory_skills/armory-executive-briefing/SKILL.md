---
name: armory-executive-briefing
description: Prepare a concise Chief operational brief from source-linked observations with freshness, blockers and owner decisions.
---

Use `Armory.brief` and explicit source observations. State actual observed tasks, stale/unknown coverage, uncertain communications, dependencies, incidents, verified completions and next decisions. Attribute facts to source owners; label interpretations and recommendations.

Lead with what needs the owner's attention. Do not turn missing data into a zero count or healthy status. Preserve Scheduled until the actual owner visibility gate; Attention is an active task's real blocker, not a generic waiting-for-permission label.

Deliver a review draft locally. Sending, notifications, scheduling, source updates and accepting a release remain separate governed actions. Include evidence links and material limitations without copying raw private content into the brief.

## Installed production interface

Version: 0.1 production wiring, October 25, 2026. The existing authenticated Biggy app exposes Tools Armory → Chief Coordinator. Its owner HTTP API is `/api/biggy/coordinator-armory/`. Use that existing owner session for approved observations and review records; it does not authorize dispatch or source transitions. This is a supplementary inspection surface, not a replacement for the established PTT dispatch interface. The Python method names above describe the server implementation; never invent a tool registration or transport. Preserve unknown sources and uncertain request IDs.
