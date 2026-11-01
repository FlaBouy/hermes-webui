package biggy.comms

/** Reply delivery is a persisted state projection, not a fire-and-forget event.
 * The Android adapter sends it ONLY to binding.peer, never a broadcast DataItem. */
data class Delivery(val request: String, val conversation: String, val peer: String,
    val epoch: String, val revision: Long, val state: RequestState, val audio: AudioState,
    val gui: GuiState, val reply: String, val replyHash: String)
interface OutboxStore {
    fun pending(): List<Delivery>
    fun put(value: Delivery)
    fun acknowledge(request: String, revision: Long)
}
class DeliveryOutbox(private val store: OutboxStore, private val now: ()->Long,
    private val send: (String, Delivery)->Unit) {
    private val last = mutableMapOf<String,Long>()
    @Synchronized fun enqueue(d: Delivery) {
        require(d.request.isNotBlank() && d.peer.isNotBlank() && d.revision>0)
        val old=store.pending().firstOrNull{it.request==d.request}
        if(old!=null) {
            require(d.conversation==old.conversation && d.peer==old.peer && d.epoch==old.epoch)
            if(d.revision<old.revision)return
            if(d.revision==old.revision){require(d==old);return}
        }
        store.put(d)
    }
    @Synchronized fun contact(peer: String, authority: Binding) {
        if(peer!=authority.peer || now()>=authority.expires)return
        store.pending().filter { it.peer==peer && it.conversation==authority.conversation && it.epoch==authority.epoch }
            .forEach { d ->
                if(now()-(last[d.request]?:Long.MIN_VALUE/2)>=2000) {
                    last[d.request]=now();send(peer,d)
                }
            }
    }
    @Synchronized fun acknowledged(peer: String, request: String, epoch: String, revision: Long) {
        val d=store.pending().firstOrNull{it.request==request}?:return
        if(d.peer!=peer || d.epoch!=epoch || d.revision!=revision)return
        store.acknowledge(request,revision);last.remove(request)
    }
}
