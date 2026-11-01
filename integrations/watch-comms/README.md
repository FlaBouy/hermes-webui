# Accepted Watch / Phone Comms

Watch push-to-talk extends the existing Biggy conversation. Phone v19 receives and speaks the canonical Austin reply once; Watch v17 remains the input/approval surface. The existing GUI shows the correlated conversation without changing the selected chat or taking focus.

Owner accepted the functional milestone on2026-11-01. Latency remains deferred: latest full server conversation9.23seconds vs10.52seconds previously. GUI visible was owner-confirmed; exact render time was not measured. No zero-latency claim.

Source is the installed release, not the later uninstalled timing-sink correction. The metadata INFO logger lacks a reliable host sink; detailed ASR/audio timing remains unverified. No automatic request replay, grant renewal or background private audio is permitted.

Android source retains unchanged Health integration required by the installed application. This does not resume Health work or grant new permissions. Native Health consent and private signing remain owner-controlled. No APKs, third-party SDK binaries, keystores, credentials or private runtime databases are committed.

Build scripts retain the existing pinned local offline toolchain and SDK locations. Provision those approved dependencies separately; builds are unsigned. There is no automatic installer or signer in this source snapshot.

Validation:38 core lifecycle scenarios,7 simulated player scenarios, Android release build/lint from release qualification; final staged Python tests run separately. Real-device evidence: correlated completed request, phone_played Austin, owner-confirmed phone speech and GUI response.

This shared worktree contains unrelated changes. This commit includes only Watch routes, audio custody helpers, GUI presentation/loader, accepted conversation/journal support and companion source. Existing surrounding services remain dependencies. Other workers' changes are intentionally not swept into the commit.
