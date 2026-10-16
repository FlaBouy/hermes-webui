import SwiftUI
import AppKit

// Select the stable property-wrapper type; the CLT SDK also exposes an unavailable macro named State.
private typealias ViewState<Value> = SwiftUI.State<Value>

extension Notification.Name {
    static let biggyNewNote = Notification.Name("com.biggy.notes.new")
    static let biggySearch = Notification.Name("com.biggy.notes.search")
    static let biggyDelete = Notification.Name("com.biggy.notes.delete")
}

@MainActor
final class NotesAppDelegate: NSObject, NSApplicationDelegate {
    weak var repository: NotesRepository?
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let repository, repository.isDirty, !repository.save() else { return .terminateNow }
        let alert = NSAlert()
        alert.messageText = "Your changes have not been saved"
        alert.informativeText = repository.saveError ?? "Keep Biggy Notes open and retry saving."
        alert.alertStyle = .warning
        alert.addButton(withTitle: "Keep Open")
        alert.addButton(withTitle: "Quit Without Saving")
        return alert.runModal() == .alertSecondButtonReturn ? .terminateNow : .terminateCancel
    }
}

@main
struct BiggyNotesApp: App {
    @NSApplicationDelegateAdaptor(NotesAppDelegate.self) private var delegate
    @StateObject private var repository = NotesRepository()
    var body: some Scene {
        Window("Biggy Notes POC", id: "notes") {
            NotesWorkspace(repository: repository)
                .frame(minWidth: 860, minHeight: 540)
                .onAppear { delegate.repository = repository }
        }
        .defaultSize(width: 1160, height: 740)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button("New Note") { NotificationCenter.default.post(name: .biggyNewNote, object: nil) }
                    .keyboardShortcut("n").disabled(!repository.canEdit)
            }
            CommandGroup(after: .textEditing) {
                Button("Search Notes") { NotificationCenter.default.post(name: .biggySearch, object: nil) }
                    .keyboardShortcut("f")
                Button("Delete Selected Note…") { NotificationCenter.default.post(name: .biggyDelete, object: nil) }
                    .keyboardShortcut(.delete, modifiers: [.command]).disabled(!repository.canEdit)
                Button("Undo Last Note Deletion") { repository.undoDelete() }
                    .keyboardShortcut("z", modifiers: [.command, .shift]).disabled(!repository.canUndoDelete)
                Button("Save Local Notes") { _ = repository.save() }
                    .keyboardShortcut("s").disabled(!repository.canEdit)
            }
        }
    }
}

private enum FolderSheet: String, Identifiable { case create, rename; var id: String { rawValue } }

private struct NotesWorkspace: View {
    @ObservedObject var repository: NotesRepository
    @Environment(\.undoManager) private var undoManager
    @ViewState private var folderID: UUID?
    @ViewState private var noteID: UUID?
    @ViewState private var query = ""
    @ViewState private var folderSheet: FolderSheet?
    @ViewState private var folderName = ""
    @ViewState private var validationError: String?
    @ViewState private var confirmDeleteNote = false
    @ViewState private var confirmDeleteFolder = false
    @FocusState private var searchFocused: Bool
    private var notes: [LocalNote] { repository.visibleNotes(folderID: folderID, query: query) }
    private var selectedNote: LocalNote? { repository.note(noteID) }

