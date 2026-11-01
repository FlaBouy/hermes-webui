package biggy.comms.android

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFocusRequest
import android.media.AudioManager
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import biggy.comms.*
import java.io.File

/** One bounded owner-requested reply on the phone. No watch/desktop audio output. */
class PhoneReplyPlayer(private val context:Context,private val main:Handler,
    private val allowed:()->Boolean,private val load:(Int)->Unit,
    private val report:(AudioState,String)->Unit) {
    private var transfer:AudioTransfer?=null
    private var player:MediaPlayer?=null
    private var file:File?=null
    private var focus:AudioFocusRequest?=null
    private var closed=false
    private var binding:Binding?=null
    private val audio=context.getSystemService(AudioManager::class.java)
    private val deadline=Runnable{fail("phone_playback_deadline")}
    fun begin(t:Turn,b:Binding){
        check(Looper.myLooper()==Looper.getMainLooper())
        if(closed||transfer!=null||!allowed())return
        binding=b;transfer=AudioTransfer(t.id,t.playbackId,b,t.replyHash,System::currentTimeMillis,BiggyTransport::sha)
        main.postDelayed(deadline,75000);load(0)
    }
    fun segment(s:AudioSegment){
        if(closed)return
        val tr=transfer?:return;val b=binding?:return
        if(!allowed()){fail("phone_authority_ended");return}
        if(!tr.accept(b.peer,s)){fail("phone_audio_identity");return}
        try{
            if(focus==null){
                val request=AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT)
                    .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
                    .setOnAudioFocusChangeListener({change->if(change<0)pause("phone_audio_focus_lost")},main).build()
                if(audio.requestAudioFocus(request)!=AudioManager.AUDIOFOCUS_REQUEST_GRANTED){fail("phone_audio_focus_refused");return}
                focus=request
            }
            report(AudioState.RECEIVED,"")
            val f=File.createTempFile("biggy-phone-reply-",".mp3",context.cacheDir);f.writeBytes(s.bytes);file=f
            val p=MediaPlayer();player=p
            p.setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA).setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            p.setDataSource(f.absolutePath)
            p.setOnPreparedListener{
                if(closed||player!==it)return@setOnPreparedListener
                if(!allowed()||!tr.started()){pause("phone_authority_ended");return@setOnPreparedListener}
                try{it.start();report(AudioState.PLAYING,"")}catch(_:Exception){fail("phone_player_start")}
            }
            p.setOnCompletionListener{
                if(closed||player!==it)return@setOnCompletionListener
                it.release();player=null;file?.delete();file=null
                if(!allowed()||!tr.completed()){pause("phone_authority_ended");return@setOnCompletionListener}
                if(tr.finished){report(AudioState.PLAYED,"");close()}else load(tr.offset)
            }
            p.setOnErrorListener{it,what,extra->if(!closed&&player===it)fail("phone_player_${what}_${extra}");true}
            p.prepareAsync()
        }catch(_:Exception){fail("phone_player_setup")}
    }
    fun fail(reason:String){if(!closed){report(AudioState.FAILED,reason);close()}}
    fun pause(reason:String){if(!closed){report(AudioState.PAUSED,reason);close()}}
    fun close(){
        if(closed)return;closed=true;main.removeCallbacks(deadline)
        player?.release();player=null;file?.delete();file=null;transfer?.stop();transfer=null
        focus?.let{audio.abandonAudioFocusRequest(it)};focus=null
    }
}
