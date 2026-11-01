package biggy.comms.android

import android.app.*
import android.content.*
import android.os.*
import com.google.android.gms.wearable.*
import com.google.android.gms.tasks.Tasks
import biggy.comms.*
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/** Android lifetime adapter. Durable state belongs to the new engines, not UI. */
class PhoneService: Service() {
    companion object {
        @Volatile var running: PhoneService?=null;private set
        @Volatile var status="Open Biggy to connect";private set
        fun start(c:Context){c.startForegroundService(Intent(c,PhoneService::class.java))}
    }
    private val main=Handler(Looper.getMainLooper())
    private val network=Executors.newSingleThreadExecutor()
    private val audioIo=Executors.newSingleThreadExecutor()
    private val metadataIo=Executors.newSingleThreadExecutor()
    private val statusBusy=java.util.concurrent.atomic.AtomicBoolean(false)
    private val setupBusy=java.util.concurrent.atomic.AtomicBoolean(false)
    private val readyEvidence=java.util.concurrent.ConcurrentHashMap.newKeySet<String>()
    private var phonePlayer:PhoneReplyPlayer?=null
    private val channelIo=Executors.newSingleThreadExecutor()
    private val deadlines=Executors.newSingleThreadScheduledExecutor()
    private val ownedChannels=java.util.concurrent.ConcurrentHashMap.newKeySet<ChannelClient.Channel>()
    private val api=BiggyTransport()
    private val lifetime=Lifetime()
    private lateinit var engine:ConversationEngine
    private lateinit var setup:SetupEngine
    private val messages by lazy { Wearable.getMessageClient(this) }
    private val channels by lazy { Wearable.getChannelClient(this) }
    @Volatile private var stopped=false
    private var lastContact=0L
    private var legacyRequestIds:Set<String> = emptySet()
    private var turnWake:PowerManager.WakeLock?=null
    @Volatile private var verifiedEpoch:String?=null
    private fun report(s:String){if(running===this&&!stopped)status=s.take(256)}
    private fun send(peer:String,d:JSONObject){if(!stopped)messages.sendMessage(peer,Wire.CONTROL,Wire.bytes(d))}
    @Synchronized private fun publish(){
        if(stopped)return
        val a=engine.snapshot.binding?:return
        if(engine.snapshot.revoked||System.currentTimeMillis()>=a.expires||verifiedEpoch!=a.epoch)return
        val t=engine.snapshot.current?.let{engine.snapshot.turns[it]}
        val p=getSharedPreferences("comms-delivery-v4",MODE_PRIVATE)
        val revision=p.getLong("revision",0)+1;check(p.edit().putLong("revision",revision).commit())
        send(a.peer,JSONObject().put("kind","state").put("revision",revision).put("binding",Wire.binding(a)).also{if(t!=null)it.put("turn",Wire.turn(t))})
    }
    override fun onBind(intent:Intent?)=null
    override fun onCreate(){
        super.onCreate();running=this
        val journal=FileJournal(File(noBackupFilesDir,"comms-v4/conversation.bin"))
        engine=ConversationEngine(journal,System::currentTimeMillis,{UUID.randomUUID().toString()},BiggyTransport::sha,false){effect(it)}
        // Preserve legacy files. No legacy request is auto-imported under a guessed conversation.
        legacyRequestIds=LegacyImport.read(File(noBackupFilesDir,"ptt-receipts")).map{it.request}.toSet()
        val p=getSharedPreferences("comms-setup-v4",MODE_PRIVATE)
        val store=object:SetupJournal{
            override fun read():Setup? {
                val text=p.getString("setup",null)?:return null;val d=JSONObject(text)
                return Setup(d.getString("conversation"),d.getString("title"),d.getString("peer"),d.getString("transaction"),SetupPhase.valueOf(d.getString("phase")),if(d.has("binding"))Wire.binding(d.getJSONObject("binding"))else null)
            }
            override fun commit(value:Setup){
                val d=JSONObject().put("conversation",value.conversation).put("title",value.title).put("peer",value.peer).put("transaction",value.transaction).put("phase",value.phase.name)
                value.binding?.let{d.put("binding",Wire.binding(it))};check(p.edit().putString("setup",d.toString()).commit())
            }
        }
        setup=SetupEngine(store,System::currentTimeMillis,{UUID.randomUUID().toString()}){setupEffect(it)}
    }
    override fun onStartCommand(intent:Intent?,flags:Int,startId:Int):Int {
        val nm=getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel("biggy-comms","Biggy connection",NotificationManager.IMPORTANCE_LOW))
        val open=PendingIntent.getActivity(this,0,Intent(this,PhoneActivity::class.java),PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT)
        startForeground(71,Notification.Builder(this,"biggy-comms").setSmallIcon(android.R.drawable.stat_notify_sync).setContentTitle("Biggy phone and watch").setContentText("Conversation relay enabled").setContentIntent(open).setOngoing(true).build(),android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_CONNECTED_DEVICE)
        messages.addListener(listener);channels.registerChannelCallback(channelCallback)
        main.removeCallbacks(tick);main.post(tick);setup.resume();engine.reconnect()
        return START_STICKY
    }
    fun receivedReply():String {val s=engine.snapshot;val t=s.current?.let{s.turns[it]};return if(t?.state==RequestState.COMPLETE)t.reply else ""}
    fun connect(conversation:String,title:String,peer:String){setup.connect(conversation,title,peer)}
    private fun awake(milliseconds:Long):PowerManager.WakeLock = getSystemService(PowerManager::class.java)
        .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK,"Biggy:comms-work").apply{setReferenceCounted(false);acquire(milliseconds)}
    @Synchronized private fun releaseTurnWake(){turnWake?.let{if(it.isHeld)it.release()};turnWake=null}
    private fun accept(r:Receipt){lifetime.apply{engine.receipt(r);if(engine.snapshot.turns[r.request]?.state in setOf(RequestState.COMPLETE,RequestState.CANCELLED,RequestState.FAILED))releaseTurnWake()}}
    private fun setupEffect(e:SetupEffect){
        when(e){
            is SetupEffect.RequestGrant -> {if(!setupBusy.compareAndSet(false,true))return;network.execute{
                try {
                    val s=e.setup
                    val d=api.json("renew",JSONObject().put("session_id",s.conversation).put("watch_node",s.peer).put("renewal_request_id",s.transaction))
                    if(stopped)return@execute
                    require(d.getString("profile")=="biggy")
                    lifetime.apply{setup.offered(s.transaction,Binding(d.getString("conversation"),s.peer,d.getString("epoch"),d.getLong("expires_at_ms")))}
                }catch(x:Exception){lifetime.apply{if(x is TransportFailure&&x.status in setOf(400,401,403,410))setup.refused(e.setup.transaction)};report("Connection request unconfirmed; same saved setup retained")}finally{setupBusy.set(false)}
            }}
            is SetupEffect.ValidateExisting -> {if(!setupBusy.compareAndSet(false,true))return;network.execute{
                try {val s=e.setup;val b=s.binding?:return@execute
                    val d=api.json("resume",JSONObject().put("epoch",b.epoch).put("session_id",b.conversation).put("watch_node",b.peer))
                    if(stopped)return@execute
                    require(d.getString("profile")=="biggy" && d.getString("conversation")==b.conversation && d.getString("epoch")==b.epoch && d.getLong("expires_at_ms")==b.expires)
                    lifetime.apply{setup.validated(s.transaction,b)}
                }catch(x:Exception){
                    if(x is TransportFailure&&x.status in setOf(401,403,410)){
                        lifetime.apply{val b=e.setup.binding;verifiedEpoch=null;setup.revoked();engine.revoked()
                        if(b!=null)send(b.peer,JSONObject().put("kind","authorization_refused").put("epoch",b.epoch))}
                    };report("Saved connection not verified; no authorization extended")
                }finally{setupBusy.set(false)}
            }}
            is SetupEffect.DeliverOffer -> {
                val s=e.setup;report("Waiting for watch approval: ${s.title}")
                send(s.peer,JSONObject().put("kind","offer").put("transaction",s.transaction).put("title",s.title).put("binding",Wire.binding(s.binding!!)))
            }
            is SetupEffect.Ready -> {verifiedEpoch=e.setup.binding!!.epoch;engine.approved(e.setup.binding);report("Connected to ${e.setup.title}");publish()}
        }
    }
    private fun effect(e:Effect){
        when(e){
            is Effect.Submit -> network.execute{
                try{if(!stopped)accept(api.submit(e.turn,e.audio,System.currentTimeMillis()))}
                catch(x:Exception){lifetime.apply{engine.transportUnknown(e.turn.id,failure(x))}}finally{publish()}
            }
            is Effect.Status -> {if(!statusBusy.compareAndSet(false,true))return;network.execute{
                try{if(stopped)return@execute;val t=engine.snapshot.turns[e.turn.id]?:return@execute;accept(api.status(t,e.authority))}
                catch(x:Exception){lifetime.apply{engine.transportUnknown(e.turn.id,failure(x))}}finally{statusBusy.set(false);publish()}
            }}
            is Effect.Cancel -> network.execute{
                try{if(!stopped)accept(api.cancel(e.turn,e.authority))}catch(x:Exception){lifetime.apply{engine.transportUnknown(e.turn.id,failure(x))}}finally{publish()}
            }
            is Effect.FetchAudio -> main.post{startPhoneReply(e.turn,e.authority)}
            is Effect.Present -> {report("Biggy replied; waiting for audio and GUI acknowledgments");evidence(e.turn,"ready","reply_ready");publish()}
            is Effect.StopAudio -> {main.post{phonePlayer?.close();phonePlayer=null};engine.snapshot.binding?.let{
                send(it.peer,JSONObject().put("kind","stop_audio").put("request",e.request).put("playback",e.playback))
                engine.snapshot.turns[e.request]?.let{t->evidence(t,"paused","foreground_ended")}
            }}
        }
    }
    private fun failure(e:Exception)=if(e is TransportFailure)"${e.boundary}_${e.status}"else"transport_unconfirmed"
    private fun evidence(t:Turn,stage:String,code:String){
        val b=engine.snapshot.binding?:return
        val key=t.id+":"+b.epoch
        val saved=getSharedPreferences("comms-evidence-v4",MODE_PRIVATE)
        if(stage=="ready"&&(saved.getBoolean("ready_"+key,false)||!readyEvidence.add(key)))return
        metadataIo.execute{try{
            if(stopped)return@execute
            val p=getSharedPreferences("comms-evidence-v4",MODE_PRIVATE)
            val sequence=p.getLong(t.id,0)+1;check(p.edit().putLong(t.id,sequence).commit())
            api.json("playback",JSONObject().put("request_id",t.id).put("current_epoch",b.epoch).put("sequence",sequence)
                .put("stage",stage).put("code",code).put("voice",if(t.playbackId.isEmpty())"unknown"else"biggy_austin").put("playback_id",t.playbackId))
            if(stage=="ready")check(p.edit().putBoolean("ready_"+key,true).commit())
        }catch(_:Exception){report("Playback / GUI evidence not acknowledged; result retained")}finally{if(stage=="ready")readyEvidence.remove(key)}}
    }
    private fun startPhoneReply(t:Turn,b:Binding){
        phonePlayer?.close()
        fun allowed():Boolean {
            val current=engine.snapshot.turns[t.id]
            return !stopped&&!engine.snapshot.revoked&&engine.snapshot.binding==b&&verifiedEpoch==b.epoch&&
                System.currentTimeMillis()<b.expires&&current?.playbackId==t.playbackId&&
                current.audio in setOf(AudioState.REQUESTED,AudioState.RECEIVED,AudioState.PLAYING)
        }
        if(!allowed())return
        lateinit var owner:PhoneReplyPlayer
        owner=PhoneReplyPlayer(this,main,::allowed,{offset->audioIo.execute{
            val wake=awake(75000)
            try{
                if(!allowed())return@execute
                val a=api.audio(t,b,offset)
                val segment=AudioSegment(t.id,t.playbackId,b.epoch,b.conversation,t.replyHash,offset,a.next,a.voice,BiggyTransport.sha(a.bytes),a.bytes)
                main.post{if(phonePlayer===owner)owner.segment(segment)}
            }catch(_:Exception){main.post{if(phonePlayer===owner)owner.fail("phone_audio_transport")}}
            finally{if(wake.isHeld)wake.release()}
        }},{stage,code->
            lifetime.apply{
                if(engine.audio(t.id,t.playbackId,stage,code)){
                    val label=when(stage){AudioState.RECEIVED->"preparing";AudioState.PLAYING->"playing";AudioState.PLAYED->"completed";AudioState.PAUSED->"paused";else->"failed"}
                    evidence(engine.snapshot.turns.getValue(t.id),label,"phone_"+stage.name.lowercase())
                    report(when(stage){AudioState.PLAYING->"Biggy speaking on phone";AudioState.PLAYED->"Reply received · phone playback completed";AudioState.FAILED->"Reply received · phone audio unavailable";AudioState.PAUSED->"Reply received · phone audio paused";else->"Reply received · preparing phone audio"})
                }
            };publish()
        })
        phonePlayer=owner;owner.begin(t,b)
    }
    private val listener=MessageClient.OnMessageReceivedListener{event->
        if(event.path!=Wire.CONTROL||stopped)return@OnMessageReceivedListener
        try {
            val d=Wire.parse(event.data);val s=setup.value?:return@OnMessageReceivedListener
            if(event.sourceNodeId!=s.peer)return@OnMessageReceivedListener
            when(d.getString("kind")){
                "hello"->{lastContact=System.currentTimeMillis();setup.contact(event.sourceNodeId);publish()}
                "received"->setup.received(event.sourceNodeId,d.getString("transaction"),d.getString("epoch"))
                "approve"->{setup.approved(event.sourceNodeId,d.getString("transaction"),d.getString("epoch"));publish()}
                "renew"->setup.connect(s.conversation,s.title,s.peer)
                else -> {
                    val b=engine.snapshot.binding?:return@OnMessageReceivedListener
                    require(!engine.snapshot.revoked&&System.currentTimeMillis()<b.expires&&d.getString("epoch")==b.epoch)
                    lastContact=System.currentTimeMillis()
                    when(d.getString("kind")){
                        "foreground"->{engine.foreground(d.getBoolean("value"));if(d.getBoolean("value"))engine.reconnect()}
                        "status"->{engine.reconnect();publish()}
                        "state_ack"->{
                            val p=getSharedPreferences("comms-delivery-v4",MODE_PRIVATE);val r=d.getLong("revision")
                            if(r in (p.getLong("ack",0)+1)..p.getLong("revision",0))check(p.edit().putLong("ack",r).commit())
                        }
                        "cancel"->engine.cancel()
                        "play"->{engine.foreground(true);engine.play(Wire.uuid(d.getString("request")),Wire.uuid(d.getString("playback")))}
                        // Phone is the only player. Legacy watch audio callbacks cannot
                        // advance playback truth or trigger a second audio destination.
                        "next_audio","audio_received","audio_state"->Unit
                    }
                }
            }
        }catch(x:Exception){report("Frame refused; conversation retained")}
    }
    private val channelCallback=object:ChannelClient.ChannelCallback(){
        override fun onChannelOpened(ch:ChannelClient.Channel){
            if(ch.path!=Wire.RECORDING)return
            ownedChannels.add(ch);deadlines.schedule({channels.close(ch)},20,TimeUnit.SECONDS)
            channelIo.execute{
                try {
                    val b=engine.snapshot.binding?:error("not_approved")
                    require(ch.nodeId==b.peer&&!engine.snapshot.revoked&&System.currentTimeMillis()<b.expires)
                    val (d,wav)=Tasks.await(channels.getInputStream(ch),10,TimeUnit.SECONDS).use{Wire.read(it)}
                    require(d.getString("epoch")==b.epoch&&d.getString("sha")==BiggyTransport.sha(wav))
                    require(System.currentTimeMillis()-d.getLong("created") in -5000..120000)
                    val rid=Wire.uuid(d.getString("request"))
                    require(rid !in legacyRequestIds){"legacy_request_never_resubmitted"}
                    val old=engine.snapshot.turns[rid]
                    if(old!=null){require(old.audioHash==BiggyTransport.sha(wav)&&old.binding.epoch==b.epoch);engine.reconnect();publish()}
                    else{lifetime.apply{releaseTurnWake();turnWake=awake(120000);engine.foreground(true);engine.submit(wav,rid);publish()}}
                }catch(x:Exception){report("Recording not confirmed; retained request must be checked, never resent")}
                finally{ownedChannels.remove(ch);channels.close(ch)}
            }
        }
    }
    private val tick=object:Runnable{override fun run(){if(stopped)return
        if(lastContact>0 && System.currentTimeMillis()-lastContact>15000)engine.foreground(false)
        if(setup.value?.phase in setOf(SetupPhase.OFFER_PENDING,SetupPhase.WATCH_RECEIVED))setup.resume()
        engine.tick();main.postDelayed(this,2000)
    }}
    override fun onDestroy(){engine.foreground(false);phonePlayer?.close();phonePlayer=null;lifetime.close();stopped=true;running=null;releaseTurnWake();ownedChannels.forEach{channels.close(it)};ownedChannels.clear();deadlines.shutdownNow();main.removeCallbacksAndMessages(null);messages.removeListener(listener);channels.unregisterChannelCallback(channelCallback);network.shutdownNow();audioIo.shutdownNow();metadataIo.shutdownNow();channelIo.shutdownNow();super.onDestroy()}
}
