# Biggy Analyze Software POC

Tools → Analyze Software opens Biggy's shared pane. The first qualified selection is **Apple Notes**, resolved by Biggy to the installed `/System/Applications/Notes.app` bundle. Enter your question and explicitly Analyze Software. The app itself is never launched.

This module reads the selected bundle's Info.plist, declared main Mach-O, at most 16 declared PlugIns extension metadata files, and bounded resource names/sizes. Upstream REA 6.5.0 runs exactly the qualified `inspect-plist` and `inspect-macho` operations through its native macOS inspection provider. Biggy separately labels its own metadata/resource observations. No disassembler/function-body pass, browser, native UI, external framework-content inspection, Notes database, personal note, account or iCloud-protocol observation is performed.

Progress and cancellation belong to the exact owned software job. Jobs, raw REA evidence, facts and reports are retained under Biggy's existing profile state `rea-software/<request-id>/`. Unknown requests are not replayed. Saved partial evidence can explicitly request a new report with a fresh identity without repeating static inspection. Runtime/target drift or cleanup uncertainty stops the job; cleanup uncertainty blocks another analysis until reviewed.

The human report uses Verdict, The answer, The stack, How it works, Rebuild it, and What the evidence cannot show. Rebuild it proposes an original implementation plan; it does not recover Apple source, dispatch a builder or claim implementation. A future Codex build is a separate explicit phase. No decorative Build button is provided.

The reader uses Biggy's existing formatted shared-pane presentation, passive sanitized Markdown, collapsed raw Evidence and a software identity badge. The badge is not an app screenshot. Website REA remains a separate working module. Existing Biggy authentication/profile/session/CSRF, specific Core action, approved model, canonical history and acknowledgment govern this lane. Native history persistence is separate from main live-chat presentation; the saved software reader is the supported report view.
