# Argus RAG reliability and autopsy runbook

## Operational contract

Biggy and Smedley share one evidence plane:

- Smedley direct retrieval: `http://127.0.0.1:5004/rag/retrieve`
- Argus bounded resolver: `http://127.0.0.1:5014/resolve`
- Argus PA workflow: `cD6uUqpzXQl3n3iU` on local n8n `:5680`
- Biggy adapter: `api.argus_route.try_argus_pa_core`

Clear map, travel, calendar, weather, mail, research, manual, schematic, and
part-number requests use the deterministic n8n fast lane. Ambiguous requests
may still use the local 120B planner. Both lanes converge on the same policy,
evidence, card, and terminal-response nodes.

Successful n8n executions are retained for correlation autopsy. An empty
webhook body is never blindly replayed: Biggy recovers the already-completed
terminal result by correlation ID or takes the governed transport fallback.

## Project Review DXF / verified OCR

Bounded callable MCP tools `project_review_extract_capabilities` and
`project_review_extract` (`scripts/smedley_project_review_mcp.py`):

- **Live:** Turing registered `smedley_project_review` in Smedley
  `config.yaml` (repo `.venv` + Biggy `HERMES_WEBUI_STATE_DIR`); Biggy WebUI
  restarted (`:8790` `/health` ok). Hermes-agent venv has the 11 pinned deps
  (`pip check` clean per main).
- HTTP aliases still require auth (unauthenticated → 401).
- External producer/watch patches remain **staged only** — automatic DXF
  watcher ingestion is not claimed.
- docs: `docs/smedley-dxf-verified-ocr.md` (`12-1-0104.pdf` is **TEST ONLY**;
  leave in place; table `structure_unverified` ≠ engineering-verified)
- activation note: `runtime/argus-rag/staging/HERMES_WORKER_PROJECT_REVIEW_ACTIVATION.md`

Table structure uses OpenCV gutter-split for side-by-side ruled tables; uncertain
geometry is `structure_unverified` and must not be treated as verified cells.
Blank-blank OCR matches are reported separately from nonblank agreements.
Default PDF OCR also triggers on sparse native text plus significant image
coverage (P&ID-like), without requiring `producer_mode`/`force`. Orientation is
chosen by Tesseract readable-token coverage × confidence over 0/90/180/270 CW
(no content-cue lexicon; uncertainty margin; per-probe timeout). Parsers open an
immutable hashed `source_snapshot/` under the evidence root (exclusive names;
library original unchanged).

Project Review dialog follow-through (`smedley-review-followthrough-20260902`):
shared `plan_project_review_turn` contract — default dialogue/clarify; governed
only on an explicit *current* execute/continuation clause (not mentioned,
negated, hypothetical, or future-dependent verbs). Fast failure is retryable
and must not escalate into heavy extraction. Question marks alone never select
governed. Concurrency ownership before both lanes. Distinguish ROUTING
SIMULATION tests from ACTUAL `start_session_turn`→MCP capabilities tool-loop
checks in `docs/smedley-review-followthrough.md`.

Runaway / missing progress (`smedley-review-runaway-20260902`): canonical RAG
precedence, sample-only fixture exclusion, status-vs-action reporting, compact
agent context without mutating saved history, live interim progress in the
review dialog, and stalled recoverable terminal — see
`docs/smedley-review-runaway-repair.md`.

Readiness fails closed for producer modes `full_ocr`, `mixed_selective_ocr`, and
`sidecar` until `ocr_verification_state` is independently cross-checked or
human-verified. Producer deploy artifacts remain staged only.

## Destination PA contract

A travel destination is active short-term context, not a one-turn string. On
the first destination request Argus resolves the route and prepares
destination-local lodging, meals, entertainment, and fuel cards. A follow-up
such as “What will the weather be there?” inherits that resolved destination
and ZIP without asking the operator to repeat it.

Forecast questions use the National Weather Service destination forecast and
open the Weather card automatically. MyRadar remains a current-radar action;
it is not treated as a long-range forecast source. A weather-only follow-up
must not rebuild the map or re-run unrelated travel categories.

