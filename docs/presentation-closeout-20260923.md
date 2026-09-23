# Presentation closeout and Cursor handoff — 2026-09-23

Task: core-local-reflex-20260923. Host: Smedley. Time zone: America/Chicago.

## Owner acceptance

Rick reported: “Finally, a good pass. RAG pull was quick, amazingly so.” The presentation has been sent. Treat this as owner-reported acceptance of the presentation flow. It is separate from the software-driven checks below; do not claim an independently measured physical pedal latency.

## Accepted behavior

- Right pedal stops story speech. Home then creates a fresh conversation and binds the next pedal request to it.
- Home clears cards, dialogs, document state, draft attachments and the current timing display. Previous conversations remain in history.
- Late story/completion responses cannot restore the dismissed turn or overwrite a newly selected session.
- RAG requests are answered by the specialist named in the prompt, Argus or Smedley. Verified documents are displayed with retrieval progress and highlighted RAG paths.
- The spoken request was “Have Argus pull me a wiring schematic.” “Argus pulled me” was a transcription error. Routing now handles both forms; transcription itself was not changed.
- Stories retain full output and cancellable incremental speech. Playback timing persistence no longer deadlocks session access.
- Travel/calendar work overlaps; the overlay reports available Core, decision, observation, tool and voice stages. Missing stages are labeled rather than invented.

## Verification and boundaries

The final Home/UI/routing suite passed 95 checks. The preceding document-routing suite passed 134 checks. The story timing deadlock was reproduced with real persistence and verified corrected. These are focused suites, not a claim that the complete repository suite is clean.

The software-driven interruption test streamed a story, called the speech-stop endpoint after its first segment, clicked Home in Chrome, delivered the old completion, and verified the page stayed clear. The next request used the pedal wrapper, active-session lookup and completion interface without typed submission. Chrome visibly rendered the 1756-IA16 AC-input schematic on PDF page 97. Request duration was 8.638 seconds; the synthetic heartbeat overlay is not a physical end-to-end benchmark.

Final accepted implementation commits: source `07a4799`, runtime `f8c15f70`. Prior fixes are preserved in their existing commits. Source versions the pedal patches under `scripts/patches/` and story player under `runtime/pedal/`; the live `/Users/rick/jarvis-pedal` directory is not a Git repository.

## Repository and deployment boundaries

Authoritative source: `/Users/rick/Projects/argus-gui`, `main`, origin `FlaBouy/argus-gui`.
Retained runtime: `/Users/rick/hermes-webui`, `fix/v6-embed-console-cleanup`, private remote `FlaBouy/hermes-webui-smedley`.
Biggy runs on port 8790. Runtime and source have different historical baselines; never overwrite whole runtime files from source. Preserve unrelated camera/phone changes and local backups. Do not commit session data, screenshots, caches or credentials.

The runtime still has separate uncommitted camera/phone work and local artifacts. Those are not part of this accepted presentation release. This closeout preserves the pre-existing camera status note in PROJECT_STATUS.md without elevating its acceptance status.

## Cursor resumption

Rick authorized committing/pushing this completed work and reopening Cursor. Cursor is installed and signed in. Read this closeout, AGENTS.md, PROJECT_STATUS.md and shared CURRENT_HANDOFF.md before further work. Keep this accepted presentation version stable while awaiting feedback. No new implementation assignment is implied by reopening the editor; any worker assignment still follows the named-task physical-glass requirement. Do not resume an old task blindly or overwrite the runtime's unrelated changes.
