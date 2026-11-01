package biggy.comms.android

import android.Manifest
import android.app.*
import android.os.*
import android.content.Intent
import android.content.pm.PackageManager
import android.widget.*
import com.google.android.gms.wearable.Wearable
import java.util.concurrent.Executors

class PhoneActivity:Activity(){
    private val main=Handler(Looper.getMainLooper())
    private val io=Executors.newSingleThreadExecutor()
    private lateinit var reply:TextView
    private lateinit var status:TextView
    private lateinit var connect:Button
    private var selecting=false
    private var foreground=false
    private var chooser:AlertDialog?=null
    override fun onCreate(state:Bundle?){
        super.onCreate(state)
        val content=LinearLayout(this).apply{orientation=LinearLayout.VERTICAL;setPadding(28,40,28,28)}
        content.addView(TextView(this).apply{text="Biggy · Phone & Watch";textSize=26f})
        status=TextView(this).apply{textSize=18f;setPadding(0,28,0,28)};content.addView(status)
        reply=TextView(this).apply{textSize=18f;setPadding(0,12,0,24);setTextIsSelectable(true)};content.addView(reply)
        connect=Button(this).apply{text="Connect to Biggy";isAllCaps=false;setOnClickListener{startConnection(false)}};content.addView(connect)
        content.addView(Button(this).apply{text="Choose conversation / watch";isAllCaps=false;setOnClickListener{startConnection(true)}})
        content.addView(Button(this).apply{text="Health";isAllCaps=false;setOnClickListener{startActivity(Intent(this@PhoneActivity,local.biggy.health.HealthConnectActivity::class.java))}})
        content.addView(TextView(this).apply{text="Approve the named conversation on your watch, then hold to talk there. Biggy replies aloud on this phone. Connection recovery preserves the same request and conversation.";textSize=16f})
        setContentView(ScrollView(this).apply{addView(content)})
    }
    private fun startConnection(change:Boolean){
        if(selecting)return
        if(Build.VERSION.SDK_INT>=31&&checkSelfPermission(Manifest.permission.BLUETOOTH_CONNECT)!=PackageManager.PERMISSION_GRANTED){requestPermissions(arrayOf(Manifest.permission.BLUETOOTH_CONNECT),41);return}
        PhoneService.start(this)
        selecting=true;connect.isEnabled=false;status.text="Finding your saved conversation and paired watch…"
        io.execute{
            try{
                val data=BiggyTransport().json("conversations").getJSONArray("conversations")
                val choices=(0 until data.length()).map{data.getJSONObject(it).let{d->d.getString("session_id") to d.getString("title")}}
                require(choices.isNotEmpty())
                main.post{if(foreground){
                    val old=getSharedPreferences("foreground-ptt-link-v1",MODE_PRIVATE)
                    val retained=getSharedPreferences("comms-choice-v4",MODE_PRIVATE).getString("conversation",old.getString("conversation",null))
                    val choice=choices.firstOrNull{it.first==retained}
                    if(!change&&choice!=null)chooseWatch(choice.first,choice.second,false)
                    else chooser=AlertDialog.Builder(this).setTitle("Biggy conversation").setItems(choices.map{it.second}.toTypedArray()){_,i->chooseWatch(choices[i].first,choices[i].second,change)}.setNegativeButton("Cancel"){_,_->finishSelection()}.setOnCancelListener{finishSelection()}.show()
                }else finishSelection()}
            }catch(x:Exception){main.post{status.text="Conversation lookup unavailable; no connection changed";finishSelection()}}
        }
    }
    private fun chooseWatch(conversation:String,title:String,change:Boolean){
        Wearable.getNodeClient(this).connectedNodes.addOnSuccessListener{nodes->
            if(!foreground){finishSelection();return@addOnSuccessListener}
            val saved=getSharedPreferences("comms-choice-v4",MODE_PRIVATE)
            val old=getSharedPreferences("foreground-ptt-link-v1",MODE_PRIVATE)
            val retained=nodes.firstOrNull{it.id==saved.getString("peer",old.getString("node",null))}
            fun use(peer:String){
                check(saved.edit().putString("conversation",conversation).putString("title",title).putString("peer",peer).commit())
                val service=PhoneService.running
                if(service!=null)service.connect(conversation,title,peer)else status.text="Android has not started the relay; selection retained"
                finishSelection()
            }
            if(!change&&retained!=null)use(retained.id)
            else if(nodes.isEmpty()){status.text="The existing paired watch is not reachable. Your selection is retained; no new pairing is needed.";finishSelection()}
            else chooser=AlertDialog.Builder(this).setTitle("Existing paired watch").setItems(nodes.map{it.displayName}.toTypedArray()){_,i->use(nodes[i].id)}.setNegativeButton("Cancel"){_,_->finishSelection()}.setOnCancelListener{finishSelection()}.show()
        }.addOnFailureListener{status.text="Paired-watch discovery unavailable";finishSelection()}
    }
    private fun finishSelection(){selecting=false;connect.isEnabled=true}
    private val tick=object:Runnable{override fun run(){if(!foreground)return;if(!selecting)status.text=PhoneService.status;reply.text=PhoneService.running?.receivedReply().orEmpty();main.postDelayed(this,1000)}}
    override fun onResume(){super.onResume();foreground=true;main.post(tick)}
    override fun onPause(){foreground=false;main.removeCallbacksAndMessages(null);chooser?.dismiss();chooser=null;finishSelection();super.onPause()}
    override fun onDestroy(){io.shutdownNow();super.onDestroy()}
}