The Biggy SYNC controls load their baseline and saved values from the local
operator-settings service. Gain and lead changes are also mirrored in browser
storage for immediate use, but browser storage is no longer the sole copy.

## Runtime isolation

Executable RAG Python is local:

- tracked runtime: `runtime/argus-rag/`
- Smedley API entry point: `/Users/rick/bin/smedley-rag-api.py`
- Argus core entry point: `scripts/jarvis_ii_rag_core_service.py`

The corpus may remain on shared storage, but no long-lived Python service or
imported module may execute directly from a removable/network mount. This is
the guard against the macOS SIGBUS crashes caused by force-unmounted mapped
Python pages.

## Galaxy Filter navigation

The top-rail Filter is a complete indexed-corpus navigator, not a fixed-depth
folder picker. Clicking a folder row expands that folder and focuses its Galaxy
subtree in the same action. Clicking a document row focuses the exact indexed
document and its ancestor route. The separate arrow on a document row opens
the source without changing this selection contract. HOME restores the full
Galaxy. Only ledger-known indexed paths are exposed; the Filter never walks the
NAS or advertises unindexed files.

## Release gates

Run the independent black-box gate:

```bash
.venv/bin/python evaluations/argus-rag/blackbox.py --repeat 5 --live-pa --json
```

It verifies repeated health, Smedley direct retrieval, Argus manual retrieval,
the live PA map contract, destination-ZIP forecast inheritance, rejection of
unrelated tool reruns, and the Biggy-to-Argus adapter including spoken text.

Run the third-party semantic contract gate:

```bash
PROMPTFOO_DISABLE_TELEMETRY=1 \
GPT_BIGGY_PROPOSE_TOKEN="$(< /Users/rick/.jarvis-ptt/gpt-biggy-propose-token)" \
npx promptfoo@0.122.2 eval -c evaluations/argus-rag/promptfooconfig.yaml --no-cache
```

Deploy the canonical PA workflow only after its graph tests pass:

```bash
.venv/bin/python scripts/deploy_argus_pa_workflow.py
.venv/bin/python scripts/deploy_argus_pa_workflow.py --apply
```

The deployer pins the live workflow identity, refuses a mismatched graph, does
not accept a credential on the command line, and verifies that deployment did
not change activation.

## Correlation autopsy

Every Biggy/Argus handoff emits redacted JSONL events under:

`~/.argus-v1/observability/flight-recorder/`

Phoenix runs locally at `http://127.0.0.1:6006`. The independent exporter is a
LaunchAgent named `ai.argus.observability`; tracing failure cannot block Biggy,
Smedley, n8n, or RAG.

For a saved n8n execution:

```bash
.venv/bin/python scripts/argus_n8n_autopsy.py --correlation-id CORRELATION_ID
```

The report identifies the planner lane, total node time, and slowest nodes
without printing request bodies, tokens, or retrieved document text.

## 2026-08-28 accepted measurements

- Previous map baseline: 74.46 seconds; 70.69 seconds in `Local 120B Plan`.
- Deterministic direct PA map: 3.28 seconds.
- Biggy-to-Argus adapter map: 3.22 seconds with spoken response.
- Smedley direct retrieval: 89 milliseconds.
- Argus verified-manual resolver: 79 milliseconds.
- Repeated black-box suite: 14/14 passed.
- Promptfoo semantic suite: 2/2 passed.
- Focused Python suite: 198 passed.

## 2026-08-28 destination follow-up checkpoint

- Biggy base speech output: 0.30 to 0.42 (+40%).
- Recovered SYNC baseline: 110% gain and +80 ms lead.
- SYNC settings persist under `~/.config/argus/biggy-operator-settings.json`.
- Destination forecast: National Weather Service, inherited stadium ZIP,
  automatic Weather card, and no unrelated map rebuild.
- Destination recommendations: lodging, meals, entertainment, and fuel all
  search around the resolved destination.
- Focused destination/SYNC test suite: 64/64 passed.
- Live black-box suite: 12/12 passed, including direct PA and Biggy adapter
  destination-weather cases.

The physical glass remains the final UI authority, but glass is no longer the
only diagnostic source: every accepted turn must now be explainable by its
correlation trace and repeatable release gate.

## Ingest monitor action and persistence contract

