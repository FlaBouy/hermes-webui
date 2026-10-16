import Foundation
import Combine
import Darwin

struct NotesFolder: Codable, Identifiable, Equatable {
    var id: UUID
    var name: String
}

struct LocalNote: Codable, Identifiable, Equatable {
    var id: UUID
    var folderID: UUID
    var title: String
    var body: String
    var createdAt: Date
    var updatedAt: Date
    var deletedAt: Date?
    var displayTitle: String { title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty ? "Untitled note" : title }
}

struct NotesDocument: Codable, Equatable {
    var schemaVersion = 1
    var defaultFolderID: UUID
    var folders: [NotesFolder]
    var notes: [LocalNote]

    static func empty() -> NotesDocument {
        let id = UUID()
        return NotesDocument(defaultFolderID: id, folders: [NotesFolder(id: id, name: "Notes")], notes: [])
    }
    func validate() throws {
        guard schemaVersion == 1 else { throw StoreError.invalid("This store uses an unsupported schema version.") }
        let folderIDs = Set(folders.map(\.id))
        guard folderIDs.count == folders.count, folderIDs.contains(defaultFolderID), !folders.isEmpty,
              Set(notes.map(\.id)).count == notes.count,
              folders.allSatisfy({ !$0.name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty }),
              notes.allSatisfy({ folderIDs.contains($0.folderID) }) else {
            throw StoreError.invalid("The store contains invalid or duplicate identities. Its bytes have been preserved.")
        }
    }
}

enum StoreError: LocalizedError {
    case invalid(String)
    var errorDescription: String? { switch self { case .invalid(let message): return message } }
}

@MainActor
final class NotesRepository: ObservableObject {
    @Published private(set) var document = NotesDocument.empty()
    @Published private(set) var saveError: String?
    @Published private(set) var loadError: String?
    @Published private(set) var isDirty = false
    @Published private(set) var lastDeletedID: UUID?
    let directory: URL
    let storeURL: URL
    private let writer: (Data, URL) throws -> Void
    private var lockHandle: FileHandle?
    var canEdit: Bool { loadError == nil }
    var canUndoDelete: Bool { lastDeletedID != nil && canEdit }

