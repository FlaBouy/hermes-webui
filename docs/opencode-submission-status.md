# OpenCode submission and recovery status

The composer reserves an exact profile, session and request before starting native work. That reservation is normal while the same tab is actively awaiting submission. Recovery controls appear when work requires checking, rather than during the normal interval before the live stream attaches.

The client tracks only an ephemeral submission identity. The existing send guard clears it on every send exit. A matching prepared, starting or started reservation may omit the warning while the exact submission is actively awaited. A connected matching stream uses the existing active-stream rule. This changes presentation only: admission holds, authentication, draft preservation, cancellation and replay rules remain authoritative.

A reload, ended send, identity mismatch, failed status check or unresolved native phase retains recovery controls. A browser reload is required to adopt updated static scripts; no server restart is required. Coordinate reloads with active work and preserve drafts.

Regression coverage: `node tests/opencode_active_submission_recovery.mjs static/opencode-start-recovery.js`, plus the existing recovery banner and status classification suites.
