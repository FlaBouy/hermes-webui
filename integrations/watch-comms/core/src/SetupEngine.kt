package biggy.comms

enum class SetupPhase { SELECTED, REQUESTING, OFFER_PENDING, WATCH_RECEIVED, APPROVED, EXPIRED, REVOKED, BLOCKED }
data class Setup(val conversation: String, val title: String, val peer: String,
    val transaction: String, val phase: SetupPhase, val binding: Binding? = null)
interface SetupJournal { fun read(): Setup?; fun commit(value: Setup) }
sealed interface SetupEffect {
    data class RequestGrant(val setup: Setup): SetupEffect
    data class ValidateExisting(val setup: Setup): SetupEffect
    data class DeliverOffer(val setup: Setup): SetupEffect
    data class Ready(val setup: Setup): SetupEffect
}

/** Only connect() is owner initiated. Timers/reconnects may repeat the exact
 * stored transaction, never mint an id or extend an expiry. */
class SetupEngine(private val store: SetupJournal, private val now: ()->Long,
    private val id: ()->String, private val effect: (SetupEffect)->Unit) {
    @Volatile var value = store.read(); private set
    private var lastSend = 0L
    private var attempts = 0
    private fun save(v: Setup) {store.commit(v);value=v}
    @Synchronized fun connect(conversation: String, title: String, peer: String) {
        require(conversation.isNotBlank() && title.isNotBlank() && peer.isNotBlank())
        val old=value
        val same=old?.conversation==conversation && old.peer==peer
        if(same && old.phase in setOf(SetupPhase.REQUESTING,SetupPhase.OFFER_PENDING,SetupPhase.WATCH_RECEIVED)) {
            if(old.binding == null || old.binding.expires>now()){resume();return}
        }
        if(same && old?.phase==SetupPhase.APPROVED && old.binding!=null && old.binding.expires>now()) {
            effect(SetupEffect.ValidateExisting(old));return
        }
        val next=Setup(conversation,title,peer,id(),SetupPhase.REQUESTING)
        save(next);attempts=0;effect(SetupEffect.RequestGrant(next))
    }
    @Synchronized fun offered(transaction: String, binding: Binding) {
        val old=value?:return
        if(old.transaction!=transaction || old.phase!=SetupPhase.REQUESTING)return
        require(binding.conversation==old.conversation && binding.peer==old.peer && binding.expires>now())
        require(binding.expires-now()<=3605000)
        save(old.copy(phase=SetupPhase.OFFER_PENDING,binding=binding));deliver()
    }
    private fun deliver() {
        val s=value?:return
        if(s.phase !in setOf(SetupPhase.OFFER_PENDING,SetupPhase.WATCH_RECEIVED) || s.binding==null)return
        if(s.binding.expires<=now()){save(s.copy(phase=SetupPhase.EXPIRED));return}
        if(attempts>=12 || (lastSend!=0L && now()-lastSend<2000))return
        attempts++;lastSend=now();effect(SetupEffect.DeliverOffer(s))
    }
    @Synchronized fun received(peer: String, transaction: String, epoch: String) {
        val s=value?:return
        if(s.peer!=peer || s.transaction!=transaction || s.binding?.epoch!=epoch || s.binding.expires<=now())return
        if(s.phase==SetupPhase.OFFER_PENDING)save(s.copy(phase=SetupPhase.WATCH_RECEIVED))
    }
    @Synchronized fun approved(peer: String, transaction: String, epoch: String) {
        val s=value?:return
        if(s.peer!=peer || s.transaction!=transaction || s.binding?.epoch!=epoch || s.binding.expires<=now())return
        if(s.phase !in setOf(SetupPhase.OFFER_PENDING,SetupPhase.WATCH_RECEIVED))return
        val approved=s.copy(phase=SetupPhase.APPROVED);save(approved);effect(SetupEffect.Ready(approved))
    }
    @Synchronized fun validated(transaction: String, binding: Binding) {
        val s=value?:return
        if(s.transaction==transaction && s.phase==SetupPhase.APPROVED && s.binding==binding && binding.expires>now())effect(SetupEffect.Ready(s))
    }
    @Synchronized fun revoked() {value?.let{save(it.copy(phase=SetupPhase.REVOKED))}}
    @Synchronized fun refused(transaction: String) {
        val s=value?:return
        if(s.transaction==transaction)save(s.copy(phase=SetupPhase.BLOCKED))
    }
    @Synchronized fun contact(peer: String) {
        val s=value?:return
        if(s.peer!=peer)return
        // A fresh contact can restart a bounded delivery window for the SAME
        // still-valid offer. It never changes the transaction or permission.
        if(attempts>=12 && now()-lastSend>=30000)attempts=0
        resume()
    }
    @Synchronized fun resume() {
        val s=value?:return
        when(s.phase) {
            SetupPhase.REQUESTING -> effect(SetupEffect.RequestGrant(s)) // Same server idempotency nonce.
            SetupPhase.OFFER_PENDING,SetupPhase.WATCH_RECEIVED -> deliver()
            SetupPhase.APPROVED -> if(s.binding!=null&&s.binding.expires>now())effect(SetupEffect.ValidateExisting(s))else save(s.copy(phase=SetupPhase.EXPIRED))
            else -> Unit
        }
    }
}
