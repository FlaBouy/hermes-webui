/* Input-only custody; cleanup receipts never restore a live microphone grant. */
(function(root){
  'use strict';
  class InputCapture {
    constructor(env){this.env=env;this.current=null;this.starting=false;this.pendingCleanup=null;this.settled=new Set();this.retry=null;this.retryDelay=5000;}
    read(){const raw=this.env.storage.getItem(this.env.key);if(!raw)return null;if(raw.length>4096)throw Error('Input cleanup receipt exceeds its bound.');const value=JSON.parse(raw);if(value?.version!==2||value.client_id!==this.env.clientId||!(/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/).test(value.capture_id||'')||!(/^[A-Za-z0-9_-]{32,128}$/).test(value.cleanup_token||'')||!(/^[a-f0-9]{32}$/).test(value.reservation_epoch||'')||!['reserve_pending','capture_active','stopped_pending_cleanup'].includes(value.phase))throw Error('Input cleanup receipt is unreadable; capture remains unavailable.');return value;}
    save(record){this.env.storage.setItem(this.env.key,JSON.stringify(record));}
    state(){try{const record=this.read();return {pending:!!record,phase:record?.phase||'idle',live:this.current?.owns()===true};}catch(error){return {pending:true,phase:'unknown',live:false,error:error.message};}}
    notify(message){try{this.env.changed?.({message,...this.state()});}catch(_){};}
    async post(op,body){return this.env.api(op,body);}
    async cleanup(record){
      const reply=await this.post('release',{client_id:record.client_id,capture_id:record.capture_id,cleanup_token:record.cleanup_token,reservation_epoch:record.reservation_epoch,stopped:true});
      if(reply?.ok!==true||reply.capture_id!==record.capture_id||reply.reservation_epoch!==record.reservation_epoch||reply.cleanup_acknowledged!==true||reply.hardware_closed_verified!==false)throw Error('Input cleanup was not acknowledged.');
      const saved=this.read();if(saved?.capture_id===record.capture_id&&saved.cleanup_token===record.cleanup_token&&saved.reservation_epoch===record.reservation_epoch)this.env.storage.removeItem(this.env.key);
      this.settled.add(record.capture_id);if(this.settled.size>128)this.settled.delete(this.settled.values().next().value);
      this.retryDelay=5000;this.notify('Input capture stopped and cleanup acknowledged.');return true;
    }
    retryCleanup(){
      if(this.retry)return;
      this.retry=this.env.setTimeout(async()=>{this.retry=null;let record;try{record=this.pendingCleanup||this.read();if(!record||record.phase!=='stopped_pending_cleanup')return;await this.cleanup(record);if(this.pendingCleanup===record)this.pendingCleanup=null;}catch(error){this.notify('Input stopped; cleanup remains pending. No input was resumed.');this.retryDelay=Math.min(60000,this.retryDelay*2);this.retryCleanup();}},this.retryDelay);
    }
    async reserve(options={}){
      if(this.starting||this.current)throw Error('An input capture is already pending. Stop it first.');
      this.starting=true;try{return await this.reserveOnce(options);}finally{this.starting=false;this.notify('Input reservation finished or cleanup remains pending.');}
    }
    async reserveOnce({session_id=null,review_project_id=null,isCurrent=()=>true,stop=()=>{},changed=()=>{}}={}){
      if(this.current)throw Error('An input capture is already pending. Stop it first.');
      if(review_project_id!==null&&(session_id!==null||typeof review_project_id!=='string'||!/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(review_project_id)))throw Error('Exact review project input context required.');
      const previous=this.read();
      if(previous){
        if(previous.phase!=='stopped_pending_cleanup'&&previous.phase!=='reserve_pending')throw Error('Previous input capture is unresolved. Stop the original capture before starting another.');
        await this.cleanup(previous);
        if(!isCurrent())throw Error('Conversation changed during input cleanup. No microphone was opened.');
      }
      const admission=await this.post('admission');
      if(!isCurrent())throw Error('Capture intent changed before input admission. No microphone was opened.');
      if(admission?.read_only!==true||admission.input_authority!==false||admission.new_capture_requires_explicit_gesture!==true||!(/^[a-f0-9]{32}$/).test(admission.admission_epoch||''))throw Error('Input admission generation was not verified.');
      const record={version:2,client_id:this.env.clientId,capture_id:this.env.uuid(),cleanup_token:this.env.secret(),reservation_epoch:admission.admission_epoch,phase:'reserve_pending'};
      if(review_project_id!==null)record.review_project_id=review_project_id;
      this.save(record); // Failure here prevents an unaddressable server reservation.
      const manager=this;
      const permit={record,lease:'',started:false,stopped:true,failure:'',timer:null,hardTimer:null,soft:0,hard:0,
        owns(){return manager.current===this&&!this.failure&&isCurrent()&&!!this.lease&&manager.env.now()<this.soft&&manager.env.now()<this.hard;},
        start(){if(!this.owns())throw Error('Input permission changed before microphone start.');const saved=manager.read();if(saved?.capture_id!==record.capture_id||saved.cleanup_token!==record.cleanup_token)throw Error('Input cleanup receipt changed. No microphone was opened.');record.phase='capture_active';manager.save(record);this.started=true;this.stopped=false;},
        hardwareStopped(){this.stopped=true;if(manager.settled.has(record.capture_id))return;record.phase='stopped_pending_cleanup';try{const saved=manager.read();if(!saved||saved.capture_id===record.capture_id)manager.save(record);}catch(_){manager.notify('Input stopped; its local cleanup receipt could not be updated. Cleanup is still required.');}manager.notify('Microphone stopped; input result or cleanup is pending.');},
        headers(){if(!this.owns()){this.fail('Input permission expired or conversation changed.');throw Error('Input permission is unavailable; transcription was not submitted.');}return {'X-Biggy-Input-Client':record.client_id,'X-Biggy-Input-Capture':record.capture_id,'X-Biggy-Input-Lease':this.lease};},
        fail(message){if(this.failure)return;this.failure=message;manager.env.clearInterval(this.timer);manager.env.clearTimeout(this.hardTimer);this.timer=null;try{changed(message);}catch(_){}try{manager.notify(message);}catch(_){}try{stop(this);}catch(_){}},
        async release(){
          if(!this.stopped)throw Error('Input stop is not confirmed; cleanup was not sent.');
          if(manager.settled.has(record.capture_id))return true;
          let saved,canPersist=false;try{saved=manager.read();canPersist=!saved||saved.capture_id===record.capture_id;}catch(_){}
          if(manager.current!==this&&manager.pendingCleanup!==record&&saved?.capture_id!==record.capture_id)return true;
          manager.env.clearInterval(this.timer);manager.env.clearTimeout(this.hardTimer);this.timer=null;this.lease='';record.phase='stopped_pending_cleanup';manager.pendingCleanup=record;try{if(canPersist)manager.save(record);}catch(_){}
          try{await manager.cleanup(record);if(manager.current===this)manager.current=null;if(manager.pendingCleanup===record)manager.pendingCleanup=null;return true;}
          catch(error){if(manager.current===this)manager.current=null;manager.notify('Input stopped; cleanup remains pending. No input was resumed.');manager.retryCleanup();throw error;}
        }};
      this.current=permit;
      try{
        const reply=await this.post('reserve',{client_id:record.client_id,session_id,capture_id:record.capture_id,cleanup_token:record.cleanup_token,expected_epoch:record.reservation_epoch,...(review_project_id===null?{}:{review_project_id})});
        if(reply?.ok!==true||reply.capture_id!==record.capture_id||reply.reservation_epoch!==record.reservation_epoch||(reply.review_project_id??null)!==review_project_id||typeof reply.lease!=='string'||!reply.lease||reply.provider_token!==false||reply.tool_authority!==false||!(reply.expires_in_ms>0&&reply.expires_in_ms<=15000)||!(reply.hard_remaining_ms>0&&reply.hard_remaining_ms<=120000))throw Error('Input-only permission was not verified.');
        permit.lease=reply.lease;permit.soft=this.env.now()+reply.expires_in_ms;permit.hard=this.env.now()+reply.hard_remaining_ms;
        if(!isCurrent())throw Error('Conversation changed before microphone permission.');
        permit.hardTimer=this.env.setTimeout(()=>permit.fail('Input capture reached its deadline. Stop and start a fresh capture.'),reply.hard_remaining_ms);
        let renewing=false;
        permit.timer=this.env.setInterval(async()=>{
          if(renewing||manager.current!==permit||permit.failure)return;
          if(!permit.owns()){permit.fail('Input permission expired or conversation changed. Stop and start a fresh capture.');return;}
          renewing=true;
          try{const reply=await manager.post('renew',{client_id:record.client_id,capture_id:record.capture_id,lease:permit.lease});if(!permit.owns()||reply?.ok!==true||reply.capture_id!==record.capture_id||(review_project_id!==null&&reply.review_project_id!==review_project_id)||!(reply.expires_in_ms>0&&reply.expires_in_ms<=15000)||!(reply.hard_remaining_ms>0))throw Error('Input renewal was not verified.');permit.soft=Math.min(permit.hard,manager.env.now()+reply.expires_in_ms);}
          catch(error){permit.fail('Input permission could not be renewed. Capture stopped; nothing was resent.');}
          finally{renewing=false;}
        },5000);
        this.notify('Input-only permission verified.');return permit;
      }catch(error){permit.hardwareStopped();try{await permit.release();}catch(_){}throw error;}
    }
    async settleStopped(){const record=this.read();if(!record)return true;if(this.current)throw Error('Use explicit Stop to retire the pending input result.');if(record.phase!=='stopped_pending_cleanup'&&record.phase!=='reserve_pending')throw Error('Input capture is not confirmed stopped.');return this.cleanup(record);}
    async revokePermission(event,stopCurrent){
      if(event?.isTrusted!==true||typeof stopCurrent!=='function')throw Error('Use the explicit Stop unresolved input control.');
      if(this.starting||this.revoking)throw Error('Input permission is still being resolved. No new capture was started.');
      const record=this.read();if(!record)return false;
      this.revoking=true;
      try{
        await stopCurrent(record.capture_id); // Attempt exact current-document stop; never attests OS closure.
        const permit=this.current;
        if(permit?.record.capture_id===record.capture_id){permit.fail('Input permission revocation requested.');permit.lease='';}
        const reply=await this.post('release',{client_id:record.client_id,capture_id:record.capture_id,cleanup_token:record.cleanup_token,reservation_epoch:record.reservation_epoch,permission_revocation:true});
        if(reply?.ok!==true||reply.capture_id!==record.capture_id||reply.reservation_epoch!==record.reservation_epoch||reply.cleanup_acknowledged!==true||reply.permission_revoked!==true||reply.hardware_closed_verified!==false||reply.os_capture_state!=='unknown'||reply.new_capture_requires_explicit_gesture!==true)throw Error('Input permission revocation is unconfirmed. No input was resumed.');
        const saved=this.read();if(saved?.capture_id===record.capture_id&&saved.cleanup_token===record.cleanup_token&&saved.reservation_epoch===record.reservation_epoch)this.env.storage.removeItem(this.env.key);
        this.settled.add(record.capture_id);
        if(this.current===permit&&permit?.record.capture_id===record.capture_id)this.current=null;
        if(this.pendingCleanup?.capture_id===record.capture_id)this.pendingCleanup=null;
        this.notify('Input permission revoked. Other-tab microphone state is unknown. A new capture requires another explicit gesture.');return reply;
      }finally{this.revoking=false;}
    }
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={InputCapture};
  else {
    const key='biggy:input-capture:client:v1';let clientId;
    try{clientId=root.sessionStorage.getItem(key);if(!clientId){clientId='input_'+root.crypto.randomUUID();root.sessionStorage.setItem(key,clientId);}}catch(_){}
    const storage=root.localStorage;
    root.BiggyInputCapture=clientId?new InputCapture({clientId,key:'biggy:input-capture:cleanup:v2:'+clientId,storage,uuid:()=>root.crypto.randomUUID(),secret:()=>{const bytes=new Uint8Array(32);root.crypto.getRandomValues(bytes);return btoa(String.fromCharCode(...bytes)).replaceAll('+','-').replaceAll('/','_').replaceAll('=','');},now:()=>Date.now(),setInterval:root.setInterval.bind(root),clearInterval:root.clearInterval.bind(root),setTimeout:root.setTimeout.bind(root),clearTimeout:root.clearTimeout.bind(root),api:(op,body)=>root.api('/api/biggy/input-capture/'+op,{retries:0,...(op==='admission'?{}:{method:'POST',body:JSON.stringify(body)})}),changed:state=>{root.dispatchEvent(new CustomEvent('biggy-input-capture-state',{detail:state}));}}):null;
  }
})(typeof window==='undefined'?globalThis:window);
