package biggy.comms

/** No Activity, network, Android or global singleton owns conversation truth. */
data class Binding(val conversation: String, val peer: String, val epoch: String, val expires: Long)
enum class RequestState { RESERVED, WAITING, UNCERTAIN, COMPLETE, CANCEL_REQUESTED, CANCELLED, FAILED }
enum class AudioState { NONE, AVAILABLE, REQUESTED, RECEIVED, PLAYING, PLAYED, PAUSED, FAILED }
enum class GuiState { UNCONFIRMED, PRESENTED }
data class Turn(
    val id: String, val binding: Binding, val audioHash: String,
    val state: RequestState = RequestState.RESERVED, val sequence: Long = 0,
    val reply: String = "", val replyHash: String = "",
    val audio: AudioState = AudioState.NONE, val playbackId: String = "",
    val gui: GuiState = GuiState.UNCONFIRMED, val failure: String = ""
)
data class Snapshot(val binding: Binding? = null, val revoked: Boolean = false,
    val current: String? = null, val turns: Map<String, Turn> = emptyMap())
interface Journal { fun read(): Snapshot; fun commit(snapshot: Snapshot) }
data class Receipt(val request: String, val conversation: String, val epoch: String,
    val audioHash: String, val sequence: Long, val state: RequestState,
    val reply: String = "", val replyHash: String = "", val canonical: Boolean = false, val detail: String = "")

sealed interface Effect {
    data class Submit(val turn: Turn, val audio: ByteArray): Effect
    data class Status(val turn: Turn, val authority: Binding): Effect
    data class Cancel(val turn: Turn, val authority: Binding): Effect
    data class FetchAudio(val turn: Turn, val authority: Binding): Effect
    data class Present(val turn: Turn): Effect
    data class StopAudio(val request: String, val playback: String): Effect
}

/** Effects are emitted only after durable state commit. Each adapter reports its
 * own ACK. Submit is never emitted by recovery, timer, reconnect or a callback. */
