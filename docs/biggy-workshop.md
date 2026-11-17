# Biggy 3D Workshop — isolated candidate

The default-off Workshop adds one button immediately beneath Open content toolbox in the existing Workspace Comms Content group. It docks in the existing central-surface geometry while preserving the original Workspace iframe and Content dialog. Closing restores that same frame. The implementation is Python plus vanilla JavaScript; no build step or new production package manager is required.

## Scope

Two deterministic six-part fixtures (machine in mm; 6 × 4 m floor plan), ordered assembly steps, orbit/pan/zoom, isometric/top/front views, material colors, labels, explode/reassemble, wireframe/solid, roof cutaway, save/reopen, PNG/build/STL exports and scoped export cleanup. Only axis-aligned boxes are supported. This is concept geometry, not CAD or manufacturing qualification. Narration/capture/voice routing is not added; existing chat and voice are untouched.

Three.js 0.186.0 and OrbitControls are vendored locally under MIT. The only addon modification changes its bare Three import to the pinned relative file. See static/workshop/vendor/manifest.json and LICENSE. Jarvis supplied the implementation concept/reference; no Jarvis installer, provider/voice code, global listeners, arbitrary generated JavaScript, fonts, models or images were transplanted. Rick's supplied modification permission is recorded; no third-party rights are inferred from that permission.

## Configuration and release

BIGGY_WORKSHOP_ENABLED defaults off; value 1 enables routes and the menu capability. BIGGY_WORKSHOP_ORIGIN defaults http://127.0.0.1:8790 and must match the installed authenticated origin exactly. BIGGY_WORKSHOP_BIND_PORT defaults 8790. Use existing Biggy signed owner authentication; do not provision a new account or copy secrets. The gateway derives owner/profile/session, requires exact origin and CSRF on writes and denies anonymous or renderer-origin requests. No owner-screen use is authorized by this candidate.

BIGGY_WORKSHOP_LOCAL_MODEL is absent by default. A configured model is queried only at fixed http://127.0.0.1:1234 and must already be loaded before each request. The narrow measured model is qwen/qwen3.5-35b-a3b. There are no keys, proxy discovery, remote model endpoints, redirects, retries, repair calls or cloud fallbacks. Subscription, vision and optional media remain disabled. Merely supplying a model name does not establish quality for it.

## Ownership and persistence

Records are under the configured WebUI STATE_DIR/workshop, mode 0700 directory/0600 atomic files. A fresh server-issued view lease replaces the prior owner's view lease; closure and owner/profile/session changes invalidate the view. Mutation checks and lease rotation are serialized. Saved scenes may explicitly reopen under the same owner/profile with a new lease and incremented revision. Other owner/profile reads and downloads are denied. Server session identity comes from the signed cookie; conversation/profile changes additionally dispose the client view. No renderer message independently persists data, starts inference or exports an artifact.

Saves use fsync plus atomic replace. Interrupted generation is recorded as interrupted on restart and is never resubmitted. A transport cancellation without model-side acknowledgment is reported interrupted, not cancelled. Local model computation may continue after its transport ends; no server-side cancellation guarantee is claimed. Closing still revokes mutation authority and discards late output. No background continuation option is offered.

Limits: 64 parts, 768 triangles for supported boxes (8192 hard advertised ceiling), no textures/images in scenes, 64 KiB scene JSON, 100 KiB scene message, PNG 2 MiB and 2,097,152 pixels, 1600 × 1000 renderer pixels, 40 records per owner, 12 retained export files per record and 48 export audit entries, 64 MiB persisted storage (atomic temporary replacement can briefly add one record), one active generation per owner/two globally/no queue, 1800 output tokens and 90-second transport deadline. Export cleanup removes bytes while retaining manifests and source builds. Reaching the record/audit cap requires a separately reviewed retention action; no silent history deletion is implemented.

## Renderer boundary

The frame has allow-scripts only and an opaque origin; its enforced CSP denies connections, remote code/images, workers, forms, objects, nested frames and eval. CORS wildcard is restricted to public immutable renderer assets so opaque-origin ES modules can load; no gateway CORS is granted. A dedicated MessageChannel and generation/job/revision/operation/sequence checks settle only host-held pending operations. There is no string-to-code path and no generated URL surface.

The tests demonstrate no external requests from the supported declarative workflow and deny tested hostile channels. This is not a general OS network sandbox or proof that arbitrary JavaScript can be safely run. Infinite-loop/allocation execution trials are not run because that execution feature is absent. Saved scenes are revalidated against schema/dependency version. Missing WebGL shows an explicit unavailable state; loss has a reset path.

## Exports

Authenticated fixed-ID download URLs; non-overwriting random artifact IDs; scene revision/dependency/hash manifest. STL is generated from canonical scene positions, unaffected by explode/roof/view state. Metres convert to millimetres, factor1000; mm factor1. Finite/nondegenerate box triangles and fixture reimport bounds are verified. Individual boxes are closed; assembly manifoldness, intersections, tolerances, wall thickness and printing are not qualified. Snapshot validation checks PNG signature/header/dimensions/size; it does not claim general image-decoder sanitization. No printer/slicer interface exists.

## Verification and limitations

See the task report and evidence. Backend tests use standalone unittest to avoid starting repository integration fixtures or importing production state. Actual candidate server.Handler, real signed authentication and a task-owned Workspace backend passed full HTTP checks (including absent-CSRF and null-origin rejection), actual menu/open/fixture/dock/close, and original iframe/Content dialog preservation. A fresh profile cookie and selected model remained unchanged; no existing conversation or active voice was present in the disposable profile. The server main/background services were intentionally not started. Full operational chat/voice regression and owner-screen acceptance remain unrun. Extracted-function synthetic-shell tests supplement this full-shell evidence. A stale in-flight poll after cancellation/reopen cannot replace the newer selected job or restart old polling. Three local requests were made: successful generation, rejected full-scene edit, successful explicit single-part edit. The failed operation is preserved.

## Rollback

Keep the feature flag off until exact review. On an authorized release, disabling the flag hides capabilities and blocks routes; close active views and reconcile jobs before a service action. Preserve Workshop records/artifacts. Restore only the four common-file preimages and remove only the declared new Workshop files when their postimages still match the reviewed manifest. Never reset the dirty repository or replay journal migration. Exact pre/post hashes and an isolated forward/reverse patch rehearsal accompany the package.
