package android.media
import android.os.Handler
class AudioAttributes{class Builder{fun setUsage(x:Int)=this;fun setContentType(x:Int)=this;fun build()=AudioAttributes()};companion object{const val USAGE_MEDIA=1;const val CONTENT_TYPE_SPEECH=1}}
class AudioFocusRequest(val listener:(Int)->Unit){class Builder(x:Int){var listener:(Int)->Unit={};fun setAudioAttributes(x:AudioAttributes)=this;fun setOnAudioFocusChangeListener(l:(Int)->Unit,h:Handler):Builder{listener=l;return this};fun build()=AudioFocusRequest(listener)}}
class AudioManager{var grant=true;var request:AudioFocusRequest?=null;var abandoned=0;fun requestAudioFocus(r:AudioFocusRequest):Int{request=r;return if(grant)1 else 0};fun abandonAudioFocusRequest(r:AudioFocusRequest){abandoned++};companion object{const val AUDIOFOCUS_GAIN_TRANSIENT=2;const val AUDIOFOCUS_REQUEST_GRANTED=1}}
class MediaPlayer{
 var prepared:((MediaPlayer)->Unit)?=null;var complete:((MediaPlayer)->Unit)?=null;var error:((MediaPlayer,Int,Int)->Boolean)?=null;var starts=0;var released=false
 init{all.add(this)}
 fun setAudioAttributes(a:AudioAttributes){};fun setDataSource(p:String){};fun setOnPreparedListener(l:(MediaPlayer)->Unit){prepared=l};fun setOnCompletionListener(l:(MediaPlayer)->Unit){complete=l};fun setOnErrorListener(l:(MediaPlayer,Int,Int)->Boolean){error=l};fun prepareAsync(){};fun start(){check(!released);starts++};fun release(){released=true}
 companion object{val all=mutableListOf<MediaPlayer>()}
}
