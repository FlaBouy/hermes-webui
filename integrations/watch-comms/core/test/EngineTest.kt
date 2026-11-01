import biggy.comms.*
import java.io.File
import java.security.MessageDigest
import java.nio.file.Files

fun digest(b: ByteArray) = MessageDigest.getInstance("SHA-256").digest(b).joinToString("") { "%02x".format(it) }
class Harness {
    var clock = 1000L; var ids = 0
    val dir = Files.createTempDirectory("biggy-comms-test-").toFile()
    val journal = FileJournal(File(dir, "journal"))
    val effects = mutableListOf<Effect>()
    var engine = newEngine()
    fun newEngine() = ConversationEngine(journal, { clock }, { "id-${++ids}" }, ::digest) { effects.add(it) }
    fun setup() { engine.approved(Binding("conversation", "paired-watch", "epoch", 500000)); engine.foreground(true) }
    fun send() = engine.submit(byteArrayOf(1,2,3))
    fun complete(rid: String): Receipt {
        val t = engine.snapshot.turns.getValue(rid)
        return Receipt(rid,t.binding.conversation,t.binding.epoch,t.audioHash,3,RequestState.COMPLETE,"reply",digest("reply".toByteArray()),true)
    }
    fun restart() { engine = newEngine(); engine.reconnect() }
    fun cleanup() { dir.deleteRecursively() }
}
fun main() {
    var count = 0
    fun test(name: String, run: (Harness)->Unit) {
        val h=Harness();try {run(h);count++;println("PASS $name")}finally{h.cleanup()}
    }
    test("persist identity before submit effect") { h ->
        h.setup();val r=h.send();check(h.journal.read().current==r);check(h.effects.filterIsInstance<Effect.Submit>().size==1)
    }
    test("lost submit response follows original identity without resending") { h ->
        h.setup();val r=h.send();h.engine.transportUnknown(r,"timeout");h.clock+=2000;h.engine.tick()
        check(h.effects.filterIsInstance<Effect.Status>().single().turn.id==r)
        check(h.engine.receipt(h.complete(r)));check(h.effects.filterIsInstance<Effect.Submit>().size==1)
    }
    test("restart after submission reconciles original and never submits") { h ->
        h.setup();val r=h.send();h.effects.clear();h.restart()
        check(h.engine.snapshot.turns.getValue(r).state==RequestState.UNCERTAIN)
        check(h.effects.single() is Effect.Status)
        check(h.engine.receipt(h.complete(r)));check(h.effects.none{it is Effect.FetchAudio})
    }
    test("duplicate terminal receipt cannot duplicate playback") { h ->
        h.setup();val r=h.send();check(h.engine.receipt(h.complete(r)));check(!h.engine.receipt(h.complete(r)))
        check(h.effects.filterIsInstance<Effect.FetchAudio>().size==1)
    }
    test("wrong conversation request epoch or audio identity rejected") { h ->
        h.setup();val r=h.send();val receipt=h.complete(r)
        listOf(receipt.copy(conversation="other"),receipt.copy(epoch="other"),receipt.copy(request="other"),receipt.copy(audioHash="other")).forEach { check(!h.engine.receipt(it)) }
        check(h.effects.none{it is Effect.FetchAudio})
    }
    test("noncanonical or wrong reply digest never becomes playback") { h ->
        h.setup();val r=h.send();check(!h.engine.receipt(h.complete(r).copy(canonical=false)))
        check(!h.engine.receipt(h.complete(r).copy(replyHash="wrong")))
    }
    test("audio delivery is not playback completion") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val t=h.engine.snapshot.turns.getValue(r)
        check(!h.engine.audio(r,t.playbackId,AudioState.PLAYED));check(h.engine.audio(r,t.playbackId,AudioState.RECEIVED))
        check(h.engine.snapshot.turns.getValue(r).audio==AudioState.RECEIVED)
        check(h.engine.audio(r,t.playbackId,AudioState.PLAYING));check(h.engine.audio(r,t.playbackId,AudioState.PLAYED))
        check(h.engine.snapshot.turns.getValue(r).gui==GuiState.UNCONFIRMED)
    }
    test("GUI ACK separately bound to request conversation and reply") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r))
        check(!h.engine.presented(r,"other",h.complete(r).replyHash))
        check(h.engine.presented(r,"conversation",h.complete(r).replyHash))
    }
    test("background pauses and retains reply without autoplay on reopen") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));h.engine.foreground(false)
        check(h.engine.snapshot.turns.getValue(r).audio==AudioState.PAUSED)
        h.effects.clear();h.restart();h.engine.foreground(true)
        check(h.effects.none{it is Effect.FetchAudio});check(h.engine.snapshot.turns.getValue(r).reply=="reply")
    }
    test("explicit saved playback never submits model again") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));h.engine.foreground(false);h.restart();h.engine.foreground(true)
        h.effects.clear();h.engine.play(r);check(h.effects.single() is Effect.FetchAudio)
    }
    test("expired grant stops status and audio without extending authority") { h ->
        h.setup();val r=h.send();h.clock=500001;h.effects.clear();h.engine.tick();h.engine.reconnect()
        check(h.effects.isEmpty());check(!h.engine.receipt(h.complete(r)));check(h.engine.snapshot.binding!!.expires==500000L)
    }
    test("revocation stops private audio") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));h.engine.revoked();h.effects.clear()
        h.engine.foreground(true);h.engine.play(r);check(h.effects.isEmpty())
    }
    test("cancellation is pending until canonical cancelled receipt") { h ->
        h.setup();val r=h.send();h.engine.cancel();val t=h.engine.snapshot.turns.getValue(r)
        check(t.state==RequestState.CANCEL_REQUESTED)
        check(!h.engine.receipt(h.complete(r).copy(state=RequestState.WAITING)))
        check(h.engine.receipt(h.complete(r).copy(state=RequestState.CANCELLED)))
        check(h.effects.none{it is Effect.FetchAudio})
    }
    test("unresolved turn blocks second submit") { h ->
        h.setup();h.send();check(runCatching{h.send()}.isFailure);check(h.effects.filterIsInstance<Effect.Submit>().size==1)
    }
    test("second intentional turn after actual playback has distinct identity") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val p=h.engine.snapshot.turns.getValue(r).playbackId
        h.engine.audio(r,p,AudioState.RECEIVED);h.engine.audio(r,p,AudioState.PLAYING);h.engine.audio(r,p,AudioState.PLAYED)
        val next=h.send();check(next!=r);check(h.engine.snapshot.turns.size==2)
    }
    test("crash during audio request recovers paused not stuck preparing") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));h.restart()
        check(h.engine.snapshot.turns.getValue(r).audio==AudioState.PAUSED)
    }
    test("corrupt journal fails closed without clearing old bytes") { h ->
        val f=File(h.dir,"journal");f.writeText("corrupted")
        check(runCatching{h.newEngine()}.isFailure);check(f.readText()=="corrupted")
    }
    test("status checks stop at bounded deadline and resume on reconnect") { h ->
        h.setup();h.send();h.clock+=120001;h.effects.clear();h.engine.tick();check(h.effects.isEmpty())
        h.engine.reconnect();check(h.effects.single() is Effect.Status)
    }
    test("late completion after reopen requires explicit saved playback") { h ->
        h.setup();val r=h.send();h.restart();h.engine.foreground(true);h.effects.clear()
        check(h.engine.receipt(h.complete(r)));check(h.effects.none{it is Effect.FetchAudio})
    }
    test("completion racing cancellation retained without automatic speech") { h ->
        h.setup();val r=h.send();h.engine.cancel();h.effects.clear()
        check(h.engine.receipt(h.complete(r)));check(h.effects.none{it is Effect.FetchAudio})
    }
    test("setup duplicate owner taps preserve one transaction") { h ->
        var saved: Setup?=null;val effects=mutableListOf<SetupEffect>();var ids=0
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        val s=SetupEngine(store,{h.clock},{"setup-${++ids}"}){effects.add(it)}
        s.connect("conversation","Biggy","watch");s.connect("conversation","Biggy","watch")
        check(ids==1);check(effects.filterIsInstance<SetupEffect.RequestGrant>().map{it.setup.transaction}.distinct().size==1)
    }
    test("transport offer receipt does not approve voice") { h ->
        var saved: Setup?=null;val effects=mutableListOf<SetupEffect>()
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        val s=SetupEngine(store,{h.clock},{"setup"}){effects.add(it)}
        s.connect("conversation","Biggy","watch");s.offered("setup",Binding("conversation","watch","epoch",500000))
        s.received("watch","setup","epoch");check(s.value!!.phase==SetupPhase.WATCH_RECEIVED)
        check(effects.none{it is SetupEffect.Ready});s.approved("wrong","setup","epoch")
        check(effects.none{it is SetupEffect.Ready});s.approved("watch","setup","epoch")
        check(effects.filterIsInstance<SetupEffect.Ready>().size==1)
    }
    test("lost setup offer reconnect retains exact expiry and nonce") { h ->
        var saved: Setup?=null;val effects=mutableListOf<SetupEffect>();var ids=0
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        var s=SetupEngine(store,{h.clock},{"setup-${++ids}"}){effects.add(it)}
        s.connect("conversation","Biggy","watch");s.offered("setup-1",Binding("conversation","watch","epoch",500000))
        s=SetupEngine(store,{h.clock},{"setup-${++ids}"}){effects.add(it)};s.resume()
        check(ids==1);check(effects.filterIsInstance<SetupEffect.DeliverOffer>().all{it.setup.binding!!.expires==500000L})
    }
    test("expired pending offer cannot silently renew on reopen") { h ->
        var saved: Setup?=null;val effects=mutableListOf<SetupEffect>();var ids=0
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        val s=SetupEngine(store,{h.clock},{"setup-${++ids}"}){effects.add(it)}
        s.connect("conversation","Biggy","watch");s.offered("setup-1",Binding("conversation","watch","epoch",500000))
        h.clock=500001;effects.clear();s.resume();check(effects.isEmpty());check(s.value!!.phase==SetupPhase.EXPIRED)
        s.connect("conversation","Biggy","watch");check(ids==2);check(effects.single() is SetupEffect.RequestGrant)
    }
    test("revoked offer cannot be approved or resumed") { h ->
        var saved: Setup?=null;val effects=mutableListOf<SetupEffect>()
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        val s=SetupEngine(store,{h.clock},{"setup"}){effects.add(it)}
        s.connect("conversation","Biggy","watch");s.offered("setup",Binding("conversation","watch","epoch",500000))
        s.revoked();effects.clear();s.approved("watch","setup","epoch");s.resume();check(effects.isEmpty())
    }
    test("legacy cancelled and uncertain requests remain byte identical and unbound") { h ->
        val folder=File(h.dir,"legacy");folder.mkdir()
        val epoch="11111111-1111-4111-8111-111111111111"
        val files=listOf("CANCELLED","UNCERTAIN").mapIndexed { i,state ->
            val f=File(folder,"22222222-2222-4222-8222-22222222222$i.receipt")
            java.io.DataOutputStream(f.outputStream()).use{it.writeInt(0x42504a31);it.writeUTF(epoch);it.writeUTF("a".repeat(64));it.writeUTF(state);it.writeLong(3)};f
        }
        val before=files.map{digest(it.readBytes())};val records=LegacyImport.read(folder)
        check(records.map{it.state}==listOf("CANCELLED","UNCERTAIN"));check(files.map{digest(it.readBytes())}==before)
        check(h.effects.isEmpty());check(h.engine.snapshot.turns.isEmpty())
    }
    test("lost reply delivery stays pending until matching remote ACK") { h ->
        val rows=linkedMapOf<String,Delivery>();val sent=mutableListOf<Delivery>()
        val store=object:OutboxStore{
            override fun pending()=rows.values.toList()
            override fun put(value:Delivery){rows[value.request]=value}
            override fun acknowledge(request:String,revision:Long){rows.remove(request)}
        }
        val d=Delivery("request","conversation","watch","epoch",1,RequestState.COMPLETE,AudioState.AVAILABLE,GuiState.UNCONFIRMED,"reply","digest")
        val b=Binding("conversation","watch","epoch",500000)
        var o=DeliveryOutbox(store,{h.clock}){_,v->sent.add(v)};o.enqueue(d);o.contact("watch",b)
        check(rows.size==1);o.acknowledged("wrong","request","epoch",1);check(rows.size==1)
        o=DeliveryOutbox(store,{h.clock}){_,v->sent.add(v)};o.contact("watch",b);check(sent.size==2)
        o.acknowledged("watch","request","epoch",1);check(rows.isEmpty())
    }
    test("outbox does not leak across conversation peer or expired authority") { h ->
        val d=Delivery("request","conversation","watch","epoch",1,RequestState.COMPLETE,AudioState.AVAILABLE,GuiState.UNCONFIRMED,"reply","digest")
        val store=object:OutboxStore{override fun pending()=listOf(d);override fun put(value:Delivery){};override fun acknowledge(request:String,revision:Long){}}
        val sent=mutableListOf<Delivery>();val o=DeliveryOutbox(store,{h.clock}){_,v->sent.add(v)}
        o.contact("watch",Binding("other","watch","epoch",500000))
        o.contact("other",Binding("conversation","watch","epoch",500000))
        o.contact("watch",Binding("conversation","watch","epoch",1000));check(sent.isEmpty())
    }
    test("Austin segments require receipt start and real completion in order") { h ->
        val binding=Binding("conversation","phone","epoch",500000)
        val a=AudioTransfer("request","playback",binding,"replyhash",{h.clock},::digest)
        val b=byteArrayOf(1,2,3)
        val s=AudioSegment("request","playback","epoch","conversation","replyhash",0,4,"austin",digest(b),b)
        check(!a.completed());check(!a.accept("wrong",s));check(!a.accept("phone",s.copy(voice="device_fallback")))
        check(a.accept("phone",s));check(!a.accept("phone",s));check(!a.finished)
        check(a.started());check(a.completed());check(a.offset==4&&!a.finished)
        check(a.accept("phone",s.copy(offset=4,next=-1)));check(a.started());check(a.completed());check(a.finished)
    }
    test("expired or cancelled playback rejects arriving audio") { h ->
        val b=byteArrayOf(1);val binding=Binding("conversation","phone","epoch",500000)
        val s=AudioSegment("request","playback","epoch","conversation","replyhash",0,-1,"austin",digest(b),b)
        val a=AudioTransfer("request","playback",binding,"replyhash",{h.clock},::digest)
        a.stop();check(!a.accept("phone",s));val expired=AudioTransfer("request","playback",binding,"replyhash",{500001L},::digest)
        check(!expired.accept("phone",s))
    }
    test("lost approval ACK retransmits original consent without another prompt") { h ->
        val b=Binding("conversation","watch","epoch",500000)
        check(reuseWatchApproval("tx",b,"tx",b,h.clock))
        check(!reuseWatchApproval("tx",b,"new",b,h.clock))
        check(!reuseWatchApproval("tx",b,"tx",b.copy(expires=600000),h.clock))
        check(!reuseWatchApproval("tx",b,"tx",b,500001))
        check(!reuseWatchApproval(null,null,"tx",b,h.clock))
    }
    test("late watch contact recovers same offer after bounded delivery exhausted") { h ->
        var saved:Setup?=null;val out=mutableListOf<SetupEffect>()
        val store=object:SetupJournal{override fun read()=saved;override fun commit(value:Setup){saved=value}}
        val s=SetupEngine(store,{h.clock},{"tx"}){out.add(it)}
        s.connect("conversation","Biggy","watch");s.offered("tx",Binding("conversation","watch","epoch",500000))
        repeat(15){h.clock+=2000;s.resume()}
        check(out.filterIsInstance<SetupEffect.DeliverOffer>().size==12)
        h.clock+=31000;s.contact("watch")
        check(out.filterIsInstance<SetupEffect.DeliverOffer>().size==13)
        check(out.filterIsInstance<SetupEffect.RequestGrant>().size==1)
        check(s.value!!.binding!!.expires==500000L)
    }
    test("lost intermediate player events do not lose actual completion receipt") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val t=h.engine.snapshot.turns.getValue(r)
        check(!h.engine.playerReceipt("other","epoch",r,t.playbackId,AudioState.PLAYED))
        check(!h.engine.playerReceipt("paired-watch","wrong",r,t.playbackId,AudioState.PLAYED))
        check(!h.engine.playerReceipt("paired-watch","epoch",r,"other",AudioState.PLAYED))
        check(h.engine.playerReceipt("paired-watch","epoch",r,t.playbackId,AudioState.PLAYED))
        check(!h.engine.playerReceipt("paired-watch","epoch",r,t.playbackId,AudioState.FAILED))
        check(h.send()!=r)
    }
    test("terminal failure retains bounded reason instead of returning false ready") { h ->
        h.setup();val r=h.send();check(h.engine.receipt(h.complete(r).copy(state=RequestState.FAILED,detail="runtime_unavailable")))
        check(h.engine.snapshot.turns.getValue(r).failure=="runtime_unavailable")
        check(h.effects.none{it is Effect.FetchAudio})
    }
    test("destroyed service callback cannot overwrite recovered journal") { h ->
        h.setup();val r=h.send();val old=h.engine;val life=Lifetime();life.close();h.restart()
        val before=h.journal.read();check(!life.apply{old.receipt(h.complete(r))});check(h.journal.read()==before)
        check(h.effects.filterIsInstance<Effect.Submit>().size==1)
    }
    test("same phone playback identity never repeats after completion") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val t=h.engine.snapshot.turns.getValue(r)
        check(h.engine.audio(r,t.playbackId,AudioState.RECEIVED));check(h.engine.audio(r,t.playbackId,AudioState.PLAYING));check(h.engine.audio(r,t.playbackId,AudioState.PLAYED))
        val n=h.effects.filterIsInstance<Effect.FetchAudio>().size;h.engine.play(r,t.playbackId)
        check(h.effects.filterIsInstance<Effect.FetchAudio>().size==n)
        h.engine.play(r,"explicit-new-play");check(h.effects.filterIsInstance<Effect.FetchAudio>().size==n+1)
    }
    test("phone completion needs local received then started then completed") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val t=h.engine.snapshot.turns.getValue(r)
        check(!h.engine.audio(r,t.playbackId,AudioState.PLAYED));check(h.engine.audio(r,t.playbackId,AudioState.RECEIVED));check(!h.engine.audio(r,t.playbackId,AudioState.PLAYED))
        check(h.engine.audio(r,t.playbackId,AudioState.PLAYING));check(h.engine.audio(r,t.playbackId,AudioState.PLAYED));check(h.send()!=r)
    }
    test("phone playback cannot finish after owner foreground ends") { h ->
        h.setup();val r=h.send();h.engine.receipt(h.complete(r));val t=h.engine.snapshot.turns.getValue(r)
        h.engine.audio(r,t.playbackId,AudioState.RECEIVED);h.engine.audio(r,t.playbackId,AudioState.PLAYING);h.engine.foreground(false)
        check(h.engine.snapshot.turns.getValue(r).audio==AudioState.PAUSED);check(!h.engine.audio(r,t.playbackId,AudioState.PLAYED))
        h.restart();check(h.engine.snapshot.turns.getValue(r).audio==AudioState.PAUSED)
    }
    println("$count scenarios passed; no devices, providers, grants or production services used")
}
