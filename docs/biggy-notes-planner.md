# Biggy Notes in the Office Planner

The Planner's Notes section adapts the native Biggy Notes POC into the first-party
Python backend. UUID notes and user-created folders, title/body search, explicit
save, and recoverable trash share the active profile's local
`webui-state/biggy-notes/notes.sqlite`. The default folder has stable ID `default`.
Native POC JSON and explicit Obsidian APIs/data remain untouched; no automatic
import or automatic note-to-task creation occurs.

Open Notes, choose New note, enter title/body and folder, optionally link one
planner task and one Project Review identity, and Save note. Projects are the
explicit Project Review IDs already carried on Planner tasks. Task free-text
notes remain unchanged. Linking fails closed when the configured Planner belongs
to another profile. Move every note, including trash, before removing a folder.
Restore trashed notes before editing.

Every update/delete/restore includes the exact loaded version. Another screen's
save rejects a stale write and retains its draft. Refresh list does not change
draft version. Copy desired draft text, use Reload saved note and confirm discard,
then merge against the current saved version. Pending mutations disable note
selection and editing to prevent assigning a response to a different draft.

## PA and Core

Browser, PA tools, and current native GPT/Core reads use the same profile-owned
store. Legacy PA notes tools now mean Biggy Notes. Current GPT reads select
`records_read` with namespace `biggy_notes`; exact details require the observed
UUID and revision. Notes-only writes select exclusive `notes_action` in the
existing native plan tool, with empty read tools and `write_requested:true`.
There is no phrase classifier, alternate model, service, or provider route.

Core admits the native turn and returns an exact Notes action disposition.
The server verifies retained native provenance, profile/session, operation and
action hash before opening the source-bound store, independent of callback TLS.
The write and operation receipt commit in one SQLite transaction. Exact operation
replay returns the receipt without another write; changed content under the same
operation identity is rejected. `action_result` uses the existing configured Core
ingress/authentication and a separately retained terminal receipt. Unknown remote
completion is not automatically posted again.

A local commit remains saved if final Core acknowledgment or history bookkeeping
fails. Output says so and retains compact note UUID/version/hash and uncertainty
metadata. Rejected stale actions explicitly say no change and retire the handoff.
Neither local commit nor request admission alone claims verified Core completion.

## Durability and validation

The writable backend targets Smedley macOS; unsupported file-lock platforms refuse Notes writes without breaking unrelated module imports. No new heavy dependency, daemon or SMB database. Notes DB mode is0600; a no-follow
local file lock serializes first initialization. Invalid/foreign existing stores
are refused before DDL. Folder/note snapshots share one read transaction.
Core reads use read-only SQLite and never initialize absent Notes state; bounded
collections mark incomplete packets. Rollback preserves Notes DB and receipts.

Offline tests execute both exact paired Core candidate nodes with disposable
native journals and databases. Browser runtime acceptance, published Core,
provider qualification, and physical audio are separate proof boundaries.
