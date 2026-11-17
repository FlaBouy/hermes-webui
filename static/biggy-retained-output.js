/* Exact retained-row output; no input/model/tool grant and no ambiguous replay. */
(function(root){
  'use strict';
  const EPOCH=/^[a-f0-9]{32}$/;
  class RetainedOutput {
    constructor(env){this.env=env;this.current=null;this.starting=false;this.intentSerial=0;this.retired=new Set();this.cleanupRetry=null;}
    read(){const raw=this.env.storage.getItem(this.env.key);if(!raw)return null;if(raw.length>8192)throw Error('Output cleanup receipt exceeds its bound.');const record=JSON.parse(raw);if(record.version!==2||record.client_id!==this.env.clientId||!EPOCH.test(record.reservation_epoch||'')||typeof record.playback_id!=='string'||typeof record.cleanup_token!=='string'||!['claim_pending','playing','stopped_pending_cleanup'].includes(record.phase))throw Error('Output cleanup receipt is unreadable; no playback was resumed.');return record;}
    sameRecord(a,b){return a&&b&&a.playback_id===b.playback_id&&a.reservation_epoch===b.reservation_epoch&&a.cleanup_token===b.cleanup_token;}
    write(record){const saved=this.read();if(saved&&!this.sameRecord(saved,record))throw Error('Another output cleanup receipt is present.');this.env.storage.setItem(this.env.key,JSON.stringify(record));}
    state(){try{const record=this.read();return {pending:!!record,phase:record?.phase||'idle',live:!!this.current?.lease&&!this.current?.failure};}catch(error){return {pending:true,phase:'unknown',live:false,error:error.message};}}
    notify(message){try{this.env.changed?.({message,...this.state()});}catch(_){};}
    request(op,body){return this.env.api(op,body);}
    identity(op){return {session_id:op.record.session_id,client_id:op.record.client_id,playback_id:op.record.playback_id};}
    proof(op,segment){return {...this.identity(op),lease:op.lease,offset:segment.offset,next_offset:segment.next_offset};}
    headers(op,segment){const p=this.proof(op,segment);return {'X-Biggy-Output-Session':p.session_id,'X-Biggy-Output-Client':p.client_id,'X-Biggy-Output-Playback':p.playback_id,'X-Biggy-Output-Lease':p.lease,'X-Biggy-Output-Offset':String(p.offset),'X-Biggy-Output-Next-Offset':String(p.next_offset)};}
    async cleanup(record,state){
      const reply=await this.request('release',{session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token,reservation_epoch:record.reservation_epoch,stopped:true,state});
      if(reply?.ok!==true||reply.playback_id!==record.playback_id||reply.reservation_epoch!==record.reservation_epoch||reply.cleanup_acknowledged!==true||reply.acoustic_delivery_verified!==false)throw Error('Output cleanup is unconfirmed. Nothing was replayed.');
      const saved=this.read();if(this.sameRecord(saved,record))this.env.storage.removeItem(this.env.key);
      this.retired.add(record.playback_id);if(this.retired.size>128)this.retired.delete(this.retired.values().next().value);return reply;
    }
    retryStopped(record,state){
      if(this.cleanupRetry)return;
      this.cleanupRetry=this.env.setTimeout(async()=>{this.cleanupRetry=null;try{const saved=this.read();if(!this.sameRecord(saved,record)||saved.phase!=='stopped_pending_cleanup')return;await this.cleanup(record,state);this.notify('Stopped output cleanup acknowledged. No audio was resumed.');}catch(_){this.notify('Output is stopped; cleanup remains pending. No audio was replayed.');this.retryStopped(record,state);}},10000);
    }
    releaseLocal(op){if(this.current===op){this.current=null;this.env.setBusy?.(false);}this.env.clearInterval(op.renew);this.env.clearInterval(op.context);this.env.clearTimeout(op.hardTimer);}
    async retire(op,state){
      if(!op.stopped)throw Error('Output stop is unconfirmed. Its permission remains unresolved.');
      if(!op.record||this.retired.has(op.record.playback_id)){this.releaseLocal(op);return state;}
      op.lease='';op.record.phase='stopped_pending_cleanup';op.record.state=state;const saved=this.read();if(!saved||this.sameRecord(saved,op.record))this.write(op.record);
      try{await this.cleanup(op.record,state);this.releaseLocal(op);return state;}
      catch(error){this.releaseLocal(op);this.retryStopped(op.record,state);throw error;}
    }
    async stop(preserveIntent=false){
      if(!preserveIntent)this.intentSerial++;
      const op=this.current;
      if(!op){const record=this.read();if(!record)return true;if(!['claim_pending','stopped_pending_cleanup'].includes(record.phase))throw Error('Previous output is unresolved. Stop its original playback; nothing was resumed.');await this.cleanup(record,record.state||'unknown');return true;}
      if(op.stopPromise)return op.stopPromise;
      op.stopWanted=true;op.abort.abort();this.env.clearInterval(op.renew);this.env.clearTimeout(op.hardTimer);
      op.stopPromise=(async()=>{
        if(!op.sinkPotential){op.stopped=true;await this.retire(op,'interrupted');return true;}
        try{const proof=await op.stopSink?.();if(proof===true)op.stopped=true;}catch(_){}
        if(op.runSettled){if(!op.stopped)throw Error('Output stop is unconfirmed; no new audio was admitted.');await this.retire(op,'unknown');return true;}
        let timer;try{await Promise.race([op.done,new Promise((_,reject)=>timer=this.env.setTimeout(()=>reject(Error('Output stop is unconfirmed; preserve this playback receipt.')),5000))]);}finally{this.env.clearTimeout(timer);}
        if(!op.stopped)throw Error('Output stop is unconfirmed; preserve this playback receipt.');return true;
      })();
      try{return await op.stopPromise;}finally{op.stopPromise=null;}
    }
    pollRevoked(record){
      if(this.revokedPoll)return;let checks=0;
      const poll=async()=>{
        this.revokedPoll=null;
        try{
          if(!this.sameRecord(this.read(),record))return;
          const reply=await this.env.status(record);
          if(reply?.read_only!==true||reply.session_id!==record.session_id||reply.client_id!==record.client_id||reply.playback_id!==record.playback_id||reply.reservation_epoch!==record.reservation_epoch)throw Error('Output status is unconfirmed');
          if(reply.hardware_terminal===true&&reply.can_retry_cleanup===true){
            const result=await this.request('release',{session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token,reservation_epoch:record.reservation_epoch,permission_revocation:true});
            if(result?.ok===true&&result.playback_id===record.playback_id&&result.reservation_epoch===record.reservation_epoch&&result.permission_revoked===true&&result.cleanup_acknowledged===true){if(this.sameRecord(this.read(),record))this.env.storage.removeItem(this.env.key);this.retired.add(record.playback_id);if(this.current?.record?.playback_id===record.playback_id){this.current.stopped=true;this.releaseLocal(this.current);}this.notify('Exact sidecar operation is terminal; revoked output cleanup acknowledged. No audio was replayed.');return;}
          }
        }catch(_){}
        if(++checks<30)this.revokedPoll=this.env.setTimeout(poll,2000);else this.notify('Output cleanup remains unresolved. Use explicit Stop to inspect this exact operation again; nothing was replayed.');
      };
      this.revokedPoll=this.env.setTimeout(poll,1000);
    }
    async revokePermission(event){
      if(event?.isTrusted!==true)throw Error('Use an explicit Stop action to revoke unresolved output permission.');
      this.intentSerial++;const op=this.current,record=op?.record||this.read();if(!record)return true;
      // A saved "playing" receipt can be shared with an opener-cloned tab.
      // Server hardware terminality cannot prove that document's browser
      // media element stopped, and a reload has lost the original stop handle.
      if(!op&&record.phase==='playing')throw Error('The original browser playback context is unavailable; output stop cannot be verified.');
      if(op){op.failure='Output permission revoked by explicit Stop; physical output state may remain unknown.';op.stopWanted=true;op.abort.abort();this.env.clearInterval(op.renew);this.env.clearTimeout(op.hardTimer);try{if(await op.stopSink?.()===true)op.stopped=true;}catch(_){}op.lease='';}
      if(op&&op.engine!=='sidecar'&&op.sinkPotential&&!op.stopped)throw Error('Browser audio stop is unconfirmed; preserve this output receipt.');
      const reply=await this.request('release',{session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token,reservation_epoch:record.reservation_epoch,permission_revocation:true});
      if(reply?.ok!==true||reply.playback_id!==record.playback_id||reply.reservation_epoch!==record.reservation_epoch||reply.permission_revoked!==true||reply.acoustic_delivery_verified!==false||reply.os_output_state!=='unknown'||reply.new_playback_requires_explicit_gesture!==true||!['active_or_unknown','terminal_verified','none'].includes(reply.hardware_obligation))throw Error('Output permission revocation is unconfirmed; preserve this receipt.');
      if(reply.cleanup_acknowledged!==true){this.notify('Output permission was revoked, but its actual sidecar operation is active or unknown. Exact Stop/terminal cleanup is still required.');if(this.env.status)this.pollRevoked(record);return false;}
      const saved=this.read();if(this.sameRecord(saved,record))this.env.storage.removeItem(this.env.key);this.retired.add(record.playback_id);
      if(op&&op.engine==='sidecar'&&['terminal_verified','none'].includes(reply.hardware_obligation))op.stopped=true;
      if(!op||op.stopped)this.releaseLocal(op||{});
      this.notify('Output permission revoked. Other-tab/OS playback is unknown; no audio was replayed. A new attempt requires a separate gesture.');return true;
    }
    async play(options){
      if(this.starting)throw Error('Output preparation is already pending. No second playback was started.');
      this.starting=true;const intent=++this.intentSerial;
      try{
        if(this.current){if(options.purpose!=='listen')throw Error('Another output is active or unresolved. Stop it before starting this reply.');await this.stop(true);}
        const previous=this.read();if(previous){if(!['claim_pending','stopped_pending_cleanup'].includes(previous.phase))throw Error('Previous output is unresolved. Nothing was replayed.');await this.cleanup(previous,previous.state||'unknown');}
        if(intent!==this.intentSerial||!options.isCurrent()||!this.env.captureAllowed(options.allowedCaptureToken)||this.env.externalOutputBusy?.())throw Error('Another input/output or conversation owns playback.');
      }catch(error){this.starting=false;throw error;}
      let resolveDone;
      const op={engine:options.engine,purpose:options.purpose,record:null,lease:'',soft:0,hard:0,abort:new AbortController(),failure:'',stopWanted:false,stopped:true,sinkPotential:false,stopSink:null,runSettled:false,done:new Promise(resolve=>resolveDone=resolve)};
      this.current=op;this.starting=false;this.env.setBusy?.(true);
      const same=()=>this.current===op&&!op.failure&&!op.stopWanted&&options.isCurrent()&&this.env.captureAllowed(options.allowedCaptureToken);
      const live=()=>same()&&!!op.lease&&this.env.now()<op.soft&&this.env.now()<op.hard;
      let state='unknown',offset=0,total=0;
      try{
        options.onStart?.(op);
        const admission=await this.request('admission');
        if(!same())return 'interrupted';
        if(admission?.read_only!==true||admission.output_authority!==false||!EPOCH.test(admission.admission_epoch||''))throw Error('Output admission generation is unverified.');
        const record=op.record={version:2,session_id:options.session_id,client_id:this.env.clientId,playback_id:this.env.uuid(),cleanup_token:this.env.secret(),reservation_epoch:admission.admission_epoch,phase:'claim_pending',state:'unknown'};
        this.write(record);
        const claim=await this.request('claim',{...this.identity(op),cleanup_token:record.cleanup_token,expected_epoch:record.reservation_epoch,purpose:options.purpose,selector:options.selector});
        if(!same()||this.retired.has(record.playback_id)){await this.retire(op,'interrupted');return 'interrupted';}
        const id=this.identity(op);
        if(claim?.ok!==true||Object.keys(id).some(key=>claim[key]!==id[key])||claim.reservation_epoch!==record.reservation_epoch||typeof claim.lease!=='string'||!claim.lease||claim.input_authority!==false||claim.tool_authority!==false||claim.provider_token!==false||typeof claim.speech_text!=='string'||!(/^[a-f0-9]{64}$/).test(claim.source_binding||''))throw Error('Retained output permission was not verified.');
        const chars=Array.from(claim.speech_text);total=claim.total_chars;
        if(!Number.isSafeInteger(total)||total!==chars.length||total<1||total>24000||!(claim.expires_in_ms>0&&claim.expires_in_ms<=35000)||!(claim.hard_remaining_ms>0&&claim.hard_remaining_ms<=600000))throw Error('Retained output bounds are invalid.');
        op.lease=claim.lease;op.soft=this.env.now()+claim.expires_in_ms;op.hard=this.env.now()+claim.hard_remaining_ms;
        const fail=message=>{if(op.failure)return;op.failure=message;op.abort.abort();try{op.stopSink?.();}catch(_){}this.notify(message);};
        op.hardTimer=this.env.setTimeout(()=>fail('Output reached its deadline. Nothing was replayed.'),claim.hard_remaining_ms);
        let renewing=false;
        op.renew=this.env.setInterval(async()=>{if(renewing||op.stopWanted||op.failure)return;if(!live()){fail('Output custody changed or expired.');return;}renewing=true;try{const reply=await this.request('renew',{...id,lease:op.lease});if(!live()||reply?.ok!==true||Object.keys(id).some(key=>reply[key]!==id[key])||!(reply.expires_in_ms>0&&reply.expires_in_ms<=35000))throw Error('Output renewal unconfirmed');op.soft=Math.min(op.hard,this.env.now()+reply.expires_in_ms);}catch(_){fail('Output permission could not be renewed. Playback stopped; nothing was resent.');}finally{renewing=false;}},5000);
        op.context=this.env.setInterval(()=>{if(!same())fail('Playback context changed. Nothing was replayed.');},250);
        for(let count=0;count<64&&offset<total;count++){
          if(!live()){state='interrupted';break;}
          const segment=await this.request('segment',{...id,lease:op.lease,offset,engine:options.engine});
          if(!live()){state='interrupted';break;}
          if(segment?.ok!==true||Object.keys(id).some(key=>segment[key]!==id[key])||segment.offset!==offset||!Number.isSafeInteger(segment.next_offset)||segment.next_offset<=offset||segment.next_offset>total||segment.next_offset-offset>2500||segment.total_chars!==total||segment.text!==chars.slice(offset,segment.next_offset).join(''))throw Error('Retained output segment identity changed.');
          record.phase='playing';this.write(record);op.stopped=false;op.sinkPotential=true;
          let delivery;
          try{delivery=await options.render(segment,{signal:op.abort.signal,proof:this.proof(op,segment),headers:this.headers(op,segment),isCurrent:live,registerStop:callback=>op.stopSink=callback,claim});}
          catch(_){delivery={state:'unknown',stopped:false};}
          if(!delivery||!['completed','interrupted','unknown'].includes(delivery.state))delivery={state:'unknown',stopped:false};
          state=delivery.state==='completed'&&live()?'completed':delivery.state==='completed'?'interrupted':delivery.state;
          op.stopped=delivery.stopped===true;
          const serverCompleted=delivery.serverReceipt&&delivery.evidence==='sidecar_process_completed_only'&&delivery.state==='completed'&&op.stopped;
          const finished=serverCompleted?delivery.serverReceipt:await this.request('chunk-finish',{...this.proof(op,segment),state});
          const receiptCompleted=serverCompleted||state==='completed';
          if(finished?.ok!==true||Object.keys(id).some(key=>finished[key]!==id[key])||finished.total_chars!==total||finished.completed_chars!==(receiptCompleted?segment.next_offset:offset)||finished.complete!==(receiptCompleted&&segment.next_offset===total))throw Error('Output playback receipt was not verified.');
          if(state!=='completed'||!op.stopped)break;
          offset=segment.next_offset;op.stopSink=null;op.sinkPotential=false;
        }
        if(offset!==total&&state==='completed')state='unknown';
        if(op.stopped)await this.retire(op,state);
        else this.notify('Output stop is unknown. Permission remains unresolved; no audio was replayed.');
        return state;
      }catch(error){
        this.notify(error.message||'Output is unconfirmed. Nothing was replayed.');
        if(!op.sinkPotential)op.stopped=true;
        if(op.stopped){try{await this.retire(op,'unknown');}catch(_){};}
        return 'unknown';
      }finally{
        op.runSettled=true;this.env.clearInterval(op.renew);this.env.clearInterval(op.context);this.env.clearTimeout(op.hardTimer);
        if(op.stopped&&(!op.record||this.retired.has(op.record.playback_id)))this.releaseLocal(op);
        resolveDone();
      }
    }
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={RetainedOutput};
  else {
    const clientId=root.BiggyInputCapture?.env.clientId;
    root.BiggyRetainedOutput=clientId?new RetainedOutput({clientId,key:'biggy:retained-output:cleanup:v2:'+clientId,storage:root.localStorage,uuid:()=>root.crypto.randomUUID(),secret:()=>{const b=new Uint8Array(32);root.crypto.getRandomValues(b);return btoa(String.fromCharCode(...b)).replaceAll('+','-').replaceAll('/','_').replaceAll('=','');},now:()=>Date.now(),setTimeout:root.setTimeout.bind(root),clearTimeout:root.clearTimeout.bind(root),setInterval:root.setInterval.bind(root),clearInterval:root.clearInterval.bind(root),api:(op,body)=>root.api('/api/biggy/retained-output/'+op,{retries:0,...(op==='admission'?{}:{method:'POST',body:JSON.stringify(body)})}),status:record=>root.api('/api/biggy/retained-output/status?'+new URLSearchParams({session_id:record.session_id,client_id:record.client_id,playback_id:record.playback_id,reservation_epoch:record.reservation_epoch}),{retries:0,timeoutMs:5000,timeoutToast:false}),captureAllowed:token=>{const owner=root.BiggyCapture?.owner;return !!root.BiggyCapture&&(!owner||owner===token)&&!root._micActive&&!(typeof root._gptVoiceMicLive==='function'&&root._gptVoiceMicLive());},externalOutputBusy:()=>!!root.__biggyBrowserAudioActive||!!root.__biggyServerAudioActive||!!root.__hermesNativeTtsBusy?.()||!!root.speechSynthesis?.speaking,setBusy:value=>root.__biggyRetainedOutputActive=value,changed:detail=>root.dispatchEvent(new CustomEvent('biggy-retained-output-state',{detail}))}):null;
  }
})(typeof window==='undefined'?globalThis:window);
