# Core local reflex and Biggy interaction monitoring — 2026-09-23

Deployed to Biggy at 127.0.0.1:8790. Rick confirmed the named task on HAL's physical glass and authorized this scoped direct implementation. No worker was dispatched.

## Behavior

The existing validated Core request submits an optional, bounded local classification. It is observe-only: it does not choose routes, invoke tools, or own conversation state. A collapsed disclosure stays attached to the originating session and correlation. The warm Qwen3.5-35B-A3B model is checked for availability; one slot, no queue, cooldown, bounded input/output and deadlines constrain the observer. Busy/unavailable/invalid results are skipped or reported without blocking Core. Existing auth and policy gates remain in force.

The upper-left monitor reports browser prompt-to-return time, Core webhook time, planner decision time and reported model. Advisory classification latency is separate. Fast local replies explicitly show Core bypass. Unknown measurements remain blank rather than inferred. Session and request identities prevent late results from replacing the current measurement. Pedal measurements are approximate: they begin when the browser observes processing and exclude preceding capture/transcription. Physical pedal acceptance remains untested.

Travel cards close the RAG overview and graph. Old asynchronous completion polls no longer reselect a session after the operator switches. The existing destination path also now reads its validated input from the common executed decision node, fixing a reference to a calendar-only node on non-calendar requests.

Rick's follow-up: monitor width and horizontal alignment follow the rendered dialog box; resize events update the geometry.

## Verification

Eight synthetic classification cases returned the expected bounded schema with no reasoning output. The release test groups passed 239 tests; the overall release gate was not wholly clean because its changed-line lint step flags 18 pre-existing baseline issues. Three older promotion tests attempted to replay already-applied historical patches; their current-file behavioral assertions passed separately. A subsequent focused pass passed 54 tests with one obsolete promotion test deselected. The final observer/monitor suite passed 16 tests. JavaScript syntax checks passed.

Live travel request: browser round trip 7.07 s; Core 3.187 s; decision 212 ms, deterministic; advisory classification 2.324 s, Qwen3.5-35B-A3B. Travel map rendered and RAG toggle was off. Live local conversation returned with the actual Qwen model and Core bypass. Fresh dialogue contained only the latest prompt and reply. The presentation recording showed the reported stale text and simultaneous travel/RAG symptoms at approximately 5:40 and 5:55.

## Deployment and rollback

Only Biggy's ai.biggy.webui service was restarted, after checking no active requests. The existing n8n PA Core workflow cD6uUqpzXQl3n3iU was modified in place; no new workflow or model configuration was created. Original files and workflow are preserved under /Users/rick/hermes-webui/backups/core-local-reflex-20260923/.

To roll back, first verify no subsequent owner changes and no active requests. Restore the original api/routes.py, api/argus_route.py, static/messages.js, static/biggy-brand.js and workflows/jarvis-ii-pa-core-poc.json from that backup. Restore core-live.json's name/nodes/connections/settings through the existing authenticated workflow deployment helper. Remove only the three task-added runtime files api/core_reflex.py, static/core-reflex.js and static/core-monitor.js. Restart only ai.biggy.webui and verify health and a normal request. Do not restore the entire repository or overwrite unrelated work.

The advisory cache is process-local with a short TTL; a reload resets browser timing and a service restart clears diagnostic cache. Idle detection is a preflight snapshot, not a fleetwide reservation. Owner acceptance is separate from technical verification.

Owner layout follow-up: overlay moved to an 8 px top/left inset when room permits beside the top rail. On narrow windows it sits 4 px below the rail to avoid covering controls. Dialog-width tracking is retained.

## Pedal/travel regression correction

Owner run 20260923T053203Z took about 52 seconds. Execution 876 crashed in Build Destination Research after the calendar branch; an overlong destination included the internal wrapper and date instructions. Corrected destination parsing to use the owner request and stop before later sentences; inclusive spoken October the 1st through the 5th resolves October 1 to exclusive October 6. Both destination validators read the common true destination branch explicitly. Pedal monitoring now requires a fresh user and matching final correlation, excluding baseline messages and pending ACKs. Live pedal boundary has a start-time floor so empty browser history cannot reintroduce older server messages. Display removes the internal Owner request wrapper.

Live calendar+travel check returned in 7.09 s (Core 6.37 s, deterministic decision 47 ms), complete route/travel summary and 4 calendar events. Observer was unavailable on this run, correctly reported and nonblocking. 65 existing focused checks plus one recorded-request workflow test passed. Physical pedal acceptance remains unverified. No service restart or session deletion. Before-change workflow: work/core-before-regression-fix.json in the current Codex workspace.

