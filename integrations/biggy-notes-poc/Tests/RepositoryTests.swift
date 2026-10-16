import Foundation

@main
struct RepositoryTests {
    @MainActor static func main() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("biggy-notes-tests-\(UUID())")
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        var assertions = 0
        func check(_ condition: @autoclosure () -> Bool, _ name: String) {
            assertions += 1
            guard condition() else { fatalError("FAIL: \(name)") }
            print("PASS \(name)")
        }
        let storePath = root.appendingPathComponent("normal")
        var store: NotesRepository? = NotesRepository(directory: storePath)
        check(store!.canEdit && !store!.isDirty, "empty store initialized and saved")
        let privatePaths = [(storePath, 0o700), (store!.storeURL, 0o600), (storePath.appendingPathComponent(".writer-lock"), 0o600)]
        let privatePermissions = try privatePaths.allSatisfy { url, expected in
            let attributes = try FileManager.default.attributesOfItem(atPath: url.path)
            return (attributes[.posixPermissions] as? NSNumber)?.intValue == expected
        }
        check(privatePermissions, "own store directory700 and JSON/lock600")
        let defaultID = store!.document.defaultFolderID
        let projects = try store!.createFolder("Projects")
        let first = store!.createNote(in: projects)!
        let second = store!.createNote(in: defaultID)!
        for i in 0..<30 {
            store!.updateNote(first, title: "Project \(i)", body: "First body \(i) Mercury")
            store!.updateNote(second, title: "Personal \(i)", body: "Second body \(i)")
        }
        check(store!.note(first)?.body == "First body 29 Mercury" && store!.note(second)?.body == "Second body 29", "rapid edits keep UUID-bound note content separate")
        check(store!.visibleNotes(folderID: defaultID, query: "merCURy").map(\.id) == [first], "search matches body case-insensitively across folders")
        check(store!.visibleNotes(folderID: projects, query: "Personal").map(\.id) == [second], "search matches titles across folders")
        check(store!.visibleNotes(folderID: nil, query: "absent").isEmpty, "no-results search")
        check(store!.visibleNotes(folderID: projects, query: "").map(\.id) == [first], "folder view contains only its own notes")
        try store!.renameFolder(projects, to: "Work")
        check(store!.folder(projects)?.name == "Work", "folder rename preserves identity")
        do { try store!.deleteFolder(projects); fatalError("nonempty folder delete accepted") } catch {}
        check(store!.folder(projects) != nil, "nonempty folder deletion refused")
        let manager = UndoManager()
        store!.deleteNote(first, undoManager: manager)
        check(store!.note(first) == nil && store!.document.notes.first(where: { $0.id == first })?.deletedAt != nil, "delete soft-deletes without losing content")
        manager.undo()
        check(store!.note(first)?.body == "First body 29 Mercury" && store!.note(first)?.folderID == projects, "native UndoManager restores same UUID/content/folder")
        store!.moveNote(first, to: defaultID)
        try store!.deleteFolder(projects)
        check(store!.folder(projects) == nil && store!.note(first)?.folderID == defaultID, "move then empty-folder deletion")
        do { try store!.deleteFolder(defaultID); fatalError("default folder delete accepted") } catch {}
        check(store!.folder(defaultID) != nil, "default folder protected")
        let expected = store!.document
        store = nil
        store = NotesRepository(directory: storePath)
        check(store!.document == expected && !store!.isDirty, "relaunch round-trips all identities, timestamps, text, folders")
        let secondInstance = NotesRepository(directory: storePath)
        check(!secondInstance.canEdit && secondInstance.loadError != nil, "second writer denied without overwriting store")
        store!.deleteNote(second)
        store!.undoDelete()
        check(store!.note(second) != nil, "visible Undo Delete restores note")
        store = nil
        let corrupt = root.appendingPathComponent("corrupt")
        try FileManager.default.createDirectory(at: corrupt, withIntermediateDirectories: true)
        let corruptBytes = Data("{broken: KEEP THESE BYTES".utf8)
        let corruptFile = corrupt.appendingPathComponent("notes-v1.json")
        try corruptBytes.write(to: corruptFile)
        let broken = NotesRepository(directory: corrupt)
        check(!broken.canEdit && broken.loadError != nil, "corrupt store enters read-only error state")
        check(broken.createNote(in: nil) == nil && !broken.save(), "corrupt store refuses mutation/save")
        let preserved = try Data(contentsOf: corruptFile)
        check(preserved == corruptBytes, "corrupt original bytes remain unchanged")
        var failWrite = false
        let failingPath = root.appendingPathComponent("failure")
        let failing = NotesRepository(directory: failingPath, writer: { data, url in
            if failWrite { throw StoreError.invalid("Injected disk failure") }
            try data.write(to: url, options: .atomic)
        })
        let diskBefore = try Data(contentsOf: failing.storeURL)
        failWrite = true
        let unsaved = failing.createNote(in: nil)!
        failing.updateNote(unsaved, title: "Held in memory", body: "Do not lose")
        check(failing.isDirty && failing.saveError != nil && failing.note(unsaved)?.body == "Do not lose", "write failure stays dirty and retains edits in memory")
        let diskAfter = try Data(contentsOf: failing.storeURL)
        check(diskAfter == diskBefore, "failed write does not change last durable bytes")
        failWrite = false
        check(failing.save() && !failing.isDirty && failing.saveError == nil, "explicit retry saves retained edits and clears error")
        let data = try Data(contentsOf: failing.storeURL)
        let retryDocument = try JSONDecoder().decode(NotesDocument.self, from: data)
        check(retryDocument.notes.first?.body == "Do not lose", "retry result genuinely persisted")
        print("\(assertions) repository assertions passed; isolated test stores removed.")
    }
}
