package biggy.comms

/** Distinct audio transfer/renderer/player outcomes. No transport callback may
 * mark PLAYED. All segments retain a single owner playback identity. */
data class AudioSegment(val request: String, val playback: String, val epoch: String,
    val conversation: String, val replyHash: String, val offset: Int, val next: Int,
    val voice: String, val sha256: String, val bytes: ByteArray)
class AudioTransfer(private val request: String, private val playback: String,
    private val authority: Binding, private val replyHash: String,
    private val now: ()->Long, private val digest: (ByteArray)->String) {
    var offset=0;private set
    var received=false;private set
    var playing=false;private set
    var finished=false;private set
    private var nextOffset=0
    private var stopped=false
    fun accept(peer: String, segment: AudioSegment): Boolean {
        if(stopped || finished || received || now()>=authority.expires || peer!=authority.peer)return false
        if(segment.request!=request || segment.playback!=playback || segment.epoch!=authority.epoch ||
            segment.conversation!=authority.conversation || segment.replyHash!=replyHash || segment.offset!=offset ||
            segment.voice!="austin" || segment.bytes.isEmpty() || segment.bytes.size>2*1024*1024 ||
            segment.sha256!=digest(segment.bytes) || !(segment.next == -1 || segment.next in (offset+1)..10000))return false
        nextOffset=segment.next;received=true;return true
    }
    fun started(): Boolean {
        if(stopped || !received || playing || now()>=authority.expires)return false
        playing=true;return true
    }
    fun completed(): Boolean {
        if(stopped || !playing || now()>=authority.expires)return false
        playing=false;received=false
        if(nextOffset==-1)finished=true else offset=nextOffset
        return true
    }
    fun stop(){stopped=true;playing=false;received=false}
}
