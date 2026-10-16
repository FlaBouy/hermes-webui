# Biggy Notes POC

An original, standalone Mac notes app built for Biggy. Open **Biggy Notes POC.app**. It starts empty and stores only its own notes locally; no account or network connection is used.

## Use

- **New Folder** creates a folder; the sidebar ellipsis renames or removes an empty folder. The default Notes folder is kept.
- **New Note** (⌘N) creates a note in the selected folder. Type a title and body; edits are saved atomically to local disk on every change.
- Select another note or folder to navigate. The editor always mutates the selected note's stable UUID.
- **Search all notes** (⌘F) matches title and body across every folder. Clear the search to return to the selected folder.
- The folder menu above the editor moves a note.
- **Delete Note** (⌘Delete) asks for confirmation. **Undo Delete** restores the last deleted note; ⇧⌘Z does the same. Standard ⌘Z also restores a deletion registered with the current window's native undo manager. Text editing has standard native undo.
- **Saved locally** means the current document was written successfully. If saving fails, an orange banner says the edits are only in memory. Keep the window open, correct the disk issue and choose **Retry Save** or ⌘S. Quitting with unsaved edits warns before discarding them.

## Own storage

`~/Library/Application Support/Biggy Notes POC/notes-v1.json`

The app’s directory is private (0700), and its store/lock files are 0600. A second instance cannot take the writer lock. Invalid JSON or unsupported schema opens a read-only error state and preserves the original file. **Show Storage** reveals the app's directory. This POC retains soft-deleted notes in its own JSON for undo; it has no permanent-purge command, sync, attachments or rich text. The store is bounded to 32 MB. Do not edit the JSON while the app is open.

For a backup, quit the app after it says Saved locally and copy its own Application Support folder. No Apple Notes content is imported or accessed.

## Source and build

Apple Command Line Tools with Swift6.4/macOS SDK were present on the build Mac. No external libraries or installations are required:

```sh
zsh build.sh
zsh test.sh
```

The build is local arm64 and ad-hoc signed, not notarized. `build.sh` creates `build/Biggy Notes POC.app`; `test.sh` uses disposable temporary stores and never the user's default notes store. Build caches are excluded from this source deliverable.

## Acceptance status

Compiled and code-signature verification passed. Twenty-three isolated model/persistence assertions passed. Root observed native UI folders, distinct note editing, ⌘N/⌘F, body search/no-results, move, delete cancellation/confirmation/undo, and successful persistence across quit/relaunch. See ACCEPTANCE.md for the scope and remaining verification limits. Two synthetic POC Verification test notes remain in the local store. The app is an independent POC, not a recovered implementation of Apple Notes.