    static var defaultDirectory: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("Biggy Notes POC", isDirectory: true)
    }

    init(directory: URL = NotesRepository.defaultDirectory,
         writer: @escaping (Data, URL) throws -> Void = { data, url in try data.write(to: url, options: .atomic) }) {
        self.directory = directory
        self.storeURL = directory.appendingPathComponent("notes-v1.json")
        self.writer = writer
        do {
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: directory.path)
            let lockURL = directory.appendingPathComponent(".writer-lock")
            if !FileManager.default.fileExists(atPath: lockURL.path) { FileManager.default.createFile(atPath: lockURL.path, contents: Data()) }
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: lockURL.path)
            let handle = try FileHandle(forUpdating: lockURL)
            guard flock(handle.fileDescriptor, LOCK_EX | LOCK_NB) == 0 else {
                try? handle.close()
                throw StoreError.invalid("Another Biggy Notes window or process owns this store. Close that app and reopen this one.")
            }
            lockHandle = handle
            if FileManager.default.fileExists(atPath: storeURL.path) {
                try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: storeURL.path)
                let bytes = try Data(contentsOf: storeURL)
                guard bytes.count <= 32 * 1024 * 1024 else { throw StoreError.invalid("Store exceeds the POC's 32 MB limit; original file preserved.") }
                let decoded = try JSONDecoder().decode(NotesDocument.self, from: bytes)
                try decoded.validate()
                document = decoded
            } else {
                isDirty = true
                _ = save()
            }
        } catch {
            loadError = "Could not open local notes: \(error.localizedDescription) Existing content was not changed. Store: \(storeURL.path)"
        }
    }

    deinit { if let handle = lockHandle { _ = flock(handle.fileDescriptor, LOCK_UN); try? handle.close() } }

    @discardableResult func save() -> Bool {
        guard canEdit else { return false }
        do {
            try document.validate()
            let encoder = JSONEncoder(); encoder.outputFormatting = [.prettyPrinted, .sortedKeys]
            let data = try encoder.encode(document)
            guard data.count <= 32 * 1024 * 1024 else { throw StoreError.invalid("The local store exceeds this POC's 32 MB limit.") }
            try writer(data, storeURL)
            try FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: storeURL.path)
            isDirty = false; saveError = nil
            return true
        } catch {
            isDirty = true
            saveError = "Changes are only in memory. Save failed: \(error.localizedDescription) Keep this window open and retry."
            return false
        }
    }

    private func changed() { isDirty = true; _ = save() }
    func folder(_ id: UUID?) -> NotesFolder? { document.folders.first { $0.id == id } }
    func note(_ id: UUID?) -> LocalNote? { document.notes.first { $0.id == id && $0.deletedAt == nil } }
    func count(in folder: UUID) -> Int { document.notes.filter { $0.folderID == folder && $0.deletedAt == nil }.count }
    func visibleNotes(folderID: UUID?, query: String) -> [LocalNote] {
        let term = query.trimmingCharacters(in: .whitespacesAndNewlines)
        return document.notes.filter {
            $0.deletedAt == nil && (term.isEmpty ? (folderID == nil || $0.folderID == folderID) :
                ($0.title.localizedCaseInsensitiveContains(term) || $0.body.localizedCaseInsensitiveContains(term)))
        }.sorted { $0.updatedAt == $1.updatedAt ? $0.id.uuidString < $1.id.uuidString : $0.updatedAt > $1.updatedAt }
    }
    @discardableResult func createFolder(_ name: String) throws -> UUID {
        guard canEdit else { throw StoreError.invalid("The local store is read-only.") }
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, clean.count <= 80 else { throw StoreError.invalid("Folder names need 1–80 characters.") }
        guard !document.folders.contains(where: { $0.name.localizedCaseInsensitiveCompare(clean) == .orderedSame }) else { throw StoreError.invalid("A folder with that name already exists.") }
        let id = UUID(); document.folders.append(NotesFolder(id: id, name: clean)); changed(); return id
    }
    func renameFolder(_ id: UUID, to name: String) throws {
        guard canEdit, let index = document.folders.firstIndex(where: { $0.id == id }) else { return }
        let clean = name.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !clean.isEmpty, clean.count <= 80 else { throw StoreError.invalid("Folder names need 1–80 characters.") }
        guard !document.folders.contains(where: { $0.id != id && $0.name.localizedCaseInsensitiveCompare(clean) == .orderedSame }) else { throw StoreError.invalid("A folder with that name already exists.") }
        document.folders[index].name = clean; changed()
    }
    func deleteFolder(_ id: UUID) throws {
        guard canEdit else { return }
        guard id != document.defaultFolderID else { throw StoreError.invalid("The default Notes folder is kept.") }
        guard count(in: id) == 0 else { throw StoreError.invalid("Move or delete the folder's notes first. Only empty folders can be removed.") }
        // Tombstones retain their content, reassigned to the default folder so Undo remains valid.
        for i in document.notes.indices where document.notes[i].folderID == id { document.notes[i].folderID = document.defaultFolderID }
        document.folders.removeAll { $0.id == id }; changed()
    }
    @discardableResult func createNote(in folderID: UUID?) -> UUID? {
        guard canEdit else { return nil }
        let folder = folder(folderID)?.id ?? document.defaultFolderID
        let id = UUID(), now = Date()
        document.notes.append(LocalNote(id: id, folderID: folder, title: "", body: "", createdAt: now, updatedAt: now))
        changed(); return id
    }
    func updateNote(_ id: UUID, title: String? = nil, body: String? = nil) {
        guard canEdit, let index = document.notes.firstIndex(where: { $0.id == id && $0.deletedAt == nil }) else { return }
        if let title { document.notes[index].title = title }
        if let body { document.notes[index].body = body }
        document.notes[index].updatedAt = Date(); changed()
    }
    func moveNote(_ id: UUID, to folderID: UUID) {
        guard canEdit, folder(folderID) != nil, let index = document.notes.firstIndex(where: { $0.id == id && $0.deletedAt == nil }) else { return }
        document.notes[index].folderID = folderID; document.notes[index].updatedAt = Date(); changed()
    }
    func deleteNote(_ id: UUID, undoManager: UndoManager? = nil) {
        guard canEdit, let index = document.notes.firstIndex(where: { $0.id == id && $0.deletedAt == nil }) else { return }
        document.notes[index].deletedAt = Date(); lastDeletedID = id; changed()
        undoManager?.registerUndo(withTarget: self) { target in MainActor.assumeIsolated { target.restoreNote(id) } }
        undoManager?.setActionName("Delete Note")
    }
    func restoreNote(_ id: UUID) {
        guard canEdit, let index = document.notes.firstIndex(where: { $0.id == id && $0.deletedAt != nil }) else { return }
        document.notes[index].deletedAt = nil; document.notes[index].updatedAt = Date()
        if lastDeletedID == id { lastDeletedID = nil }; changed()
    }
    func undoDelete() { if let id = lastDeletedID { restoreNote(id) } }
}
