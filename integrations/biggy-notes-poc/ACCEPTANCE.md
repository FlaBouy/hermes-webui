# Acceptance results

## Native UI — observed by root on 2026-10-16

Root launched the original Biggy Notes POC app and verified:

- Two folders and two synthetic notes, with distinct editing preserved when switching notes.
- ⌘N creates notes and ⌘F focuses search.
- Body search and the no-results state.
- Moving the second note to the default Notes folder.
- Canceling a deletion preserves the note; confirming deletion removes it; Undo restores its exact content.
- Quit and relaunch preserve both notes and their folder associations. Root reports the own-store SHA256 was identical after relaunch (prefix `2a1d4f61`).

Screenshot evidence is retained outside this source-only snapshot. Two synthetic POC Verification test notes remain in the app's own local store. They are verification data, not recovered Apple Notes content. This handoff made no additional app writes or launches.

## Automated model/persistence checks — executed by builder

23 assertions pass against isolated disposable stores: UUID-safe rapid edits, title/body search across folders, no-results, folder filtering/rename, nonempty/default folder deletion refusal, soft-delete and native UndoManager restore, move and empty-folder deletion, persistence/reopen, second-writer lock, private directory/file permissions, corrupt-store refusal and byte preservation, retained in-memory changes after injected write failure, unchanged durable bytes on failure, and successful explicit retry.

## Limits on verification

Live UI disk-failure/quit-warning behavior, native text editing undo, and folder-deletion confirmation were not separately exercised in the reported root UI pass. The model failure path and folder guards were tested independently. User physical acceptance is separate from root's native UI observation.

No Apple Notes app launch, personal Notes data, account, iCloud or V8 access was part of this build or acceptance.
