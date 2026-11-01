package biggy.comms.android

import android.Manifest
import android.app.*
import android.os.*
import android.view.*
import android.widget.*
import android.content.pm.PackageManager
import android.media.MediaPlayer
import android.media.AudioAttributes
import com.google.android.gms.wearable.*
import com.google.android.gms.tasks.Tasks
import biggy.comms.*
import org.json.JSONObject
import java.io.File
import java.util.UUID
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

class WatchActivity:Activity(){
    private val main=Handler(Looper.getMainLooper());private val io=Executors.newSingleThreadExecutor()
    private val deadlines=Executors.newSingleThreadScheduledExecutor()
    private val ownedChannels=java.util.concurrent.ConcurrentHashMap.newKeySet<ChannelClient.Channel>()
    private val messages by lazy{Wearable.getMessageClient(this)}
    private val channels by lazy{Wearable.getChannelClient(this)}
    private val prefs by lazy{getSharedPreferences("biggy-watch-v4",MODE_PRIVATE)}
    private var phone:String?=null;private var binding:Binding?=null;private var offer:JSONObject?=null
    private var turn:JSONObject?=null;private var appForeground=false;private var held=false
    private var pending:String?=null;private var liveRequest:String?=null
    private var player:MediaPlayer?=null;private var audioFile:File?=null
    private var transfer:AudioTransfer?=null;private var playback="";private var playingRequest=""
    private var audioDeadline=0L
    private var lastReady=0L
    private val recorder=Recorder()
    private lateinit var status:TextView;private lateinit var text:TextView;private lateinit var talk:Button
    private lateinit var connect:Button;private lateinit var play:Button;private lateinit var cancel:Button
    private fun valid()=binding?.let{System.currentTimeMillis()<it.expires}==true
    private fun send(kind:String,extra:(JSONObject)->Unit={}) {
        val peer=phone?:return
        val d=JSONObject().put("kind",kind);binding?.let{d.put("epoch",it.epoch)};extra(d)
        messages.sendMessage(peer,Wire.CONTROL,Wire.bytes(d))
    }
    override fun onCreate(state:Bundle?){
        super.onCreate(state);setVolumeControlStream(android.media.AudioManager.STREAM_MUSIC)
        phone=prefs.getString("phone",null)?:getSharedPreferences("appForeground-ptt-link-v1",MODE_PRIVATE).getString("node",null)
        prefs.getString("binding",null)?.let{binding=Wire.binding(JSONObject(it))}
        prefs.getString("turn",null)?.let{turn=JSONObject(it)};pending=prefs.getString("pending",null)
        val content=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;gravity=Gravity.CENTER;setPadding(22,16,22,20)}
        content.addView(TextView(this).apply{text="Biggy";textSize=22f;gravity=Gravity.CENTER})
        status=TextView(this).apply{textSize=16f;gravity=Gravity.CENTER};content.addView(status)
        connect=Button(this).apply{isAllCaps=false;setOnClickListener{
            val o=offer
            if(o!=null){
                val b=Wire.binding(o.getJSONObject("binding"));if(b.expires<=System.currentTimeMillis()){offer=null;render();return@setOnClickListener}
                binding=b;lastReady=0;check(prefs.edit().putString("binding",Wire.binding(b).toString()).putString("phone",phone).putString("approval_pending",o.getString("transaction")).putString("approved_transaction",o.getString("transaction")).commit())
                send("approve"){it.put("transaction",o.getString("transaction")).put("epoch",b.epoch)};offer=null;render()
            }else if(phone!=null)send("renew")else status.text="Open Biggy on your phone and choose this watch"
        }};content.addView(connect)
        talk=Button(this).apply{text="Hold to talk";textSize=21f;isAllCaps=false;minHeight=100
            setOnTouchListener{_,e->when(e.actionMasked){
                MotionEvent.ACTION_DOWN->{
                    if(!isEnabled)false else if(checkSelfPermission(Manifest.permission.RECORD_AUDIO)!=PackageManager.PERMISSION_GRANTED){requestPermissions(arrayOf(Manifest.permission.RECORD_AUDIO),5);true}
                    else{held=true;status.text="Listening… release to send";window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
                        recorder.start{wav->main.post{held=false;if(appForeground&&wav!=null)submit(wav)else render()}};true}
                }
                MotionEvent.ACTION_UP->{if(held){held=false;recorder.finish();true}else false}
                MotionEvent.ACTION_CANCEL->{held=false;recorder.discard();true}
                else->held
            }}
        };content.addView(talk)
        play=Button(this).apply{text="Play reply on phone";isAllCaps=false;setOnClickListener{playReply()}};content.addView(play)
        cancel=Button(this).apply{text="Stop request";isAllCaps=false;setOnClickListener{send("cancel")}};content.addView(cancel)
        text=TextView(this).apply{textSize=17f;setTextIsSelectable(true)};content.addView(text)
        setContentView(ScrollView(this).apply{addView(content)});render()
    }
    private fun submit(wav:ByteArray){
        if(!valid()||pending!=null){render();return}
        val rid=UUID.randomUUID().toString();val b=binding?:return;val peer=phone?:return
        check(prefs.edit().putString("pending",rid).commit());pending=rid;liveRequest=rid;render()
        io.execute{
            var channel:ChannelClient.Channel?=null
            try{
                channel=Tasks.await(channels.openChannel(peer,Wire.RECORDING),10,TimeUnit.SECONDS)
                ownedChannels.add(channel);val owned=channel;deadlines.schedule({channels.close(owned)},20,TimeUnit.SECONDS)
                val h=JSONObject().put("request",rid).put("epoch",b.epoch).put("created",System.currentTimeMillis()).put("sha",BiggyTransport.sha(wav))
                Tasks.await(channels.getOutputStream(channel),10,TimeUnit.SECONDS).use{Wire.write(it,h,wav)}
            }catch(_:Exception){main.post{status.text="Checking the original request; nothing resent";send("status")}}
            finally{channel?.let{ownedChannels.remove(it);channels.close(it)}}
        }
    }
    private fun render(){
        if(!::status.isInitialized)return
        val state=turn?.optString("state","")?:""
        val complete=state=="COMPLETE"
        val phoneSpeaking=turn?.optString("audio") in setOf("REQUESTED","RECEIVED","PLAYING")
        connect.visibility=if(offer!=null||!valid())View.VISIBLE else View.GONE
        connect.text=if(offer!=null)"Approve connection"else if(binding!=null)"Renew voice"else"Connect to Biggy"
        val connected=lastReady>0&&SystemClock.elapsedRealtime()-lastReady<15000
        val audioPending=prefs.getString("audio_pending",null)?.let{JSONObject(it).optString("epoch")==binding?.epoch}==true
        talk.isEnabled=valid()&&connected&&pending==null&&player==null&&transfer==null&&!audioPending&&!phoneSpeaking
        play.visibility=if(complete)View.VISIBLE else View.GONE;play.isEnabled=valid()&&connected&&transfer==null&&player==null&&!audioPending&&!phoneSpeaking
        cancel.visibility=if(pending!=null)View.VISIBLE else View.GONE
        text.text=turn?.optString("reply","")?:""
        status.text=when{offer!=null->"Connect to "+offer!!.getString("title")+"\nVoice until "+java.time.Instant.ofEpochMilli(Wire.binding(offer!!.getJSONObject("binding")).expires);!valid()->"Voice approval required";player!=null->"Biggy speaking on phone…";transfer!=null->"Receiving Biggy voice…";!connected->"Connecting to Biggy…";pending!=null->"Waiting for Biggy · recovering automatically";phoneSpeaking->"Biggy speaking on phone…";complete->when(turn?.optString("audio")){"PLAYED"->"Reply played on phone";"FAILED"->"Audio failed; saved reply retained";else->"Reply saved"};else->"Ready"}
        if(valid()&&connected&&offer==null&&pending==null&&transfer==null&&player==null){
            if(state=="FAILED")status.text="Request not completed · "+turn?.optString("failure","See phone status")
            else if(state=="CANCELLED")status.text="Request cancelled"
            else if(audioPending)status.text="Confirming playback receipt…"
        }
        if(held||pending!=null||transfer!=null||player!=null||phoneSpeaking)window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }
    private val listener=MessageClient.OnMessageReceivedListener{e->
        if(e.path!=Wire.CONTROL)return@OnMessageReceivedListener
        try{val d=Wire.parse(e.data)
            if(phone!=null&&phone!=e.sourceNodeId)return@OnMessageReceivedListener
            if(phone==null&&d.getString("kind")!="offer")return@OnMessageReceivedListener
            main.post{try{if(appForeground)when(d.getString("kind")){
                "offer"->{
                    val b=Wire.binding(d.getJSONObject("binding"));if(b.expires>System.currentTimeMillis()&&b.expires-System.currentTimeMillis()<=3605000){
                        if(reuseWatchApproval(prefs.getString("approved_transaction",null),binding,d.getString("transaction"),b,System.currentTimeMillis())){
                            send("approve"){it.put("transaction",d.getString("transaction")).put("epoch",b.epoch)};return@post
                        }
                        phone=e.sourceNodeId;offer=d;send("received"){it.put("transaction",d.getString("transaction")).put("epoch",b.epoch)};render()
                    }
                }
                "state"->{
                    val b=Wire.binding(d.getJSONObject("binding"));if(binding!=b||!valid())return@post
                    lastReady=SystemClock.elapsedRealtime();check(prefs.edit().remove("approval_pending").commit());render()
                    val revision=d.getLong("revision");if(revision<=prefs.getLong("revision",0))return@post
                    if(d.has("turn")){
                        val next=d.getJSONObject("turn");val rid=Wire.uuid(next.getString("id"))
                        if(pending!=null&&rid!=pending)return@post
                        require(Wire.binding(next.getJSONObject("binding")).conversation==b.conversation)
                        val completed=next.getString("state")=="COMPLETE"
                        if(completed)require(BiggyTransport.sha(next.getString("reply").toByteArray())==next.getString("reply_hash"))
                        turn=next;val edit=prefs.edit().putString("turn",next.toString()).putLong("revision",revision)
                        prefs.getString("audio_pending",null)?.let{raw->val a=JSONObject(raw)
                            if(a.optString("epoch")==b.epoch&&a.optString("request")==rid&&a.optString("playback")==next.optString("playback")&&a.optString("state")==next.optString("audio"))edit.remove("audio_pending")
                        }
                        if(next.getString("state") in setOf("COMPLETE","CANCELLED","FAILED")){pending=null;edit.remove("pending")};check(edit.commit())
                        render()
                        send("state_ack"){it.put("revision",revision)}
                        if(rid==playingRequest&&next.optString("playback")==playback&&next.optString("audio") in setOf("FAILED","PAUSED")){stopAudio();render()}
                        if(completed&&liveRequest==rid){liveRequest=null;playReply()}
                    }
                }
                "stop_audio"->{if(d.optString("playback")==playback)stopAudio();render()}
                "authorization_refused"->{if(binding?.epoch==d.optString("epoch")){stopAudio();binding=binding?.copy(expires=0);binding?.let{check(prefs.edit().putString("binding",Wire.binding(it).toString()).commit())};render()}}
            }}catch(_:Exception){status.text="Reply state could not be verified; original request retained"}}
        }catch(_:Exception){}
    }
    private fun playReply(){
        val t=turn?:return;val b=binding?:return;val peer=phone?:return
        if(!appForeground||!valid()||t.optString("state")!="COMPLETE"||transfer!=null)return
        playingRequest=Wire.uuid(t.getString("id"));playback=UUID.randomUUID().toString()
        if(t.optString("audio") in setOf("REQUESTED","RECEIVED","PLAYING"))return
        send("play"){it.put("request",playingRequest).put("playback",playback)};render()
    }
    private fun audioState(state:AudioState,code:String=""){
        val d=JSONObject().put("kind","audio_state").put("epoch",binding?.epoch).put("request",playingRequest).put("playback",playback).put("state",state.name).put("code",code)
        check(prefs.edit().putString("audio_pending",d.toString()).commit())
        phone?.let{messages.sendMessage(it,Wire.CONTROL,Wire.bytes(d))}
    }
    private fun stopAudio(){player?.release();player=null;audioFile?.delete();audioFile=null;transfer?.stop();transfer=null}
    private val tick=object:Runnable{override fun run(){if(!appForeground)return
        if(!valid()&&transfer!=null){stopAudio()}
        if(transfer!=null&&SystemClock.elapsedRealtime()>audioDeadline){audioState(AudioState.FAILED,"audio_wait_expired");stopAudio()}
        send("hello");if(valid())send("foreground"){it.put("value",true)};render();main.postDelayed(this,5000)
        if(valid())prefs.getString("approval_pending",null)?.let{tx->send("approve"){it.put("transaction",tx)}}
        if(valid())prefs.getString("audio_pending",null)?.let{raw->val d=JSONObject(raw);if(d.optString("epoch")==binding?.epoch)phone?.let{messages.sendMessage(it,Wire.CONTROL,Wire.bytes(d))}}
    }}
    override fun onResume(){super.onResume();appForeground=true;messages.addListener(listener)
        if(phone==null)Wearable.getNodeClient(this).connectedNodes.addOnSuccessListener{nodes->if(appForeground&&phone==null&&nodes.size==1){phone=nodes.single().id;send("hello")}}
        main.post(tick)
    }
    override fun onPause(){appForeground=false;held=false;liveRequest=null;recorder.discard();if(transfer!=null)audioState(AudioState.PAUSED,"backgrounded");stopAudio();ownedChannels.forEach{channels.close(it)};ownedChannels.clear();send("foreground"){it.put("value",false)};messages.removeListener(listener);main.removeCallbacksAndMessages(null);window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON);super.onPause()}
    override fun onDestroy(){io.shutdownNow();deadlines.shutdownNow();super.onDestroy()}
}
