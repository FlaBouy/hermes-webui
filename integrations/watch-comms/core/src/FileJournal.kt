package biggy.comms

import java.io.*
import java.nio.file.Files
import java.nio.file.StandardCopyOption
import java.nio.file.StandardOpenOption
import java.nio.channels.FileChannel

/** Private app storage only. A malformed journal stops startup instead of erasing
 * request identities. Atomic replacement is required; no unsafe fallback. */
class FileJournal(private val file: File): Journal {
    private fun DataOutputStream.binding(b: Binding) {
        writeUTF(b.conversation); writeUTF(b.peer); writeUTF(b.epoch); writeLong(b.expires)
    }
    private fun DataInputStream.binding() = Binding(readUTF(), readUTF(), readUTF(), readLong())
    @Synchronized override fun read(): Snapshot {
        if(!file.exists()) return Snapshot()
        require(file.length() <= 16 * 1024 * 1024) { "journal_limit" }
        return DataInputStream(FileInputStream(file).buffered()).use { d ->
            require(d.readInt() == 0x42474332 && d.readInt() == 1) { "journal_version" }
            val binding = if(d.readBoolean()) d.binding() else null
            val revoked = d.readBoolean(); val current = d.readUTF().ifEmpty { null }
            val size = d.readInt(); require(size in 0..10000)
            val turns = linkedMapOf<String, Turn>()
            repeat(size) {
                val t = Turn(d.readUTF(), d.binding(), d.readUTF(), RequestState.valueOf(d.readUTF()),
                    d.readLong(), d.readUTF(), d.readUTF(), AudioState.valueOf(d.readUTF()), d.readUTF(),
                    GuiState.valueOf(d.readUTF()), d.readUTF())
                require(!turns.containsKey(t.id)); turns[t.id] = t
            }
            require(d.read() == -1 && (current == null || turns.containsKey(current)))
            Snapshot(binding, revoked, current, turns)
        }
    }
    @Synchronized override fun commit(snapshot: Snapshot) {
        require(snapshot.turns.size <= 10000)
        val parent = requireNotNull(file.absoluteFile.parentFile)
        check(parent.isDirectory || parent.mkdirs())
        val temp = File.createTempFile("comms-journal-", ".tmp", parent)
        try {
            FileOutputStream(temp).use { f ->
                val d = DataOutputStream(f)
                d.writeInt(0x42474332); d.writeInt(1)
                d.writeBoolean(snapshot.binding != null); snapshot.binding?.let { d.binding(it) }
                d.writeBoolean(snapshot.revoked); d.writeUTF(snapshot.current ?: ""); d.writeInt(snapshot.turns.size)
                snapshot.turns.values.forEach { t ->
                    d.writeUTF(t.id); d.binding(t.binding); d.writeUTF(t.audioHash); d.writeUTF(t.state.name)
                    d.writeLong(t.sequence); d.writeUTF(t.reply); d.writeUTF(t.replyHash); d.writeUTF(t.audio.name)
                    d.writeUTF(t.playbackId); d.writeUTF(t.gui.name); d.writeUTF(t.failure)
                }
                d.flush(); f.fd.sync()
            }
            require(temp.length() <= 16 * 1024 * 1024) { "journal_limit" }
            Files.move(temp.toPath(), file.toPath(), StandardCopyOption.ATOMIC_MOVE, StandardCopyOption.REPLACE_EXISTING)
            FileChannel.open(parent.toPath(), StandardOpenOption.READ).use { it.force(true) }
        } finally { temp.delete() }
    }
}
