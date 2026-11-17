# Smedley Chief integration source snapshot

Source-only preservation of the installed Chief browser observer and Smedley pedal adapters. The WebUI coordinator remains in the repository's existing `api/chief_gui/` and static modules. TD uses that authenticated server; microphone, pedals and soundbar remain on Smedley.

`SOURCE-SNAPSHOT.json` records installed/snapshot file hashes. All runtime sources match installed bytes except **extension/background.js**, whose private KEY literal is replaced with `__CHIEF_PRIVATE_PAIRING_KEY__`. This snapshot deliberately cannot authenticate until an operator restores the already-existing private pairing locally. Never commit a populated key, runtime configuration, cookies, dialogue, receipts or logs.

## Verification

From repository root:

```
./scripts/test.sh -q integrations/smedley-chief/tests
```

The tests use disposable stores and fake audio callbacks; they do not prove hardware or audible Call success. The callback boundary waits for real inactive/finished notification before closing input and acknowledges release only after close. The native observer keeps genuine active/end facts separate from text delivery and readiness.

`tools/hardware_preflight.py` is an explicit operator-only audio diagnostic. It uses input4,16000Hz,512frames,mono,float32 and concurrent output0 silent keepalive; eight input cycles must close successfully and output must exit. Run only after stopping the existing pedal job and verifying no old owned streams/active call/Biggy voice. The supervising process kills/reaps its diagnostic child after60s. It records no microphone payload, sends no messages and starts no native calls. Device indices are host-specific; review before running on another host.

## Restore boundary

Do not copy this directory wholesale into live state or run the pedal entry casually: normal startup opens hardware and existing account/session paths. Restore requires operator-reviewed target paths, matching source hashes, privately retained existing pairing, unchanged extension identity/permissions and existing service configuration. No launchd plist, daemon registration or private configuration is included. Review native page/profile/room and true stream acknowledgments before reporting ready. Keep receipts and unknown once-send fences in their existing private state; this source snapshot must never reset or replay them.

Call hardware acceptance and recovery status must come from current operator evidence, not these source files or test passes. Text work completion is not implied by delivery. HA remains paused. Armory is Biggy-owned; website/software report reader and Daily Brief sources remain in the repository and their independent acceptance records are not bundled here.

## Chief startup and reconnect

An authenticated Biggy shell boot and Reconnect share one server-owned connection operation. The extension uses only the existing Chief host permission, with scripting for a qualified exact-document observer attachment and alarms for MV3 wake. It does not refresh the native page, send messages, or initiate a call while connecting. Closed Chrome can receive one fixed background application-only launch; its paired extension owns the exact inactive Chief tab. Disabled extensions, missing login, wrong profile, ambiguous target, or held custody remain unavailable.

The native profile's canonical Start control is independent of an additional toolbar Start. Observer and public controls helper both have server-verified source pins; a build handshake rejects stale executing content. The Chief rail indicator describes fresh Observer connectivity. Its status text and separate Call/Send readiness fields do not imply permission to call or send. Native/physical Call admission remains independent and unchanged. Source and isolated tests do not establish live TD call acceptance.

The extension version update adds only scripting and alarms permissions, without changing host matches. One-time release activation is separate from ordinary opening or Reconnect; normal use should not require the Extensions page or a Chief page refresh. The snapshot inventory records the prior installed baseline and the current preserved public source hashes; private runtime pairing is never included.

A failed Reconnect request reports unavailable instead of retaining a connecting state; a later explicit retry can recover. Reconnect success means Observer connectivity only. Unsent Chief drafts, retained unknown text requests, active calls and replay fences stay in place. A missing unrelated Pause button does not disqualify one enabled Start call in the exact Chief profile; Resume, ambiguity, foreign identity and active call controls still prevent launch.

Source activation requires consistent reviewed native-controls bytes in the repository and both installed extension copies, the matching backend source pin, and qualified activation of the running backend and browser observer. Replacing disk files alone does not update an already imported Python constant or the helper object captured by an already installed content script. Do not bypass draft attachment guards, refresh an owner draft, or claim a staged candidate is live.
