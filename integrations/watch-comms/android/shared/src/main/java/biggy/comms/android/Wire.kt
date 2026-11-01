package biggy.comms.android

import biggy.comms.*
import org.json.JSONObject
import java.io.*
import java.util.UUID

object Wire {
    const val CONTROL="/biggy/comms/v4/control"
    const val RECORDING="/biggy/comms/v4/recording"
    const val AUDIO="/biggy/comms/v4/audio"
    fun uuid(s:String):String {require(UUID.fromString(s).toString()==s);return s}
    fun parse(bytes:ByteArray):JSONObject {require(bytes.size in 1..32768);return JSONObject(String(bytes,Charsets.UTF_8))}
    fun bytes(d:JSONObject):ByteArray=d.toString().toByteArray().also{require(it.size<=32768)}
    fun binding(b:Binding)=JSONObject().put("conversation",b.conversation).put("peer",b.peer).put("epoch",b.epoch).put("expires",b.expires)
    fun binding(d:JSONObject)=Binding(d.getString("conversation"),d.getString("peer"),uuid(d.getString("epoch")),d.getLong("expires"))
    fun turn(t:Turn)=JSONObject().put("id",t.id).put("binding",binding(t.binding)).put("state",t.state.name)
        .put("sequence",t.sequence).put("reply",t.reply).put("reply_hash",t.replyHash).put("audio",t.audio.name)
        .put("playback",t.playbackId).put("gui",t.gui.name).put("failure",t.failure)
    fun write(stream:OutputStream,header:JSONObject,payload:ByteArray) {
        require(payload.size in 1..2097152)
        val h=bytes(header);val d=DataOutputStream(stream);d.writeInt(0x42474334);d.writeInt(h.size);d.write(h);d.writeInt(payload.size);d.write(payload);d.flush()
    }
    fun read(stream:InputStream):Pair<JSONObject,ByteArray> {
        val d=DataInputStream(stream);require(d.readInt()==0x42474334)
        val n=d.readInt();require(n in 1..32768);val h=ByteArray(n);d.readFully(h)
        val size=d.readInt();require(size in 1..2097152);val payload=ByteArray(size);d.readFully(payload)
        require(d.read()==-1);return parse(h) to payload
    }
}
