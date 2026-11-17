/* Per-page native voice selection. No token is placed in browser storage or URLs. */
(function(root){
  'use strict';
  class NativeSelection {
    #page; #serial; #pending; #changes; #timer; #healthy; #clearing;
    constructor(env){this.env=env;this.#page=null;this.#serial=0;this.#pending=Promise.resolve();this.#changes=0;this.#timer=null;this.#healthy=false;this.#clearing=null;}
    state(){return {selected:!!this.#page,healthy:!!this.#page&&this.#healthy,session_id:this.#page?.session_id||null,profile:this.#page?.profile||null};}
    run(fn){const next=this.#pending.then(fn,fn);this.#pending=next.catch(()=>{});return next;}
    cancelHeartbeat(){if(this.#timer!==null){this.env.clearTimeout?.(this.#timer);this.#timer=null;}}
    scheduleHeartbeat(page,leaseMs){
      if(typeof this.env.setTimeout!=='function'||this.#page!==page||!this.#healthy)return;
      this.cancelHeartbeat();
      this.#timer=this.env.setTimeout(()=>{
        this.#timer=null;
        void (async()=>{
          if(this.#page!==page||!this.#healthy)return;
          try{
            const current=this.env.context();
            if(current?.session_id!==page.session_id||current?.profile!==page.profile)throw Error('Selection changed');
            const result=await this.env.api('/api/voice/selection/renew',{method:'POST',retries:0,timeoutMs:5000,timeoutToast:false,body:JSON.stringify({
              session_id:page.session_id,client_id:page.client_id,capability:page.capability,selection_epoch:page.selection_epoch
            })});
            if(result?.renewed!==true||result.session_id!==page.session_id||result.profile!==page.profile||result.client_id!==page.client_id
                ||result.selection_epoch!==page.selection_epoch||!Number.isSafeInteger(result.lease_ms)||result.lease_ms<5000||result.lease_ms>120000)throw Error('Selection renewal unconfirmed');
            if(this.#page!==page||!this.#healthy)return;
            this.scheduleHeartbeat(page,result.lease_ms);
          }catch(_){
            if(this.#page!==page||!this.#healthy)return;
            this.#healthy=false;
            try{await this.clearOwned();}catch(_){}
            this.env.failure?.('Voice selection was interrupted. Audio cleanup may still be pending.');
          }
        })();
      },Math.min(10000,Math.floor(leaseMs/3)));
    }
    async clearOwned(){
      if(this.#clearing)return this.#clearing;
      const page=this.#page;if(!page)return true;
      this.cancelHeartbeat();this.#healthy=false;
      const clearing=(async()=>{
        const result=await this.env.api('/api/voice/selection/invalidate',{method:'POST',retries:0,body:JSON.stringify({
          session_id:page.session_id,client_id:page.client_id,capability:page.capability,selection_epoch:page.selection_epoch
        })});
        if(result?.invalidated!==true||result?.state!=='selected_managed_audio_cleared'||result?.acoustic_delivery_verified!==false)
          throw Error('Previous voice output could not be confirmed stopped. The current conversation remains selected.');
        if(this.#page===page)this.#page=null;
        return true;
      })();
      this.#clearing=clearing;
      try{return await clearing;}finally{if(this.#clearing===clearing)this.#clearing=null;}
    }
    async beginChange(){
      const token={active:true};this.#changes++;this.#serial++;
      try{await this.run(()=>this.clearOwned());return token;}
      catch(error){this.endChange(token);throw error;}
    }
    endChange(token){
      if(token?.active){token.active=false;this.#changes--;}
    }
    async beforeChange(){
      const token=await this.beginChange();this.endChange(token);return true;
    }
    ensure(sessionId,profile){
      if(typeof sessionId!=='string'||!sessionId||!['biggy','smedley'].includes(profile)||this.#changes)return Promise.reject(Error('Voice selection is unavailable.'));
      const serial=this.#serial;
      return this.run(async()=>{
        if(serial!==this.#serial||this.#changes)throw Error('Conversation selection changed. Nothing was sent.');
        if(this.#page&&(!this.#healthy||this.#page.session_id!==sessionId||this.#page.profile!==profile))await this.clearOwned();
        if(!this.#page){
          const record=await this.env.api('/api/voice/selection/register',{method:'POST',retries:0,body:JSON.stringify({session_id:sessionId})});
          if(record?.ok!==true||record.session_id!==sessionId||record.profile!==profile
              ||!/^page_[a-f0-9]{32}$/.test(record.client_id||'')||!/^[A-Za-z0-9_-]{32,128}$/.test(record.capability||'')
              ||!/^[a-f0-9]{32}$/.test(record.selection_epoch||'')||!Number.isSafeInteger(record.lease_ms)||record.lease_ms<5000||record.lease_ms>120000)throw Error('Voice selection could not be verified. Nothing was sent.');
          this.#page={session_id:sessionId,profile,client_id:record.client_id,capability:record.capability,selection_epoch:record.selection_epoch};
          this.#healthy=true;this.scheduleHeartbeat(this.#page,record.lease_ms);
        }
        const current=this.env.context();
        if(serial!==this.#serial||current?.session_id!==sessionId||current?.profile!==profile){
          await this.clearOwned();throw Error('Conversation selection changed. Nothing was sent.');
        }
        return {client_id:this.#page.client_id,capability:this.#page.capability,selection_epoch:this.#page.selection_epoch};
      });
    }
  }
  root.BiggyNativeSelectionClass=NativeSelection;
  if(root.document){
    root.BiggyNativeSelection=new NativeSelection({
      api:(...args)=>root.api(...args),
      setTimeout:(fn,delay)=>root.setTimeout(fn,delay),clearTimeout:id=>root.clearTimeout(id),
      failure:message=>root.showToast?.(message,6000,'error'),
      context:()=>{
        if(typeof S==='undefined')return null;
        return {session_id:S.session?.session_id||null,profile:String(S.session?.profile||S.activeProfile||'').toLowerCase()};
      }
    });
    root.__beginNativeSelectionChange=async()=>{
      try{return await root.BiggyNativeSelection.beginChange();}
      catch(_){root.showToast?.('Previous voice output is unconfirmed. The current conversation and draft are preserved.',6000,'error');return false;}
    };
    root.__endNativeSelectionChange=token=>root.BiggyNativeSelection.endChange(token);
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={NativeSelection};
})(typeof window!=='undefined'?window:globalThis);
