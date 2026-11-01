package biggy.comms

import java.io.DataInputStream
import java.io.File
import java.nio.file.Files
import java.util.UUID

data class LegacyReceipt(val request: String, val epoch: String, val audioHash: String,
    val state: String, val sequence: Long)

/** Compatibility reader, not the old relay. Legacy metadata has no conversation
 * field, so importing it must NOT guess the currently selected conversation.
 * It remains quarantined until a scope-verified server status resolves identity.
 * Originals are never changed, deleted, resent or treated as new recording. */
object LegacyImport {
    fun read(folder: File): List<LegacyReceipt> {
        if(!folder.exists())return emptyList()
        require(folder.isDirectory && !Files.isSymbolicLink(folder.toPath()))
        val files=folder.listFiles()?.filter { it.name.endsWith(".receipt") } ?: error("legacy_directory_unreadable")
        require(files.size<=1000)
        return files.sortedBy { it.name }.map { f ->
            require(!Files.isSymbolicLink(f.toPath()) && f.length() in 1..1024)
            val rid=f.name.removeSuffix(".receipt");require(UUID.fromString(rid).toString()==rid)
            DataInputStream(f.inputStream()).use { d ->
                require(d.readInt()==0x42504a31)
                val epoch=d.readUTF();require(UUID.fromString(epoch).toString()==epoch)
                val hash=d.readUTF();require(hash.matches(Regex("[0-9a-f]{64}")))
                val state=d.readUTF();require(state in setOf("PHONE_RECEIVED","PROCESSING","COMPLETE","FAILED","UNCERTAIN","CANCEL_REQUESTED","CANCELLED"))
                val sequence=d.readLong();require(sequence>=0 && d.read()==-1)
                LegacyReceipt(rid,epoch,hash,state,sequence)
            }
        }
    }
}
