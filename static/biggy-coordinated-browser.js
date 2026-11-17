/* Server-authorized browser audio; original-page cleanup receipt is retained. */
(function(root){
 'use strict';
 class CoordinatedBrowserTurn {
  constructor(env){this.e=env;this.current=null;this.pending=null;}
  read(){const value=this.e.storage.getItem(this.e.key);if(!value)return null;const row=JSON.parse(value);if(row.version!==1||row.client_id!==this.e.clientId||typeof row.cleanup_token!=='string'||typeof row.playback_id!=='string')throw Error('Voice cleanup receipt is unreadable.');return row;}
  state(){try{const row=this.read();return {pending:!!row,phase:row?.phase||'idle',session_id:row?.session_id,client_id:row?.client_id,playback_id:row?.playback_id,live:!!this.current};}catch(_){return {pending:true,phase:'unknown',live:!!this.current};}}
  async cleanupStopped(event){
   if(event?.isTrusted!==true||this.current)throw Error('Use the original stopped browser’s Stop control.');
   const row=this.read();if(!row||row.phase!=='stopped_pending_cleanup')throw Error('The original playback has not reported that it stopped.');
   row.phase='cleanup_attempted_unknown';this.e.storage.setItem(this.e.key,JSON.stringify(row));
   const reply=await this.e.cleanup({...row,stopped:true});
   if(reply?.ok!==true||reply.cleanup_acknowledged!==true||reply.session_id!==row.session_id||reply.client_id!==row.client_id||reply.playback_id!==row.playback_id)throw Error('Voice cleanup remains unconfirmed.');
   const saved=this.read();if(saved?.playback_id===row.playback_id&&saved?.cleanup_token===row.cleanup_token)this.e.storage.removeItem(this.e.key);
   return true;
  }
  write(row){if(this.read())throw Error('Previous browser audio needs exact cleanup.');this.e.storage.setItem(this.e.key,JSON.stringify(row));}
  async confirmStopped(event){
   const op=this.pending;if(event?.isTrusted!==true||this.current||!op||!op.record)return false;
   const row=this.read();if(!row||row.playback_id!==op.record.playback_id||row.cleanup_token!==op.record.cleanup_token)return false;
   if(!op.stopped){try{op.stopped=await this.e.stopSink()===true;}catch(_){op.stopped=false;}if(!op.stopped)return false;}
   try{
    let result;
    if(row.phase==='cleanup_attempted_unknown')result=await this.e.cleanupStatus(op,row);
    else if(['claim_pending','generating','playing','stopped_pending_cleanup'].includes(row.phase)){
     row.phase='cleanup_attempted_unknown';this.e.storage.setItem(this.e.key,JSON.stringify(row));
     result=await this.e.cleanup({...row,stopped:true});
    }else return false;
    if(result?.ok!==true||result.cleanup_acknowledged!==true||result.session_id!==row.session_id||result.client_id!==row.client_id||result.playback_id!==row.playback_id)return false;
    if(result.state!==undefined&&result.state!=='stopped')return false;
    const saved=this.read();if(saved?.playback_id!==row.playback_id||saved?.cleanup_token!==row.cleanup_token)return false;
    this.e.storage.removeItem(this.e.key);op.record=null;if(this.pending===op)this.pending=null;return true;
   }catch(_){return false;}
  }
  async begin(session,turn,text,lease,mode='audio',documentOnly=false,beforeSubmit=null){
   if(this.current||this.pending||this.read())throw Error('Previous browser audio needs exact cleanup.');
   if(!['audio','displayed'].includes(mode))throw Error('Voice delivery mode is invalid.');
   let finish;const op={session,turn,lease,mode,request:'',abort:new AbortController(),stopWanted:false,stopped:true,record:null,done:new Promise(resolve=>finish=resolve)};this.current=op;
   try{
    const ready=await this.e.api('coordinator-ready',{session_id:session,lease});if(ready?.ready!==true)throw Error('Voice coordination is unavailable.');
    if(op.stopWanted||(beforeSubmit&&!beforeSubmit()))throw Error('Voice turn stopped before submission.');
    const accepted=await this.e.api('coordinator-start',{session_id:session,turn_id:turn,lease,text,delivery_mode:mode,...(documentOnly?{document_only:true}:{})},
     beforeSubmit?{headers:{'Content-Type':'application/json','X-Biggy-Olympus-Context':'native-chat'}}:undefined);
    if(accepted?.accepted!==true||accepted.session_id!==session||accepted.turn_id!==turn||typeof accepted.request_id!=='string')throw Error('Voice turn admission is unconfirmed.');
    op.request=accepted.request_id;
    if(op.stopWanted){if(this.current===op)this.current=null;this.e.finished?.(op,'interrupted');finish();return {accepted:true,request_id:op.request};}
    this.e.accepted?.(op);
    this.run(op).then(finish,finish);return {accepted:true,request_id:op.request};
   }catch(error){if(this.current===op)this.current=null;finish();throw error;}
  }
  body(op,extra={}){return {session_id:op.session,turn_id:op.turn,lease:op.lease,...extra};}
  async run(op){
   let result='unknown';op.stage='awaiting_decision';
   try{
    const deadline=this.e.now()+190000;let state;
    while(this.e.now()<deadline&&!op.stopWanted){
     const status=await this.e.api('coordinator-status',this.body(op));
     if(status?.state==='status_temporarily_busy'&&status.auto_resend===false){await this.e.sleep(200);continue;}
     if(status?.session_id!==op.session||status.turn_id!==op.turn||status.request_id!==op.request)throw Error('Voice status identity changed.');
     state=status.state;if(state==='awaiting_output_authority')break;
     if(state==='transferred'){result='transferred';return result;}
     if(['unknown','output_unknown'].includes(state))throw Error('Voice outcome is unconfirmed.');
     if(!['accepted','provider_running','coordinating'].includes(state))throw Error('Voice status is unavailable.');
     await this.e.sleep(200);
    }
    if(op.stopWanted)return 'interrupted';if(state!=='awaiting_output_authority')throw Error('Voice decision timed out.');
    if(op.mode==='displayed'){
     const displayed=await this.e.api('coordinator-result',this.body(op));
     if(displayed?.state!=='displayed'||displayed.request_id!==op.request)throw Error('Text delivery is unconfirmed.');
     result='completed';return result;
    }
    const record=op.record={version:1,session_id:op.session,client_id:this.e.clientId,playback_id:this.e.uuid(),cleanup_token:this.e.secret(),phase:'claim_pending'};this.write(record);
    const identity={client_id:record.client_id,playback_id:record.playback_id,cleanup_token:record.cleanup_token};
    // One attempt only: the server may reserve output even if the reply is lost.
    const reserved=await this.e.api('coordinator-result',this.body(op,identity));
    if(reserved?.state!=='output_reserved'||reserved.request_id!==op.request||reserved.operation_id!==record.playback_id||typeof reserved.result?.text!=='string')throw Error('Voice output reservation is unconfirmed.');
    const chars=Array.from(reserved.result.text);if(!chars.length||chars.length>24000)throw Error('Voice output bounds are invalid.');
    op.stage='authorized';op.authorizedText=reserved.result.text;op.projection=Promise.resolve().then(()=>this.e.authorized?.(op,op.authorizedText)).catch(()=>this.e.diagnostic?.('display','Error'));
    let offset=0;while(offset<chars.length&&!op.stopWanted){
     op.stage='segment';const segment=await this.e.api('coordinator-browser-segment',this.body(op,{...identity,offset}));
     if(segment?.playback_id!==record.playback_id||segment.offset!==offset||!Number.isSafeInteger(segment.next_offset)||segment.next_offset<=offset||segment.next_offset>chars.length||segment.total_chars!==chars.length||segment.text!==chars.slice(offset,segment.next_offset).join(''))throw Error('Voice segment identity changed.');
     const proof={...identity,offset,next_offset:segment.next_offset};record.phase='generating';this.e.storage.setItem(this.e.key,JSON.stringify(record));
     op.stage='audio_fetch';const audio=await this.e.audio(this.body(op,proof),op.abort.signal);if(op.stopWanted)break;
     record.phase='playing';this.e.storage.setItem(this.e.key,JSON.stringify(record));op.stopped=false;op.stage='playback';
     let played;try{played=await this.e.play(audio,op);op.stopped=played?.stopped===true;}
     catch(error){try{op.stopped=await this.e.stopSink()===true;}catch(_){op.stopped=false;}throw error;}
     if(played?.state!=='completed'||!op.stopped||op.stopWanted)break;
     op.stage='receipt';const receipt=await this.e.api('coordinator-browser-receipt',this.body(op,{...proof,state:'completed',stopped:true}));
     if(receipt?.completed_chars!==segment.next_offset||receipt.total_chars!==chars.length)throw Error('Voice playback receipt is unconfirmed.');
     offset=segment.next_offset;
    }
    if(op.stopWanted||offset!==chars.length)throw Error('Voice playback was interrupted.');
    op.stage='complete';const completed=await this.e.api('coordinator-browser-complete',this.body(op,identity));
    if(completed?.state!=='completed')throw Error('Voice history receipt is unconfirmed.');
    this.e.storage.removeItem(this.e.key);op.record=null;result='completed';return result;
   }catch(error){this.e.diagnostic?.(op.stage,error?.name||'Error');this.e.status('Voice delivery is unconfirmed. Nothing was resent.');return result;}
   finally{
    // No cleanup until the actual local sink is stopped and pending fetch/play
    // has returned. A lost cleanup leaves the original receipt on this page.
    if(op.record&&op.stopped){
     op.stage='cleanup';op.record.phase='stopped_pending_cleanup';this.e.storage.setItem(this.e.key,JSON.stringify(op.record));
     op.record.phase='cleanup_attempted_unknown';this.e.storage.setItem(this.e.key,JSON.stringify(op.record));
     try{const r=await this.e.cleanup({...op.record,stopped:true});if(r?.ok===true&&r.cleanup_acknowledged===true&&r.session_id===op.record.session_id&&r.client_id===op.record.client_id&&r.playback_id===op.record.playback_id){this.e.storage.removeItem(this.e.key);op.record=null;}}catch(_){}
    }
    if(op.record)this.pending=op;
    if(this.current===op)this.current=null;this.e.finished?.(op,result);
   }
  }
  async stop(){
   const op=this.current;if(!op)return !this.read();
   op.stopWanted=true;op.abort.abort();try{if(await this.e.stopSink()===true)op.stopped=true;}catch(_){}
   // The caller may impose a UI timeout, but must not clear the receipt while
   // a fetch or audio element is still unresolved.
   let timer;try{const settled=await Promise.race([op.done.then(()=>true),new Promise(resolve=>{timer=setTimeout(()=>resolve(false),2500);})]);return settled&&!op.record;}finally{clearTimeout(timer);}
  }
 }
 if(typeof module!=='undefined'&&module.exports)module.exports={CoordinatedBrowserTurn};else root.BiggyCoordinatedBrowserTurn=CoordinatedBrowserTurn;
})(typeof window==='undefined'?globalThis:window);