class ConversationEngine(private val journal: Journal, private val now: () -> Long,
    private val id: () -> String, private val hash: (ByteArray) -> String,
    private val automaticPlayback: Boolean = true, private val effects: (Effect) -> Unit) {
    @Volatile var snapshot: Snapshot = journal.read(); private set
    private var foreground = false
    private var nextStatus = 0L
    private var statusDeadline = 0L
    private var liveTurn: String? = null
    init {
        val recovered = snapshot.copy(turns = snapshot.turns.mapValues { (_, t) ->
            t.copy(state = if(t.state == RequestState.RESERVED) RequestState.UNCERTAIN else t.state,
                audio = if(t.audio in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)) AudioState.PAUSED else t.audio)
        })
        if(recovered != snapshot) { journal.commit(recovered); snapshot = recovered }
    }
    private fun save(s: Snapshot) { journal.commit(s); snapshot = s }
    private fun update(t: Turn) = save(snapshot.copy(turns = snapshot.turns + (t.id to t)))
    private fun current() = snapshot.current?.let { snapshot.turns[it] }
    private fun authority(t: Turn? = null): Binding? = snapshot.binding?.takeIf {
        !snapshot.revoked && now() < it.expires &&
            (t == null || (it.conversation == t.binding.conversation && it.peer == t.binding.peer))
    }
    private fun terminal(t: Turn) = t.state in setOf(RequestState.COMPLETE, RequestState.CANCELLED, RequestState.FAILED)
    private fun emit(e: Effect) { effects(e) } // Adapter exceptions never cause a resend.

    @Synchronized fun approved(binding: Binding) {
        require(binding.conversation.isNotBlank() && binding.peer.isNotBlank() && binding.epoch.isNotBlank())
        require(binding.expires > now())
        val pending = current()?.takeUnless(::terminal)
        require(pending == null || (pending.binding.conversation == binding.conversation && pending.binding.peer == binding.peer))
        save(snapshot.copy(binding = binding, revoked = false))
        reconnect()
    }
    @Synchronized fun revoked() {
        save(snapshot.copy(revoked = true)); foreground(false)
    }
    @Synchronized fun foreground(value: Boolean) {
        foreground = value
        if(!value) liveTurn = null
        val t = current() ?: return
        if (!value && t.audio in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)) {
            update(t.copy(audio = AudioState.PAUSED, failure = "backgrounded"))
            emit(Effect.StopAudio(t.id, t.playbackId))
        }
    }
    @Synchronized fun submit(audio: ByteArray, requestIdentity: String? = null): String {
        check(foreground) { "recording_requires_foreground" }
        val binding = authority() ?: error("approval_required")
        val old = current()
        check(old == null || terminal(old)) { "previous_request_unresolved" }
        check(old?.audio !in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)) { "reply_in_progress" }
        require(audio.isNotEmpty())
        val turn = Turn(requestIdentity ?: id(), binding, hash(audio))
        require(!snapshot.turns.containsKey(turn.id))
        save(snapshot.copy(current = turn.id, turns = snapshot.turns + (turn.id to turn)))
        liveTurn = turn.id
        nextStatus = now() + 1000; statusDeadline = minOf(now() + 120000, binding.expires)
        emit(Effect.Submit(turn, audio.copyOf()))
        return turn.id
    }
    @Synchronized fun transportUnknown(request: String, code: String) {
        val t = snapshot.turns[request] ?: return
        if (terminal(t)) return
        update(t.copy(state = if(t.state == RequestState.CANCEL_REQUESTED) t.state else RequestState.UNCERTAIN,
            failure = code.take(80)))
        // Existing scheduled status reads continue. Never submit again.
    }
    @Synchronized fun receipt(r: Receipt): Boolean {
        val t = snapshot.turns[r.request] ?: return false
        if (authority(t) == null || r.conversation != t.binding.conversation || r.epoch != t.binding.epoch ||
            r.audioHash != t.audioHash || r.sequence <= t.sequence || terminal(t)) return false
        if (r.state !in setOf(RequestState.WAITING, RequestState.COMPLETE, RequestState.CANCEL_REQUESTED,
                RequestState.CANCELLED, RequestState.FAILED, RequestState.UNCERTAIN)) return false
        if (t.state == RequestState.CANCEL_REQUESTED && r.state == RequestState.WAITING) return false
        if (r.state == RequestState.COMPLETE && (!r.canonical || r.reply.isBlank() ||
                    r.reply.toByteArray().size > 10000 || hash(r.reply.toByteArray()) != r.replyHash)) return false
        val updated = t.copy(state = r.state, sequence = r.sequence,
            reply = if(r.state == RequestState.COMPLETE) r.reply else t.reply,
            replyHash = if(r.state == RequestState.COMPLETE) r.replyHash else t.replyHash,
            audio = if(r.state == RequestState.COMPLETE) AudioState.AVAILABLE else t.audio,
            failure = if(r.state in setOf(RequestState.FAILED,RequestState.UNCERTAIN))r.detail.take(80)else "")
        update(updated)
        if (r.state == RequestState.COMPLETE) {
            emit(Effect.Present(updated))
            // Only the live foreground turn may automatically speak its first reply.
            if(automaticPlayback && foreground && liveTurn == t.id && snapshot.current == t.id) play(t.id)
        }
        return true
    }
    @Synchronized fun tick() {
        val t = current() ?: return
        val a = authority(t)
        if(a == null) {
            if(t.audio in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)) {
                update(t.copy(audio = AudioState.PAUSED, failure = "approval_required"))
                emit(Effect.StopAudio(t.id, t.playbackId))
            }
            return
        }
        if(!terminal(t) && now() >= nextStatus && now() < statusDeadline) {
            nextStatus = now() + 2000
            emit(Effect.Status(t, a))
        }
    }
    @Synchronized fun reconnect() {
        val t = current() ?: return
        val a = authority(t) ?: return
        if(!terminal(t)) {
            statusDeadline = minOf(now() + 120000, a.expires); nextStatus = now() + 2000
            emit(Effect.Status(t, a))
        } else if(t.state == RequestState.COMPLETE && t.gui != GuiState.PRESENTED) emit(Effect.Present(t))
        // Reopening/reconnecting does not play private audio or renew permission.
    }
    @Synchronized fun cancel() {
        val t = current() ?: return
        if(terminal(t)) return
        val a = authority(t) ?: return
        liveTurn = null
        update(t.copy(state = RequestState.CANCEL_REQUESTED))
        emit(Effect.Cancel(snapshot.turns.getValue(t.id), a))
    }
    @Synchronized fun play(request: String, playbackIdentity: String? = null) {
        val t = snapshot.turns[request] ?: return
        if(!foreground || t.state != RequestState.COMPLETE ||
            t.audio in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)) return
        if(playbackIdentity != null && playbackIdentity == t.playbackId) return
        val a = authority(t) ?: return
        val p = t.copy(audio = AudioState.REQUESTED, playbackId = playbackIdentity ?: id(), failure = "")
        update(p); emit(Effect.FetchAudio(p, a))
    }
    @Synchronized fun audio(request: String, playback: String, stage: AudioState, code: String = ""): Boolean {
        val t = snapshot.turns[request] ?: return false
        if(playback != t.playbackId || playback.isBlank() || authority(t) == null || !foreground) return false
        val valid = when(stage) {
            AudioState.RECEIVED -> t.audio == AudioState.REQUESTED
            AudioState.PLAYING -> t.audio == AudioState.RECEIVED
            AudioState.PLAYED -> t.audio == AudioState.PLAYING
            AudioState.PAUSED, AudioState.FAILED -> t.audio in setOf(AudioState.REQUESTED, AudioState.RECEIVED, AudioState.PLAYING)
            else -> false
        }
        if(!valid) return false
        update(t.copy(audio = stage, failure = code.take(80))); return true
    }
    @Synchronized fun presented(request: String, conversation: String, replyHash: String): Boolean {
        val t = snapshot.turns[request] ?: return false
        if(t.state != RequestState.COMPLETE || t.binding.conversation != conversation || t.replyHash != replyHash) return false
        update(t.copy(gui = GuiState.PRESENTED)); return true
    }
    /** Remote player receipts are stronger than intermediate transport events.
     * Lost RECEIVED/PLAYING messages must not discard an actual player-completed
     * receipt. Only the bound watch, current epoch and exact playback may report it. */
    @Synchronized fun playerReceipt(peer: String, epoch: String, request: String,
        playback: String, stage: AudioState, code: String = ""): Boolean {
        val t=snapshot.turns[request]?:return false
        val a=authority(t)?:return false
        if(a.peer!=peer || a.epoch!=epoch || t.playbackId!=playback || playback.isBlank() ||
            t.state!=RequestState.COMPLETE || t.audio==AudioState.PLAYED)return false
        val allowed=when(stage){
            AudioState.RECEIVED -> t.audio==AudioState.REQUESTED
            AudioState.PLAYING -> t.audio in setOf(AudioState.REQUESTED,AudioState.RECEIVED)
            AudioState.PLAYED -> t.audio in setOf(AudioState.REQUESTED,AudioState.RECEIVED,AudioState.PLAYING,AudioState.PAUSED,AudioState.FAILED)
            AudioState.PAUSED,AudioState.FAILED -> t.audio in setOf(AudioState.REQUESTED,AudioState.RECEIVED,AudioState.PLAYING)
            else -> false
        }
        if(!allowed)return false
        update(t.copy(audio=stage,failure=code.take(80)));return true
    }
}
