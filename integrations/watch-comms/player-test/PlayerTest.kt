import biggy.comms.*
import biggy.comms.android.*
import android.media.*
import android.os.*
import android.content.Context
import java.nio.file.Files
fun main(){
 var passed=0
 fun test(name:String,run:(PhoneReplyPlayer,Turn,Binding,MutableList<AudioState>,MutableList<Int>,AudioManager,Handler)->Unit){
  val dir=Files.createTempDirectory("phone-player-test").toFile();val manager=AudioManager();val handler=Handler();val events=mutableListOf<AudioState>();val loads=mutableListOf<Int>();val b=Binding("conversation","watch","epoch",System.currentTimeMillis()+60000);val t=Turn("request",b,"audio",RequestState.COMPLETE,3,"reply","replyhash",AudioState.REQUESTED,"playback")
  val p=PhoneReplyPlayer(Context(dir,manager),handler,{true},{loads.add(it)},{s,_->events.add(s)})
  try{p.begin(t,b);run(p,t,b,events,loads,manager,handler);passed++;println("PASS $name")}finally{p.close();dir.deleteRecursively();MediaPlayer.all.clear()}
 }
 fun segment(t:Turn,b:Binding,offset:Int=0,next:Int=-1)=byteArrayOf(1,2,3).let{AudioSegment(t.id,t.playbackId,b.epoch,b.conversation,t.replyHash,offset,next,"austin",BiggyTransport.sha(it),it)}
 test("only real player completion reports played"){p,t,b,e,_,_,_->p.segment(segment(t,b));check(e==listOf(AudioState.RECEIVED));val m=MediaPlayer.all.last();m.prepared!!(m);check(e.last()==AudioState.PLAYING);m.complete!!(m);check(e.last()==AudioState.PLAYED);m.complete!!(m);check(e.count{it==AudioState.PLAYED}==1)}
 test("multiple segments one playback owner"){p,t,b,e,loads,_,_->p.segment(segment(t,b,next=2));val m=MediaPlayer.all.last();m.prepared!!(m);m.complete!!(m);check(AudioState.PLAYED !in e);check(loads==listOf(0,2));p.segment(segment(t,b,2));val n=MediaPlayer.all.last();n.prepared!!(n);n.complete!!(n);check(e.count{it==AudioState.PLAYED}==1)}
 test("wrong request never starts"){p,t,b,e,_,_,_->p.segment(segment(t,b).copy(request="wrong"));check(e==listOf(AudioState.FAILED));check(MediaPlayer.all.isEmpty())}
 test("focus refusal never speaks"){p,t,b,e,_,m,_->m.grant=false;p.segment(segment(t,b));check(e.last()==AudioState.FAILED);check(MediaPlayer.all.isEmpty())}
 test("focus loss pauses without automatic resume"){p,t,b,e,_,m,_->p.segment(segment(t,b));val player=MediaPlayer.all.last();player.prepared!!(player);m.request!!.listener(-1);check(e.last()==AudioState.PAUSED);check(player.released);m.request!!.listener(1);check(player.starts==1)}
 test("close rejects late prepared callback"){p,t,b,e,_,_,_->p.segment(segment(t,b));val player=MediaPlayer.all.last();p.close();player.prepared!!(player);check(player.starts==0);check(AudioState.PLAYED !in e)}
 test("bounded deadline fails and releases"){p,t,b,e,_,_,h->p.segment(segment(t,b));h.tasks.toList().single().run();check(e.last()==AudioState.FAILED);check(MediaPlayer.all.last().released)}
 println("$passed phone-player adapter scenarios passed; simulated Android callbacks, no devices")
}