## Async pedal appendix and monitor alignment correction

The 05:49 Yellowstone turn persisted an augmented library prompt because the pedal now posts explicit Argus handoffs to /api/chat/start, which ignored display_message. The async endpoint now validates that field and uses the raw owner utterance for explicit Argus routing/persistence. Existing UI prompts hide library appendices without rewriting history. The fast route now recognizes asked/asking Argus consistently with the specialist detector. Read-only calendar conflict checks are clarified in the observer prompt; Core rules are labelled rules (no model). Overlay and dialog horizontal bounds now both start at 8 px and share the rendered dialog width.

Exact augmented-payload replay: only the 152-character utterance persisted; Core completed 8.081 s, decision 33 ms, Qwen observer 1.273 s observed. Final browser check: round trip 7.27 s, Core 5.69 s, decision 40 ms rules, Observe 1.04 s Qwen3.5-35B-A3B observed. No library excerpts in current dialogs. Both box edges measured left 8/right 383 px. 19 focused tests passed; broader sync test file had two outdated mocks rejecting unchanged system_context argument (not reported as a clean broad suite). Two idle-only Biggy restarts; no pedal restart or history deletion. Physical pedal still requires owner acceptance.

## Round-trip optimization — 2026-09-23

Owner requested optimization, more overlay detail, and investigation of a delayed quick acknowledgement. Same owner-confirmed Core local reflex card; direct scoped implementation continues. Calendar evidence now discovers sources once and reads each enabled calendar once, retaining the existing 30-second cache policy. For mapped trips, calendar retrieval overlaps travel retrieval in the authenticated adapter; a deferred calendar branch still runs when destination/travel cannot proceed. Previously verified destination coordinates are validated and reused. Calendar failure preserves travel results and remains unavailable rather than falsely clear.

Overlay adds calendar, destination and travel timings, browser-observed first reply, and approximate time outside Core. Tool times overlap and must not be added. First reply is data received/observed by the browser, not audible playback. Pedal timing still excludes capture/transcription and processing before the tab observes the turn. Missing data stays a dash. Core deterministic routing correctly says rules (no model); Observe shows its actual model/status.

Same-request API harness: before 9.233 s overall / 8.401 s Core / 422 ms first API reply; after 7.210 s / 6.120 s / 462 ms. This is a single paired sample (~22% elapsed reduction), not a latency benchmark. Browser check separately returned in 9.50 s, Core 7.43 s, decision 44 ms, Observe 1.20 s using Qwen3.5-35B-A3B. Calendar 2.76 s, destination 643 ms, travel 1.29 s, first reply seen 798 ms, outside Core 2.07 s. Complete current prompt, map, category summary and four calendar events. Overlay/dialog horizontal bounds both 8–383 px. Observe remains advisory, not a routing authority.

Quick acknowledgement finding: the pedal searches local RAG before posting dated travel prompts, while suppressing local filler for explicit Argus handoffs. Backend already routes the clean utterance and owns evidence. Applied the two-line scripts/patches/pedal-core-handoff-rag.patch to /Users/rick/jarvis-pedal/jarvis-webui-voice-pedal.py so explicit Biggy handoffs bypass that redundant search. Four extracted-function cases pass: Biggy travel/calendar skips, ordinary technical grounding and Smedley grounding remain. Pedal was restarted only after idle status and no active Biggy runs/streams; liveness returned. Physical pedal and first-audio latency still require owner testing; no claimed measured audio improvement.

Validation: 46 focused tests passed, including a concurrency barrier, verified-coordinate validation/reuse, single calendar discovery/read, six calendar/travel outcome combinations, workflow syntax/wiring, and correlation-bound overlay behavior. Live workflow cD6uUqpzXQl3n3iU updated in place. One idle-only Biggy restart and one idle-only pedal restart. No global model changes, pushes, history deletion or unrelated file staging.

Rollback for this pass: private preimages are in the current Codex workspace work/latency-before; workflow preimage work/latency-workflow-before.json. After checking drift and idle state, restore only this pass's scoped files and the existing workflow name/nodes/connections/settings; remove task-added api/core_trip_tools.py if restoring the previous routes. Reverse the two-line pedal patch or restore its matching preimage, then restart only the affected idle services. Do not overwrite unrelated live brand/Vision/phone work. This supersedes earlier performance figures, not the earlier baseline rollback record. Owner physical acceptance remains pending.