    var body: some View {
        VStack(spacing: 0) {
            if let error = repository.loadError { errorBar(error, retry: false) }
            else if let error = repository.saveError { errorBar(error, retry: true) }
            NavigationSplitView {
                sidebar
            } content: {
                noteList
            } detail: {
                if let note = selectedNote {
                    NoteEditor(repository: repository, noteID: note.id)
                        .id(note.id)
                } else {
                    ContentUnavailableView("Select a note", systemImage: "note.text",
                        description: Text(repository.canEdit ? "Choose a note, or create one with ⌘N." : "Local storage could not be opened. Existing content is preserved."))
                }
            }
            Divider()
            HStack(spacing: 8) {
                Circle().fill(repository.loadError != nil ? Color.red : repository.isDirty ? Color.orange : Color.green).frame(width: 7, height: 7)
                Text(repository.loadError != nil ? "Store unavailable — read only" : repository.isDirty ? "Unsaved changes" : "Saved locally")
                Spacer()
                if repository.canUndoDelete { Button("Undo Delete") { repository.undoDelete() }.buttonStyle(.link) }
                Text("Biggy Notes POC · Local only").foregroundStyle(.secondary)
            }.font(.caption).padding(.horizontal, 14).padding(.vertical, 8)
        }
        .tint(.teal)
        .sheet(item: $folderSheet) { kind in folderDialog(kind) }
        .confirmationDialog("Delete this note?", isPresented: $confirmDeleteNote, titleVisibility: .visible) {
            Button("Delete Note", role: .destructive) { deleteSelectedNote() }
            Button("Cancel", role: .cancel) {}
        } message: { Text("The note is retained locally for undo. Use Undo Delete to restore it.") }
        .confirmationDialog("Delete empty folder?", isPresented: $confirmDeleteFolder, titleVisibility: .visible) {
            Button("Delete Folder", role: .destructive) {
                if let id = folderID { do { try repository.deleteFolder(id); folderID = nil } catch { validationError = error.localizedDescription } }
            }
            Button("Cancel", role: .cancel) {}
        } message: { Text("Only empty folders can be removed. The default Notes folder is kept.") }
        .alert("Could not complete action", isPresented: Binding(get: { validationError != nil }, set: { if !$0 { validationError = nil } })) {
            Button("OK") { validationError = nil }
        } message: { Text(validationError ?? "") }
        .onChange(of: folderID) { _, _ in if query.isEmpty { noteID = notes.first?.id } }
        .onReceive(NotificationCenter.default.publisher(for: .biggyNewNote)) { _ in newNote() }
        .onReceive(NotificationCenter.default.publisher(for: .biggySearch)) { _ in searchFocused = true }
        .onReceive(NotificationCenter.default.publisher(for: .biggyDelete)) { _ in if selectedNote != nil { confirmDeleteNote = true } }
    }

    private var sidebar: some View {
        VStack(spacing: 0) {
            Button { folderID = nil; query = ""; noteID = notes.first?.id } label: {
                HStack { Label("All Notes", systemImage: "tray.full"); Spacer(); Text("\(repository.document.notes.filter { $0.deletedAt == nil }.count)").foregroundStyle(.secondary) }
                    .padding(10).background(folderID == nil ? Color.teal.opacity(0.12) : Color.clear, in: RoundedRectangle(cornerRadius: 7))
            }.buttonStyle(.plain).padding(8)
            List(selection: $folderID) {
                Section("On this Mac") {
                    ForEach(repository.document.folders) { folder in
                        HStack { Label(folder.name, systemImage: "folder"); Spacer(); Text("\(repository.count(in: folder.id))").foregroundStyle(.secondary) }.tag(folder.id)
                    }
                }
            }.listStyle(.sidebar)
            HStack {
                Button { folderName = ""; folderSheet = .create } label: { Label("New Folder", systemImage: "folder.badge.plus") }
                    .disabled(!repository.canEdit)
                Spacer()
                Menu {
                    Button("Rename Folder…") { folderName = repository.folder(folderID)?.name ?? ""; folderSheet = .rename }.disabled(folderID == nil)
                    Button("Delete Empty Folder…", role: .destructive) { confirmDeleteFolder = true }
                        .disabled(folderID == nil || folderID == repository.document.defaultFolderID || repository.count(in: folderID ?? UUID()) > 0)
                } label: { Image(systemName: "ellipsis.circle") }.menuStyle(.borderlessButton).fixedSize().disabled(!repository.canEdit)
            }.padding(10)
        }
        .navigationTitle("Biggy Notes")
        .navigationSplitViewColumnWidth(min: 190, ideal: 220, max: 300)
    }

