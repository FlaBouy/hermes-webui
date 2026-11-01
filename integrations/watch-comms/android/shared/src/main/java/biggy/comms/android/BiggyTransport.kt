package biggy.comms.android

import biggy.comms.*
import org.json.JSONObject
import java.io.ByteArrayOutputStream
import java.io.DataOutputStream
import java.net.URL
import java.security.MessageDigest
import javax.net.ssl.HttpsURLConnection

data class TransportFailure(val boundary: String, val status: Int = 0): Exception(boundary)
data class RenderedAudio(val request: String, val playback: String, val offset: Int,
    val next: Int, val voice: String, val bytes: ByteArray)

/** Existing private HTTPS boundary only. No cookies, login, credential copying,
 * alternate host, redirect following, submission retry or implicit renewal. */
class BiggyTransport {
    companion object {
        const val ORIGIN = "https://smedley.tail061f03.ts.net:8790"
        const val BASE = "$ORIGIN/api/phone-watch/ptt/"
        fun sha(bytes: ByteArray) = MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }
    }
    private fun <T> exchange(operation: String, body: ByteArray?, contentType: String = "application/json",
        read: (HttpsURLConnection)->T): T {
        require(operation in setOf("conversations","renew","resume","unbind","submit","status","prior-status","cancel","reply-audio","playback"))
        val c = URL(BASE + operation).openConnection() as HttpsURLConnection
        try {
            c.instanceFollowRedirects = false; c.connectTimeout = 5000; c.readTimeout = 25000
            c.setRequestProperty("Origin", ORIGIN)
            c.setRequestProperty("Accept", if(operation == "reply-audio") "audio/mpeg" else "application/json")
            if(body != null) {
                c.requestMethod = "POST"; c.doOutput = true; c.setRequestProperty("Content-Type",contentType)
                c.setFixedLengthStreamingMode(body.size); c.outputStream.use { it.write(body) }
            }
            val code = c.responseCode
            if(code != 200) throw TransportFailure(operation + "_http",code)
            return read(c)
        } finally { c.disconnect() }
    }
    private fun bytes(c: HttpsURLConnection, limit: Int): ByteArray = c.inputStream.use { stream ->
        val out = ByteArrayOutputStream();val block = ByteArray(8192)
        while(true) {val n=stream.read(block);if(n<0)break;if(out.size()+n>limit)throw TransportFailure("response_limit");out.write(block,0,n)}
        out.toByteArray()
    }
    fun json(operation: String, body: JSONObject? = null): JSONObject = exchange(operation,body?.toString()?.toByteArray()) {
        if(it.contentType?.substringBefore(';') != "application/json") throw TransportFailure("json_content_type")
        JSONObject(String(bytes(it,65536),Charsets.UTF_8))
    }
    private fun identity(t: Turn) = JSONObject().put("request_id",t.id).put("enrollment_epoch",t.binding.epoch).put("audio_sha256",t.audioHash)
    fun status(t: Turn, current: Binding): Receipt {
        require(t.binding.conversation==current.conversation && t.binding.peer==current.peer)
        val b=identity(t);val op=if(t.binding.epoch==current.epoch)"status"else"prior-status"
        if(op=="prior-status")b.put("current_epoch",current.epoch)
        return receipt(t,json(op,b))
    }
    fun cancel(t: Turn, current: Binding): Receipt {
        require(t.binding==current) { "original_authority_required_for_cancel" }
        return receipt(t,json("cancel",identity(t)))
    }
    fun submit(t: Turn, wav: ByteArray, created: Long): Receipt {
        require(wav.size in 8044..960044 && (wav.size-44)%32==0 && sha(wav)==t.audioHash)
        val header=ByteArrayOutputStream()
        DataOutputStream(header).use { d ->
            d.writeInt(0x42505431);d.writeByte(1);d.writeUTF(t.id);d.writeUTF(t.binding.epoch)
            d.writeLong(created);d.writeInt((wav.size-44)/32);d.writeInt(wav.size);d.writeUTF(t.audioHash)
        }
        val body=ByteArrayOutputStream();DataOutputStream(body).use { d->d.writeInt(header.size());header.writeTo(d);d.write(wav) }
        return exchange("submit",body.toByteArray(),"application/vnd.biggy.ptt-bpt1") { receipt(t,JSONObject(String(bytes(it,65536),Charsets.UTF_8))) }
    }
    private fun receipt(t: Turn, d: JSONObject): Receipt {
        if(!d.getBoolean("scope_verified") || d.getString("request_id")!=t.id ||
            d.getString("enrollment_epoch")!=t.binding.epoch || d.getString("audio_sha256")!=t.audioHash) throw TransportFailure("receipt_identity")
        val state=when(d.getString("state")) {
            "submitting","processing"->RequestState.WAITING
            "complete"->RequestState.COMPLETE
            "cancel_requested"->RequestState.CANCEL_REQUESTED
            "cancelled"->RequestState.CANCELLED
            "failed"->RequestState.FAILED
            else->RequestState.UNCERTAIN
        }
        val text=if(state==RequestState.COMPLETE)d.optString("text","")else""
        // Transport sequencing is local when omitted; canonical completion and
        // exact request/hash/epoch verification above are independently required.
        val sequence=d.optLong("sequence",t.sequence+1)
        return Receipt(t.id,t.binding.conversation,t.binding.epoch,t.audioHash,sequence,state,text,
            if(text.isEmpty())""else sha(text.toByteArray()),d.optBoolean("final_answer_recorded",false),d.optString("detail","").take(256))
    }
    fun audio(t: Turn, current: Binding, offset: Int): RenderedAudio {
        require(t.state==RequestState.COMPLETE && current.conversation==t.binding.conversation && current.peer==t.binding.peer)
        require(offset in 0..10000 && t.playbackId.isNotBlank())
        val body=identity(t).put("current_epoch",current.epoch).put("playback_id",t.playbackId).put("offset",offset)
        return exchange("reply-audio",body.toString().toByteArray()) { c ->
            val expected=mapOf("X-Biggy-Request" to t.id,"X-Biggy-Playback" to t.playbackId,
                "X-Biggy-Epoch" to current.epoch,"X-Biggy-Conversation" to current.conversation,
                "X-Biggy-Reply-SHA256" to t.replyHash,"X-Biggy-Offset" to offset.toString())
            if(c.contentType?.substringBefore(';')!="audio/mpeg" || expected.any{c.getHeaderField(it.key)!=it.value})throw TransportFailure("audio_identity")
            val voice=c.getHeaderField("X-Biggy-Voice-Profile")
            if(voice!="austin")throw TransportFailure("biggy_voice_profile")
            val data=bytes(c,2*1024*1024)
            if(data.isEmpty()||sha(data)!=c.getHeaderField("X-Biggy-Audio-SHA256"))throw TransportFailure("audio_digest")
            val next=c.getHeaderField("X-Biggy-Next-Offset").toInt()
            require(next == -1 || next in (offset+1)..10000)
            RenderedAudio(t.id,t.playbackId,offset,next,voice,data)
        }
    }
}
