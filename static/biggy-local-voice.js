/* Browser-ASR/local Voice uses the configured native planner, one immutable UUID. */
(function(root){
  'use strict';
  class LocalVoice {
    constructor(env){this.env=env;this.serial=0;this.ticket=null;this.preparing=false;this.sending=false;}
    context(){return this.env.context();}
    match(a,b=this.context(),draft=true){return a.sid===b.sid&&a.profile===b.profile&&a.runtime===b.runtime&&a.generation===b.generation&&a.writable===b.writable&&(!draft||a.draft===b.draft)&&a.files.length===b.files.length&&a.files.every((file,index)=>file===b.files[index]);}
    eligible(c){return c.profile==='biggy'&&c.writable&&c.runtime!=='opencode'&&!c.files.length;}
    cancel(){this.serial++;this.ticket=null;}
    terminal(record){return !record||record.phase==='completed'||record.phase==='cancelled';}
    owns(ticket,draft=false){return this.ticket===ticket&&ticket.serial===this.serial&&this.env.mode()==='local'&&this.eligible(this.context())&&this.match(ticket.origin,this.context(),draft);}
    async prepare(event){
      if(event?.isTrusted!==true)throw Error('Use Hold to talk to start a new local Voice capture.');
      if(this.preparing||this.sending||this.ticket)throw Error('Voice preparation or a previous turn is still pending.');
      let pending=this.env.read();
      if(!this.terminal(pending)&&typeof this.env.cancel==='function'){
        const serial=++this.serial;this.preparing=true;
        try{await this.inspect();}finally{this.preparing=false;}
        if(serial!==this.serial)throw Error('Voice preparation was superseded. No microphone was opened.');
        pending=this.env.read();
      }
      if(!this.terminal(pending))throw Error('Request '+pending.request_id+' remains retained. Check that original request; nothing was resent.');
      const origin=this.context();if(!this.eligible(origin)||origin.draft||origin.files.length||!this.env.captureAvailable())throw Error('Use an empty writable Biggy composer. Your draft/files and selected runtime were preserved.');
      const ticket={serial:++this.serial,origin};this.ticket=ticket;this.preparing=true;
      try{
        if(!origin.sid){
          let created='';await this.env.newSession({shouldAdoptNewSession:()=>this.owns(ticket,true)&&!this.context().sid,onAdoptedNewSession:session=>{created=session.session_id;ticket.origin=this.context();}});
          if(!created||!this.owns(ticket,true)||this.context().sid!==created)throw Error('Voice preparation was superseded. No microphone was opened.');
        }
        if(!this.owns(ticket,true))throw Error('Voice context changed. No microphone was opened.');
        return ticket;
      }catch(error){if(this.ticket===ticket)this.cancel();throw error;}
      finally{this.preparing=false;}
    }
    async inspect(){
      const record=this.env.read();if(this.terminal(record))return null;
      const result=await this.env.api('status',record);
      if(result?.read_only!==true||result.session_id!==record.session_id||result.request_id!==record.request_id)throw Error('The original Voice request status remains unknown. Nothing was resent.');
      if(result.state==='settled'&&result.local_voice_result===true&&result.delivery_state==='completed'&&result.output_selector?.request_id===record.request_id){record.phase='completed';this.env.write(record);return result;}
      if(result.state==='cancelled'){record.phase='cancelled';this.env.write(record);return result;}
      if((result.state==='prepared'||result.state==='not_prepared')&&typeof this.env.cancel==='function'){
        let released=null;try{released=await this.env.cancel(record);}catch(error){released=null;}
        if(released?.state==='cancelled'&&released.session_id===record.session_id&&released.request_id===record.request_id){record.phase='cancelled';this.env.write(record);return {...result,state:'cancelled',not_started:true};}
      }
      throw Error('Request '+record.request_id+' is '+String(result.state||'unknown')+'. Its transcript/draft remains retained; nothing was resent.');
    }
    async submit(value){
      const ticket=this.ticket,text=String(value||'').trim();
      if(this.sending||!ticket||!text||!this.owns(ticket)||this.context().draft.trim()!==text)throw Error('The original voice draft/context changed. Nothing was sent.');
      this.sending=true;const submitted=this.context();
      const rid=this.env.uuid(),body={session_id:submitted.sid,request_id:rid,client_id:this.env.clientId,message:text,display_message:text,biggy_local_voice:true,ptt_owned_tts:false};
      if(submitted.workspace)body.workspace=submitted.workspace;const review=this.env.review();if(review)body.pa_review_id=review;
      const record={version:1,session_id:submitted.sid,request_id:rid,client_id:this.env.clientId,body,draft:submitted.draft,phase:'preparing'};
      const current=()=>this.owns(ticket)&&this.match(submitted,this.context(),true)&&this.env.review()===review;
      let dispatched=false;
      try{
        const selection=this.env.selection||root.BiggyNativeSelection;
        if(!selection||typeof selection.ensure!=='function')throw Error('Voice selection is unavailable. Your draft is preserved.');
        const proof=await selection.ensure(submitted.sid,submitted.profile);
        if(!current())throw Error('Voice draft/context changed before preparation. Nothing was sent.');
        record.payload_digest=await this.env.digest(JSON.stringify(body,Object.keys(body).sort()));
        if(!current())throw Error('Voice draft/context changed before preparation. Nothing was sent.');
        this.env.write(record);
        const prepared=await this.env.api('prepare',{chat:body,draft:{text:submitted.draft,files:[]}});
        if(prepared?.state!=='prepared'||prepared.session_id!==submitted.sid||prepared.request_id!==rid||prepared.payload_digest!==record.payload_digest)throw Error('Voice request preparation is unconfirmed. Inspect '+rid+'; nothing was resent.');
        if(!current())throw Error('The selected conversation or draft changed. Request '+rid+' was prepared but was not dispatched.');
        record.phase='dispatching';this.env.write(record);dispatched=true;this.env.phase('thinking','Accepted · configured native planner · audio acknowledgment not requested');
        let result;try{
          const headers={'Content-Type':'application/json','X-Biggy-Voice-Selection':JSON.stringify(proof)};
          if(typeof this.env.sendSelected==='function')result=await this.env.sendSelected(body,headers);
          else if(typeof root.api==='function')result=await root.api('/api/chat',{method:'POST',retries:0,timeoutMs:185000,timeoutToast:false,headers,body:JSON.stringify(body)});
          else throw Error('Authenticated Voice send is unavailable.');
        }catch(error){
          record.phase='uncertain';this.env.write(record);
          if(typeof this.env.cancel==='function'){
            let settled=null;try{settled=await this.inspect();}catch(inner){settled=null;}
            if(settled?.state==='cancelled')throw Error('Request '+rid+' was refused before it started. Nothing was sent; your draft is preserved.');
          }
          throw Error('Request '+rid+' has an uncertain response. Inspect this exact request; nothing was resent.');
        }
        if(result?.local_voice_result!==true||result.session_id!==submitted.sid||result.request_id!==rid||result.delivery_state!=='completed'||result.output_selector?.request_id!==rid)throw Error('Retained Voice result is unqualified. Inspect '+rid+'; nothing was replayed.');
        record.phase='completed';this.env.write(record);
        if(!current())return {state:'context_changed',request_id:rid};
        this.env.clearDraft(submitted);await this.env.reload(submitted.sid);
        if(!this.owns(ticket))return {state:'context_changed',request_id:rid};
        if(result.local_voice_output_required===true)await this.env.output(submitted.sid,result.output_selector,()=>this.owns(ticket));
        return result;
      }finally{
        this.sending=false;if(this.ticket===ticket)this.ticket=null;
        if(!dispatched&&!record.payload_digest)this.env.phase('error','Voice preparation changed. Your draft was preserved.');
      }
    }
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={LocalVoice};else root.BiggyLocalVoice=LocalVoice;
})(typeof window==='undefined'?globalThis:window);