    private var noteList: some View {
        VStack(spacing: 0) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("Search all notes", text: $query).textFieldStyle(.plain).focused($searchFocused).accessibilityIdentifier("notesSearch")
                if !query.isEmpty { Button { query = "" } label: { Image(systemName: "xmark.circle.fill") }.buttonStyle(.plain).accessibilityLabel("Clear Search") }
            }.padding(10).background(.quaternary.opacity(0.35), in: RoundedRectangle(cornerRadius: 8)).padding(10)
            if notes.isEmpty {
                ContentUnavailableView(query.isEmpty ? "No notes here" : "No results", systemImage: query.isEmpty ? "note.text" : "magnifyingglass",
                    description: Text(query.isEmpty ? "Create your first note with ⌘N." : "Try a different title or phrase. Search includes every folder."))
            } else {
                List(selection: $noteID) {
                    ForEach(notes) { note in
                        VStack(alignment: .leading, spacing: 5) {
                            Text(note.displayTitle).font(.headline).lineLimit(1)
                            Text(note.body.isEmpty ? "No additional text" : note.body.replacingOccurrences(of: "\n", with: " ")).font(.subheadline).foregroundStyle(.secondary).lineLimit(2)
                            HStack {
                                Text(note.updatedAt, format: .dateTime.month(.abbreviated).day())
                                if !query.isEmpty { Text("· \(repository.folder(note.folderID)?.name ?? "Notes")") }
                            }.font(.caption).foregroundStyle(.tertiary)
                        }.padding(.vertical, 6).tag(note.id)
                    }
                }.listStyle(.inset)
            }
        }
        .navigationTitle(query.isEmpty ? (repository.folder(folderID)?.name ?? "All Notes") : "Search Results")
        .navigationSplitViewColumnWidth(min: 250, ideal: 300, max: 420)
        .toolbar {
            ToolbarItemGroup {
                Button(action: newNote) { Label("New Note", systemImage: "square.and.pencil") }.help("New Note (⌘N)").disabled(!repository.canEdit)
                Button { confirmDeleteNote = true } label: { Label("Delete Note", systemImage: "trash") }.disabled(selectedNote == nil || !repository.canEdit)
            }
        }
    }

    private func errorBar(_ message: String, retry: Bool) -> some View {
        HStack(alignment: .top) {
            Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
            Text(message).font(.callout).textSelection(.enabled)
            Spacer()
            if retry { Button("Retry Save") { _ = repository.save() } }
            Button("Show Storage") { NSWorkspace.shared.open(repository.directory) }
        }.padding(12).background(Color.orange.opacity(0.12))
    }
    private func folderDialog(_ kind: FolderSheet) -> some View {
        VStack(alignment: .leading, spacing: 16) {
            Text(kind == .create ? "New Folder" : "Rename Folder").font(.title2.bold())
            TextField("Folder name", text: $folderName).textFieldStyle(.roundedBorder).onSubmit { submitFolder(kind) }
            HStack { Button("Cancel") { folderSheet = nil }.keyboardShortcut(.cancelAction); Spacer(); Button("Save") { submitFolder(kind) }.keyboardShortcut(.defaultAction).disabled(folderName.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty) }
        }.padding(24).frame(width: 360)
    }
    private func submitFolder(_ kind: FolderSheet) {
        do {
            if kind == .create { folderID = try repository.createFolder(folderName) }
            else if let id = folderID { try repository.renameFolder(id, to: folderName) }
            folderSheet = nil
        } catch { folderSheet = nil; validationError = error.localizedDescription }
    }
    private func newNote() {
        guard repository.canEdit else { return }
        query = ""; noteID = repository.createNote(in: folderID)
    }
    private func deleteSelectedNote() {
        guard let id = selectedNote?.id else { return }
        repository.deleteNote(id, undoManager: undoManager)
        noteID = notes.first?.id
    }
}

private struct NoteEditor: View {
    @ObservedObject var repository: NotesRepository
    let noteID: UUID
    private var note: LocalNote? { repository.note(noteID) }
    var body: some View {
        if let note {
            VStack(alignment: .leading, spacing: 14) {
                HStack {
                    Text(note.updatedAt, format: .dateTime.month(.wide).day().year().hour().minute()).foregroundStyle(.secondary).font(.caption)
                    Spacer()
                    Menu {
                        ForEach(repository.document.folders) { folder in
                            Button(folder.name) { repository.moveNote(noteID, to: folder.id) }
                        }
                    } label: { Label(repository.folder(note.folderID)?.name ?? "Notes", systemImage: "folder") }.disabled(!repository.canEdit)
                }
                TextField("Title", text: Binding(get: { repository.note(noteID)?.title ?? "" }, set: { repository.updateNote(noteID, title: $0) }))
                    .font(.system(size: 27, weight: .semibold)).textFieldStyle(.plain).accessibilityIdentifier("noteTitle")
                Divider()
                TextEditor(text: Binding(get: { repository.note(noteID)?.body ?? "" }, set: { repository.updateNote(noteID, body: $0) }))
                    .font(.system(size: 15)).scrollContentBackground(.hidden).accessibilityIdentifier("noteBody")
            }.padding(24).disabled(!repository.canEdit)
        }
    }
}
