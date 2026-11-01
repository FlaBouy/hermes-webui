package biggy.comms.android

import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import java.io.ByteArrayOutputStream
import java.nio.ByteBuffer
import java.nio.ByteOrder

class Recorder {
    @Volatile private var recording=false
    @Volatile private var send=false
    @Volatile private var released=java.util.concurrent.CountDownLatch(0)
    fun start(done:(ByteArray?)->Unit) {
        check(!recording);recording=true;send=false;released=java.util.concurrent.CountDownLatch(1)
        Thread({
            var audio:AudioRecord?=null;var result:ByteArray?=null
            try {
                val minimum=AudioRecord.getMinBufferSize(16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT)
                require(minimum>0)
                audio=AudioRecord(MediaRecorder.AudioSource.VOICE_RECOGNITION,16000,AudioFormat.CHANNEL_IN_MONO,AudioFormat.ENCODING_PCM_16BIT,maxOf(minimum,8192))
                check(audio.state==AudioRecord.STATE_INITIALIZED);audio.startRecording()
                val pcm=ByteArrayOutputStream();val block=ByteArray(2048)
                while(recording&&pcm.size()<960000){val n=audio.read(block,0,minOf(block.size,960000-pcm.size()));check(n>=0);if(n>0)pcm.write(block,0,n)}
                if(pcm.size()==960000){audio.stop();if(!released.await(30,java.util.concurrent.TimeUnit.SECONDS))send=false}
                if(send&&pcm.size()>=8000){
                    val samples=pcm.toByteArray().copyOf(pcm.size()/32*32)
                    result=ByteBuffer.allocate(44+samples.size).order(ByteOrder.LITTLE_ENDIAN).apply{
                        put("RIFF".toByteArray());putInt(36+samples.size);put("WAVEfmt ".toByteArray());putInt(16);putShort(1);putShort(1)
                        putInt(16000);putInt(32000);putShort(2);putShort(16);put("data".toByteArray());putInt(samples.size);put(samples)
                    }.array()
                }
            }catch(_:Exception){}finally{try{audio?.stop()}catch(_:Exception){};audio?.release();recording=false;done(result)}
        },"biggy-owner-recording").start()
    }
    fun finish(){send=true;recording=false;released.countDown()}
    fun discard(){send=false;recording=false;released.countDown()}
}
