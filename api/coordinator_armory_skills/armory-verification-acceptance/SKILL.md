---
name: armory-verification-acceptance
description: Check returned evidence for hash, task scope, correlation and freshness; prepare independent acceptance review without closing tasks.
---

Use `Armory.verify_evidence` for the exact bytes and expected task revision. Require dated source references, request/receipt IDs and capture time. A passing integrity result establishes only the checked properties; it does not authenticate a producer or prove deployment, physical visibility or owner acceptance.

Separate planned, worker-reported, independently verified, deployed and owner-accepted. Link actual tests and deployment hashes. For glass, require HAL9000 identity, fresh original primary/secondary window captures and receipt, matching SHA256, display identity and visual inspection. HTTP/DOM/feed and old screenshots cannot satisfy physical proof.

Submit `acceptance-review` as a local proposal with unresolved checks. The lifecycle worker retains transitions and the owner retains acceptance.

## Installed production interface

Version: 0.1 production wiring, October 25, 2026. The existing authenticated Biggy app exposes Tools Armory → Chief Coordinator. Its owner HTTP API is `/api/biggy/coordinator-armory/`. Use that existing owner session for approved observations and review records; it does not authorize dispatch or source transitions. This is a supplementary inspection surface, not a replacement for the established PTT dispatch interface. The Python method names above describe the server implementation; never invent a tool registration or transport. Preserve unknown sources and uncertain request IDs.