The global Library radar and the watcher's bounded event feed have separate
coverage. An empty watcher response does not clear global Library exceptions.
Deferred and parked sources keep their quality warnings; zero active attention
with saved exceptions is not an all-clear. Retained processing records are not
evidence of a currently running ingestion job.

Biggy and Smedley exception buttons inspect the current exact source before
offering actions. Deferral/restore uses the source hash, saved revision and
idempotent operation ID. Re-ingestion is acknowledged only after its saved job
receipt is read back; QUEUED is distinct from successfully indexed. Reopening
a queued, running or uncertain source must not offer another retry. Existing
owner holds remain controlled by their original review workflow.

For regression verification, use isolated files and SQLite state: save and
reopen a deferral, refresh the page, restore it, compare a sibling with the same
basename, inspect a protected hold, and reconcile an accepted retry without
launching production ingestion. Verify installed and served static hashes as
well as the rendered controls. Existing open owner tabs may retain their loaded
script until the owner next reloads; deployment must not force that reload.


### Writer identity across clock corrections

On macOS, writer ownership uses `kern.bootsessionuuid`, canonical UTC process
start time, host and PID. `kern.boottime` is a wall-clock projection and may
change its fractional timestamp after clock correction without a reboot.
Legacy wall-clock boot values remain readable but cannot independently prove
a reboot. A missing process, a different canonical start time, a different
comparable boot-session UUID, or lease expiry still permits reconciliation.
Unknown identities do not revoke a live lease. Recovery retains failed receipts
and old index generations; resubmission follows an exact terminal-job readback.


### Native image placement and visible source strokes

Multiple reviewed raster assets are bound to each actual PDF image draw through
its transformation matrix and an independently matched PDFium placement. Every
image must have an exact reviewed pixel identity. Unknown images, forms or
ambiguous/unmatched placements retain the raster exception. Resource order is
never used to assign image identities to page locations.

Horizontal-stroke checks distinguish actual drawn segments from gaps between
subpaths. A geometric crossing remains unresolved unless a separate in-memory
render proves that removing all candidate paths together has zero RGB-pixel
effect in the affected text region at both 144 and 288 dpi, with visible ink
present. Removing all paths together prevents duplicated revision strokes from
masking one another. Rotated/cropped/oversized or otherwise unproven cases retain
the warning. Source PDFs are never written by this check. Region comparison
hashes and suppressed/retained counts are recorded in the page manifest.

These checks do not infer custom glyph meanings, fill blank form values, alter
access tables, remove visible revision marks, or waive other page exceptions.
Only a complete source/hash-bound verified manifest may enter generation
activation; normal retrieval still needs exact-source/generation readback.


### Rotated native pages and literal option shading

A quarter-turn page is eligible only when every native word agrees with the
independent PDFium glyph region after the explicit page-rotation transform, all
normalized glyphs are conserved, and the crop origin is supported. Rotation
never skips the source-stroke check. Visible/unknown strokes and all unrelated
raster, glyph, annotation and geometry exceptions still require resolution.

Exact opaque gray rectangles may contribute literal labels naming the visible
source words they contain. Geometry must match an axis-aligned closed rectangle
and rendered ink must be visible. The labels describe shading, without inferring
a default, selected value or current setting. They are appended after hash-bound
review replay so existing native-text/item preimages and reviewed edits remain
unchanged. Other colors, opacity, shapes or unreadable content are not guessed.


### Source-opted unique native glyph assignment

`native_glyph_assignment: true` enables an additional geometry repair only for
the exact selected source/hash. The default extraction path is unchanged. A
repair requires a unique complete cover: every independently extracted normalized
PDFium glyph is assigned to exactly one native word, with no leftover or reused
glyphs. Local word regions are preferred; short single-word fallback candidates
must form a coherent glyph sequence. Ambiguous alternatives, incomplete coverage,
unsupported geometry and resource bounds retain the original exception.

A successful page records its assignment digest and glyph/word counts. The
source PDF is untouched. Native page-review preimages on other sources remain
on the original extraction path. Overprinted or overlapping content that cannot
be uniquely assigned still requires source-render-bound review and preserves its
original native evidence when corrected.
