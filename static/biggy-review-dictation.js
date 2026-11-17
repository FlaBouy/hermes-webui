/* Dedicated review-textarea input; project context never borrows composer SID. */
(function(root){
  'use strict';
  class ReviewDictation {
    constructor(env){this.env=env;this.serial=0;this.current=null;this.phase='idle';this.retained=null;}
    paint(phase,message=''){this.phase=phase;this.env.paint(phase,message);}
    valid(run){return this.current===run&&!run.cancelled&&this.serial===run.serial&&this.env.visible()&&this.env.projectId()===run.project&&this.env.profile()===run.profile&&this.env.contextSerial()===run.contextSerial;}
    closeTracks(run){
      if(run.pendingMedia)return false;
      if(!run.stream)return true;
      let closed=true;for(const track of run.stream.getTracks()){try{track.stop();}catch(_){closed=false;}if(track.readyState!=='ended')closed=false;}
      if(closed)run.stream=null;return closed;
    }
    stopResources(run){
      if(run.stopping)return false;run.stopping=true;
      try{run.abort?.abort();if(run.recorder&&run.recorder.state!=='inactive'){try{run.recorder.stop();}catch(_){run.stopFailed=true;}}
        const closed=this.closeTracks(run);return closed&&(!run.captureStarted||run.recorderEnded);
      }finally{run.stopping=false;}
    }
    releaseLocal(run,permissionRetired=false){if(run.pendingMedia||run.stream||(!permissionRetired&&run.captureStarted&&!run.recorderEnded))return false;this.env.arbiter.release(run.token);if(this.current===run)this.current=null;return true;}
    async cleanup(run){
      if(!this.closeTracks(run)||(run.captureStarted&&!run.recorderEnded)){this.paint('unresolved','Review microphone stop is unconfirmed. Use Stop to revoke only this input permission; your draft is unchanged.');return false;}
      if(run.cleanupPromise)return run.cleanupPromise;
      run.cleanupPromise=(async()=>{
        try{run.permit?.hardwareStopped();if(run.permit)await run.permit.release();const owned=this.current===run;this.releaseLocal(run);if(owned&&!this.current)this.paint('idle','Review input stopped and cleanup acknowledged. Your typed draft is unchanged.');return true;}
        catch(_){this.releaseLocal(run);this.paint('cleanup','Review input is stopped; cleanup is unconfirmed. No transcript was inserted or resent.');return false;}
      })();
      return run.cleanupPromise;
    }
    async cancel(event){
      const run=this.current;if(!run)return;
      run.cancelled=true;this.serial++;run.abort?.abort();this.stopResources(run);
      if(event?.isTrusted===true&&run.permit&&!this.env.permissions.starting){
        try{run.revoked=true;await this.env.permissions.revokePermission(event,async captureId=>{if(run.permit.record.capture_id===captureId)this.stopResources(run);});if(this.releaseLocal(run,true))this.paint('idle','Review input permission revoked. Other-tab/OS microphone state is unknown; a new capture needs another gesture.');else this.paint('unresolved','Permission revoked; actual microphone stop remains unknown. No transcript will be inserted.');}
        catch(error){this.paint('unresolved',error.message);}
        return;
      }
      if(!run.pendingMedia&&(!run.captureStarted||run.recorderEnded)){if(await this.cleanup(run))this.paint('idle','Review dictation canceled. Your typed draft is unchanged.');}
      else this.paint('unresolved','Stopping the original review capture; no new input was opened.');
    }
    async ended(run){
      if(run.ending)return;run.ending=true;run.recorderEnded=true;this.env.clearTimeout(run.timer);
      if(!this.closeTracks(run)){this.paint('unresolved','Review microphone tracks did not close. Use Stop; no transcription was requested.');return;}
      if(!this.valid(run)||run.permit?.failure){await this.cleanup(run);return;}
      try{run.permit.hardwareStopped();}
      catch(_){this.paint('unresolved','Review input stop bookkeeping is unconfirmed. No transcription was requested.');return;}
      this.paint('transcribing','Transcribing the original review input…');run.abort=new AbortController();run.timer=this.env.setTimeout(()=>run.abort.abort(),60000);
      try{
        const blob=this.env.blob(run.chunks,run.recorder.mimeType||'audio/webm');if(!blob.size)throw Error('No audio was recorded.');
        const result=await this.env.transcribe(blob,run.permit.headers(),run.abort.signal);
        if(!this.valid(run)||run.revoked||run.permit.failure)throw Error('Review input was retired.');
        const words=String(result.transcript||'').trim();if(!words)throw Error('No speech was recognized.');
        this.retained={project_id:run.project,capture_id:run.permit.record.capture_id,transcript:words,original_draft:run.draft};
        if(!await this.cleanup(run))return;
        // cleanup retires this.current; immutable context/draft are checked again.
        const contextSame=!run.cancelled&&!run.revoked&&!run.permit.failure&&this.serial===run.serial&&this.env.visible()&&this.env.projectId()===run.project&&this.env.profile()===run.profile&&this.env.contextSerial()===run.contextSerial;
        if(!contextSame)return;
        if(this.env.input.value!==run.draft){this.paint('idle','The review draft changed. Transcription is retained for its original draft; nothing was inserted or sent.');return;}
        const text=[run.draft.trimEnd(),words].filter(Boolean).join(' ');if(text.length>this.env.input.maxLength)throw Error('The combined review draft is too long.');
        this.env.commit(text);this.retained=null;this.paint('idle','Review prompt ready. Edit if needed, then Send to Smedley.');
      }catch(error){
        const current=this.valid(run);await this.cleanup(run);if(current&&!run.revoked)this.paint('idle',(error.name==='AbortError'?'Review transcription canceled.':error.message)+' Your typed draft is unchanged.');
      }finally{this.env.clearTimeout(run.timer);}
    }
    async toggle(event){
      if(this.phase==='recording'&&this.current){const run=this.current;this.env.clearTimeout(run.timer);this.stopResources(run);if(run.stopFailed)this.paint('unresolved','Review recorder stop is unconfirmed. Use Stop to retire its exact permission.');return;}
      if(this.current){await this.cancel(event);return;}
      if(this.env.permissions.state().pending){
        if(event?.isTrusted!==true)return;
        const receipt=this.env.permissions.read();
        if(receipt?.review_project_id!==this.env.projectId()||this.env.permissions.current?.owns()){
          this.paint('idle','Another input is active or unresolved. Use its original Stop control; this review did not interrupt it.');return;
        }
        if(this.phase!=='unresolved'){
          this.paint('unresolved','Previous review input is unresolved. Use Stop Review Input to retire only its permission; OS microphone state is unknown.');return;
        }
        await this.env.permissions.revokePermission(event,async captureId=>this.env.stopOwned(captureId));this.paint('idle','Previous input permission revoked; OS microphone state is unknown. Use another gesture to start review dictation.');return;
      }
      if(event?.isTrusted!==true){this.paint('idle','Use the Smedley Voice button to start review dictation.');return;}
      const project=this.env.projectId();if(!project||!this.env.visible())return;
      const token=this.env.arbiter.acquire('review_dictation');if(!token){this.paint('idle','Another input or voice output is active. Stop it before using Review dictation.');return;}
      const run={serial:++this.serial,project,profile:this.env.profile(),contextSerial:this.env.contextSerial(),draft:this.env.input.value,token,permit:null,stream:null,recorder:null,captureStarted:false,recorderEnded:false,pendingMedia:false,chunks:[],cancelled:false,revoked:false};this.current=run;this.paint('starting','Verifying review input permission…');
      try{
        run.permit=await this.env.permissions.reserve({session_id:null,review_project_id:project,isCurrent:()=>this.valid(run),stop:()=>{run.cancelled=true;this.stopResources(run);},changed:message=>this.paint('unresolved',message)});
        if(!this.valid(run))throw Error('Review capture context changed.');run.permit.start();run.pendingMedia=true;
        const acquired=await this.env.getUserMedia();run.pendingMedia=false;run.stream=acquired;
        if(!this.valid(run)||run.permit.failure)throw Error('Review capture was canceled before microphone admission.');
        run.recorder=this.env.recorder(acquired);run.recorder.ondataavailable=e=>{if(e.data.size)run.chunks.push(e.data);};
        run.recorder.onerror=()=>{run.cancelled=true;this.stopResources(run);this.paint('unresolved','Review recorder failed. Stop its exact permission; your draft is unchanged.');};
        run.recorder.onstop=()=>{run.endPromise=this.ended(run).catch(()=>this.paint('unresolved','Review input retirement is unconfirmed. Use Stop; your draft is unchanged.'));};run.captureStarted=true;run.recorder.start();
        run.timer=this.env.setTimeout(()=>{if(this.valid(run)){this.stopResources(run);if(run.stopFailed)this.paint('unresolved','Review recorder stop is unconfirmed.');}},60000);
        this.paint('recording','Listening for this review — click Stop Dictation (60-second limit).');
      }catch(error){run.pendingMedia=false;const wasCurrent=this.current===run;await this.cleanup(run);if(wasCurrent&&this.phase!=='unresolved'&&this.phase!=='cleanup')this.paint('idle',error.message+' Your typed draft is unchanged.');}
    }
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={ReviewDictation};else root.BiggyReviewDictation=ReviewDictation;
})(typeof window==='undefined'?globalThis:window);
