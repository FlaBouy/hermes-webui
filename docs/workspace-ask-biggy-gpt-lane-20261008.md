# Workspace Ask Biggy — GPT primary lane (October 8, 2026)

**Scope:** Hermes WebUI Biggy GUI + governed PA execution path for embedded Workspace discussion  
**Evidence (orchestrator, owner-local only):** `root-final-calendar-activation.json`, `root-resumed-contract-activation.json`, `root-final-closeout.json`  
**Deploy / live GPT / n8n activation:** not performed by this document; Root maintains production activation.

## Disposition

Workspace Ask Biggy uses **native GPT (app-server RPC) as the primary planning lane** for qualified discussion turns.

**Routing errors (fail closed, not fallback permission):**

| Condition | Behavior |
| --- | --- |
| GPT primary **disabled in configuration** | Honest routing error (`gpt_primary_disabled` / equivalent); **not** authorization to run local OSS or legacy fallback as a substitute primary. |
| **Pre-submit** provider unavailable | Transport failure, RPC binary missing, account readiness refused **before** `turn/start` — documented fallback/handoff paths only where explicitly implemented. |
| **Rejected or missing governed plan** | No governed reads execute; session may end in `discussion_requires_review` / `native_governed_plan_missing`. |
| **Post-submit uncertainty** | `delivery_uncertain` and recovery rules; not treated as successful plan execution. |

OSS **heavy inference** (for example local 120B) remains a separate, explicitly gated tier—not a substitute for the native governed-read plan on ordinary Workspace reads.

Root recorded **local GUI verification** (not owner acceptance, not remote tablet/audio): agenda read with native GPT plan, `calendar_window` in America/Chicago, five calendar sources, **formatted agenda text** with local times (audio not verified; no private titles in this doc). Gulf storm map track with NowCast dialog **below the top rail** (layers collapsed, Gulf extent). Hard-reload clean Home; NowCast default; MyRadar launch halted for this slice.

## Routing and contracts

### Native governed-read plan

- Dynamic tool: `biggy_governed_read_plan` (`api/biggy_gpt_governed_plan.py`).
- Validator requires **`calendar_window`** (ISO `time_min` / `time_max`, IANA `timezone`, optional `expression`, ≤31 days) whenever `calendar_read` is in `allowed_read_tools`.
- `structured_intent.kind` is a bounded descriptive string (not a closed enum in the advertised schema).
- Presentation: `api/governed_presentation.py`, bridge: `api/biggy_gpt_governed_bridge.py`, PA adapter: `api/pa_core_gpt_plan_adapter.py`, RPC transport: `api/biggy_gpt_rpc.py`.

### Fresh vs resumed GPT threads (instruction parity)

Persisted threads may retain an **older** dynamic tool schema (`additionalProperties: false` without `calendar_window`) and stale developer text (“call tool once, then `AGENT_TURN` only”).

Without thread reset or unsupported dynamic tool upgrade:

1. **`turn/start` user text** includes `GOVERNED_NATIVE_PLAN_TURN_APPENDIX` on every governed turn (`api/biggy_gpt.py`).
2. **`thread/resume`** sends a **`developerInstructions` override** with the same current contract from `_build_native_thread_start_params`—**no `dynamicTools` on resume** (supported by app-server `ThreadResumeParams`).
3. **Final JSON fallback:** if the bound tool cannot carry `calendar_window`, the model may emit the full valid JSON plan on its own line immediately before `AGENT_TURN`; `extract_native_governed_plan_from_final` validates it (`native_gpt_json_final` provenance).
4. **Rejected tool retry:** validation failure does not record `governed_plan`; a corrected tool call or final JSON is allowed until one successful plan is stored.

### Session-scoped discussion and receipts

- Workspace discussion journal: `api/workspace_discussion.py`, client pending storage: `static/workspace_discussion_storage.js`.
- `workspace_discussion_receipt` terminal **discussion_requires_review** requires `row.state == "failed"` plus `native_governed_plan_missing` (not delivery state alone).
- Messages cache honors native provenance with `governed_pa` execution backend (`static/messages.js`).

### n8n PA Core (approved plan execution)

Active workflow id `cD6uUqpzXQl3n3iU`, version `8aaa1578-1252-400b-8695-17957dce582f` (Root-deployed). Git representation: sanitized export under `jarvis-n8n/workflows/p0/Jarvis-II-PA-Core-POC-gpt-tier.json` (credential IDs and inline auth placeholders redacted; re-bind in n8n UI). Hermes and `biggy-workspace` mirror the same sanitized graph at `tests/fixtures/pa_core_gpt_tier_workflow.json` (SHA256 `18abb6d029945518828ac9cddd88b03ac744945fb59ac0a3535e865ff2923dbd`, 79 nodes) for offline graph tests—no owner-local Codex paths. Graph tests: `tests/test_n8n_pa_core_graph.py`.

Pipeline expectations: `plannerPath: native_gpt_plan` preserved through Governed PA Response; `calendar_window` normalized through calendar-only retrieve path; agenda formatting via `api/core_trip_tools.py` (`format_calendar_agenda_spoken`, `calendar_evidence`).

## Storm glass / Home (same closeout slice)

- Gulf **NowCoast** map dialog below the **top rail**; layers default collapsed; Gulf extent; controls retained (`static/argus-nowcoast-map.js`, `static/biggy-live-dialog.js`, `api/argus_nowcoast_wms.py`).
- Tablet **1024×768** responsive emulation verified and override reset; physical Windows/tablet/audio not verified.

## Related docs

- [Biggy Workspace embed handoff](biggy-workspace-embed-handoff.md)
- [Jarvis II PA Core POC contract](builds/jarvis-ii-pa-core-poc-2026-08-19.md)
- [Project contracts index](CONTRACTS.md)
- `biggy-workspace/docs/workspace-ask-biggy-embed-20261008.md` (embed-side discussion wiring)

## Verification (automated)

Focused pytest (closeout): GPT/discussion/calendar/n8n graph tests pass; `test_storm_glass_routing` static source contracts pass after cache-tag alignment with `index.html` (`messages.js` v11, `biggy_fast_voice_completion.js` v9; brand cache via `BRAND_ASSET_VERSION`, not a manual `biggy-brand` query in `index.html`). `test_live_nhc_current_storms_reachable` is an optional live external NHC HTTP check and may fail offline—classify by runtime result, not as a static source test.

## Boundaries

- **Hermes** product workers are out of scope for this lane.
- **Chief** is not part of this lane; pre-existing Chief source may be checkpointed separately in `biggy-workspace` without activation claims.
- Do not commit secrets, provider tokens, owner calendar payloads, or orchestrator screenshots.
- Owner acceptance and production deploy state are **not** inferred from this file.
