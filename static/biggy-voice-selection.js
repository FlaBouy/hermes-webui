/* Explicit pedal routing selection; audio ownership remains server-governed. */
(function(root){
  'use strict';
  const EPOCH=/^[a-f0-9]{32}$/;
  class CaptureArbiter {
    constructor(busy=()=>false){this.owner=null;this.externalBusy=busy;}
    acquire(engine){
      if(this.owner||this.externalBusy(engine))return null;
      const token=Object.freeze({engine});this.owner=token;return token;
    }
    release(token){if(!token||this.owner!==token)return false;this.owner=null;return true;}
    busy(except=''){return !!(this.owner&&this.owner.engine!==except)||this.externalBusy(except);}
    kind(){return this.owner?.engine||'';}
  }
  class VoiceSelection {
    constructor(env){
      this.env=env;this.serial=0;this.intent=null;this.receipt=null;this.inFlight=false;this.flightKind='';this.pendingSelection=null;
      this.observed=null;this.observationSerial=0;this.lastObservationAt=-Infinity;
      this.stream=null;this.controllerId='';this.pressNonces=new Set();this.uploadNonces=new Set();this.ackedPress=null;
      this.contextKey=this.key();this.diagnosticRows=[];
      try{const value=env.load?.();if(this.valid(value))this.receipt=Object.freeze({...value});}catch(_){}
      this.publish(this.receipt?'retained':'unbound');
    }
    // Volatile bounded metadata only: no press/upload nonces, prose, audio,
    // leases, exception messages or HTTP bodies. Reading never changes state.
    diagnostic(reason,data=null,status=null){
      const row={at_ms:this.env.now(),reason,state:this.state||'initial'};
      for(const key of ['session_id','selection_epoch','controller_id','press_id'])
        if(typeof data?.[key]==='string'&&/^[A-Za-z0-9._-]{1,128}$/.test(data[key]))row[key]=data[key];
      if(Number.isInteger(status)&&status>=100&&status<=599)row.http_status=status;
      this.diagnosticRows.push(Object.freeze(row));
      if(this.diagnosticRows.length>64)this.diagnosticRows.shift();
    }
    diagnostics(){return this.diagnosticRows.map(row=>({...row}));}
    context(){return this.env.context()||{};}
    key(){const c=this.context();return JSON.stringify([c.session_id||'',c.profile||'',c.writable===true]);}
    eligible(){const c=this.context();return c.profile==='biggy'&&c.writable===true&&typeof c.session_id==='string'&&/^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$/.test(c.session_id);}
    valid(value){return !!value&&value.selected===true&&EPOCH.test(value.epoch||'')&&value.client_id===this.env.clientId&&typeof value.session_id==='string'&&Number.isFinite(value.expires_at)&&value.expires_at*1000>this.env.now();}
    changed(){
      const key=this.key();
      if(key!==this.contextKey){this.contextKey=key;this.serial++;this.observationSerial++;this.intent=null;this.closeController();this.publish('selection_changed');}
    }
    publish(state,reason=''){
      this.state=state;this.reason=reason;
      this.env.changed?.({state,reason,receipt:this.receipt,observed:this.observed,controllerId:this.controllerId,context:this.context(),eligible:this.eligible()});
    }
    clear(state,reason){this.closeController();this.receipt=null;try{this.env.save?.(null);}catch(_){}this.publish(state,reason);}
    createIntent(event,{session_id=null,kind='select'}={}){
      if(event?.isTrusted!==true)return null;
      this.changed();this.closeController();
      const intent=Object.freeze({serial:++this.serial,at:this.env.now(),session_id,kind});
      this.intent=intent;return intent;
    }
    current(intent,key){return this.intent===intent&&this.serial===intent.serial&&this.key()===key&&this.eligible()&&this.env.now()-intent.at<=30000;}
    metadata(value){
      return !!value&&typeof value.selected==='boolean'&&(value.epoch===null||EPOCH.test(value.epoch||''))
        &&(value.epoch===null||(typeof value.session_id==='string'&&typeof value.client_id==='string'&&Number.isFinite(value.expires_at)));
    }
    async observe({force=false}={}){
      if(!force&&this.env.now()-this.lastObservationAt<10000)return this.observed;
      this.lastObservationAt=this.env.now();const version=++this.observationSerial;
      try{
        const value=await this.env.api('selection');
        if(version!==this.observationSerial||!this.metadata(value))return null;
        this.observed=Object.freeze({...value});
        if(!this.recoverObservedController(value))this.publish(this.state,this.reason);
        return this.observed;
      }catch(_){if(version===this.observationSerial)this.publish('presence_unknown','Server pedal target is unconfirmed.');}
      return null; // Never return a previous successful observation as fresh proof.
    }

    recoverObservedController(value){
      const receipt=this.receipt;
      // A read-only absence may reopen only the exact retained/current target.
      // It never selects a target or acknowledges/replays a physical press.
      if(!receipt||!this.valid(receipt)||!this.eligible()||this.context().session_id!==receipt.session_id
        ||this.intent||this.pendingSelection||(this.inFlight&&this.flightKind!=='renew')
        ||!this.metadata(value)||value.selected!==true||value.controller_connected!==false||value.controller_id!==null
        ||value.session_id!==receipt.session_id||value.client_id!==this.env.clientId
        ||value.epoch!==receipt.epoch||value.expires_at!==receipt.expires_at)return false;
      if(this.stream?.readyState===0){
        this.controllerId='';this.ackedPress=null;
        this.publish('awaiting_controller','Selecting browser connection is reconnecting; physical input is not ready.');
        return true;
      }
      this.closeController();
      this.publish('controller_unavailable','Server reports no selecting browser connection; reconnecting this exact selection.');
      if(!this.inFlight)this.connectController();
      return true;
    }
    closeController(){
      const stream=this.stream;this.stream=null;this.controllerId='';this.ackedPress=null;
      try{stream?.close();}catch(_){}
    }
    controlCurrent(stream,receipt){
      return this.stream===stream&&this.receipt===receipt&&this.valid(receipt)&&this.eligible()
        &&this.context().session_id===receipt.session_id&&!this.intent&&!this.pendingSelection&&(!this.inFlight||this.flightKind==='renew');
    }
    connectController(){
      const receipt=this.receipt;
      if(!receipt||!this.valid(receipt)||!this.eligible()||this.context().session_id!==receipt.session_id)return;
      if(this.stream)return;
      if(!this.env.events){this.publish('controller_unavailable');return;}
      let stream;
      const identity=data=>data&&data.session_id===receipt.session_id&&data.selection_epoch===receipt.epoch&&data.client_id===this.env.clientId;
      try{stream=this.env.events(receipt,{
        ready:data=>{
          if(!this.controlCurrent(stream,receipt)||!identity(data)||typeof data.controller_id!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(data.controller_id))return;
          this.controllerId=data.controller_id;this.diagnostic('controller_ready',data);this.publish('linked');
        },
        intent:data=>this.acknowledge(stream,receipt,data),
        upload:data=>this.acknowledge(stream,receipt,data,true),
        error:()=>{if(this.stream===stream){this.diagnostic('controller_error');if(stream.readyState===2){this.stream=null;try{stream.close();}catch(_){}}this.controllerId='';this.publish('controller_unavailable','Selecting browser connection is unavailable; physical input is not ready.');void this.observe();}},
      });}catch(_){this.publish('controller_unavailable','Selecting browser connection could not open.');return;}
      this.stream=stream;this.publish('awaiting_controller');
    }
    async acknowledge(stream,receipt,data,upload=false){
      const ackKey=this.key(),ackSerial=this.serial;
      const suppression=()=>{
        if(!['linked','input_busy'].includes(this.state))return 'controller_state';
        if(this.stream!==stream||this.receipt!==receipt)return 'controller_replaced';
        if(!this.valid(receipt))return 'selection_expired';
        if(!this.eligible()||this.context().session_id!==receipt.session_id)return 'selection_context';
        if(this.intent||this.pendingSelection||(this.inFlight&&this.flightKind!=='renew'))return 'selection_changing';
        if(!this.controllerId||data?.controller_id!==this.controllerId)return 'controller_mismatch';
        if(data.session_id!==receipt.session_id||data.selection_epoch!==receipt.epoch||data.client_id!==this.env.clientId)return 'selection_identity';
        if(typeof data.press_id!=='string'||!/^[A-Za-z0-9._-]{1,128}$/.test(data.press_id)
          ||typeof data.press_nonce!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(data.press_nonce))return 'press_identity';
        if(!Number.isSafeInteger(data.expires_at_ms)||data.expires_at_ms<=this.env.now())return 'press_expired';
        if(upload&&(typeof data.upload_nonce!=='string'||!/^[A-Za-z0-9_-]{1,128}$/.test(data.upload_nonce)
          ||!this.ackedPress||!['session_id','selection_epoch','client_id','controller_id','press_id','press_nonce'].every(key=>this.ackedPress[key]===data[key])))return 'upload_identity';
        return '';
      };
      const current=()=>!suppression();
      const seen=upload?this.uploadNonces:this.pressNonces,nonce=upload?data?.upload_nonce:data?.press_nonce;
      this.diagnostic(upload?'upload_received':'press_received',data);
      const reason=suppression();
      if(reason||seen.has(nonce)){this.diagnostic(reason||'duplicate_nonce',data);return false;}
      seen.add(nonce);if(seen.size>128)seen.delete(seen.values().next().value);
      try{
        this.diagnostic('prepare_start',data);
        if(!this.env.preparePhysical||!await this.env.preparePhysical(data)){this.diagnostic('prepare_busy',data);if(current())this.publish('input_busy','Another input or voice context is active. This press was not acknowledged; nothing was uploaded.');return false;}
        if(!current()){this.diagnostic(suppression(),data);return false;}
        this.diagnostic('ack_attempt',data);
        const body={session_id:receipt.session_id,client_id:this.env.clientId,selection_epoch:receipt.epoch,
          controller_id:this.controllerId,press_id:data.press_id,press_nonce:data.press_nonce,...(upload?{upload_nonce:data.upload_nonce}:{})};
        const response=await this.env.api(upload?'physical-upload-ack':'physical-ack',body);
        if(!current()){this.diagnostic(suppression(),data);return false;}
        if(response?.ok!==true||Object.keys(body).some(key=>response[key]!==body[key]))throw Error('Physical acknowledgment identity was not confirmed.');
        this.diagnostic('ack_confirmed',data);
        if(!upload)this.ackedPress=Object.freeze({...body});
        else {
          try { this.env.uploadAcknowledged?.(response); } catch (_) { /* Presentation cannot alter the acknowledgment. */ }
        }
        this.publish('linked');return true;
      }catch(error){
        this.diagnostic('ack_failed',data,error?.status);
        if(this.receipt===receipt&&this.stream===stream&&this.key()===ackKey&&this.serial===ackSerial){
          if(error?.status===409){
            // An expired/cancelled challenge is a failed press, not evidence that
            // the user's explicit selection was revoked. Re-read the exact
            // selection/controller; never resend the press or buffered audio.
            this.publish('controller_unavailable','This press was not acknowledged. Checking the pedal link; nothing was resent.');
            const key=this.key(),serial=this.serial,controllerId=this.controllerId;
            void this.observe({force:true}).then(value=>{
              if(!value||this.receipt!==receipt||this.key()!==key||this.serial!==serial
                  ||this.stream!==stream||this.controllerId!==controllerId)return;
              if(value.selected!==true||value.session_id!==receipt.session_id
                  ||value.epoch!==receipt.epoch||value.client_id!==this.env.clientId
                  ||value.expires_at!==receipt.expires_at){
                this.clear('revoked','Server selection changed or expired. Explicit selection required.');return;
              }
              if(this.controlCurrent(stream,receipt)&&value.controller_connected===true&&value.controller_id===controllerId)
                this.publish('linked','Previous press was not acknowledged; nothing was resent.');
            });
          } else {
            this.publish('controller_unavailable','Physical acknowledgment is unconfirmed. Nothing was uploaded or resent.');
            void this.observe();
          }
        }
        return false;
      }
    }
    finishFlight(consumed=null){
      this.inFlight=false;this.flightKind='';
      if(consumed&&this.intent===consumed)this.intent=null;
      const pending=this.pendingSelection;this.pendingSelection=null;
      if(pending)this.select(pending.intent).then(pending.resolve,()=>pending.resolve(false));
      else if(this.receipt&&this.eligible()&&this.context().session_id===this.receipt.session_id)this.connectController();
      else if(this.state==='linking')this.publish('selection_changed');
    }
    async select(intent){
      if(!intent||this.intent!==intent||intent.serial!==this.serial||!this.eligible())return false;
      if(this.inFlight){
        if(this.pendingSelection)this.pendingSelection.resolve(false);
        return new Promise(resolve=>{this.pendingSelection={intent,resolve};});
      }
      const key=this.key(),sid=this.context().session_id;
      this.contextKey=key;
      if((intent.session_id&&intent.session_id!==sid)||this.env.now()-intent.at>30000){this.intent=null;this.publish('stale_intent');return false;}
      // Consume before the first await. A failed/ambiguous select is never retried.
      this.intent=Object.freeze({...intent,consumed:true});
      const consumed=this.intent;
      this.inFlight=true;this.flightKind='select';this.publish('linking');
      try{
        const observedVersion=++this.observationSerial;
        const observed=await this.env.api('selection');
        if(observedVersion===this.observationSerial&&this.metadata(observed))this.observed=Object.freeze({...observed});
        if(!this.current(consumed,key))return false;
        if(!observed||!(observed.epoch===null||EPOCH.test(observed.epoch||'')))throw Error('Selection status is unavailable.');
        const response=await this.env.api('selection-select',{session_id:sid,client_id:this.env.clientId,expected_epoch:observed.epoch});
        if(!this.current(consumed,key))return false;
        if(response?.accepted!==true||!this.valid(response)||response.session_id!==sid)throw Error('Selection acknowledgment did not match this conversation.');
        this.receipt=Object.freeze({...response});this.observationSerial++;this.observed=this.receipt;this.env.save?.(this.receipt);this.publish('route_selected');return true;
      }catch(error){
        if(this.current(consumed,key)){this.clear(error?.status===409?'conflict':'unconfirmed',error?.message||'Selection was not confirmed.');void this.observe({force:true});}
        return false;
      }finally{this.finishFlight(consumed);}
    }
    async renew(){
      this.changed();
      if(this.inFlight)return false;
      const receipt=this.receipt;
      if(!receipt){this.publish('unbound');return false;}
      if(!this.valid(receipt)){this.clear('expired','Selection expired. Explicitly link the intended conversation again.');return false;}
      if(!this.eligible()||receipt.session_id!==this.context().session_id){this.publish('different_target');return false;}
      const key=this.key(),serial=this.serial;this.inFlight=true;this.flightKind='renew';
      try{
        const response=await this.env.api('selection-renew',{session_id:receipt.session_id,client_id:this.env.clientId,expected_epoch:receipt.epoch});
        if(this.key()!==key||this.serial!==serial||this.receipt!==receipt||!this.eligible())return false;
        if(response?.accepted!==true||!this.valid(response)||response.session_id!==receipt.session_id||response.epoch!==receipt.epoch||response.expires_at!==receipt.expires_at)throw Error('Selection renewal did not match its original receipt.');
        this.observationSerial++;this.observed=Object.freeze({...response});
        if(!this.recoverObservedController(response))this.publish(this.controllerId?'linked':'route_selected');return true;
      }catch(error){
        if(this.key()===key&&this.serial===serial&&this.receipt===receipt){
          if(error?.status===409||error?.status===404||error?.status===410)this.clear('revoked',error?.message||'Selection changed or expired. Explicit selection required.');
          else this.publish('presence_unknown','Pedal link presence is unconfirmed. Nothing was resent.');
        }
        return false;
      }finally{this.finishFlight();}
    }
    async disconnect(event){
      if(event?.isTrusted!==true||this.inFlight||!this.receipt)return false;
      this.changed();const receipt=this.receipt,key=this.key(),serial=++this.serial;this.intent=null;this.inFlight=true;this.flightKind='disconnect';
      try{
        const response=await this.env.api('selection-disconnect',{session_id:receipt.session_id,client_id:this.env.clientId,expected_epoch:receipt.epoch});
        if(this.serial!==serial||this.key()!==key||this.receipt!==receipt)return false;
        if(response?.accepted!==true||response.selected!==false||response.session_id!==receipt.session_id||response.client_id!==this.env.clientId||response.reason!=='explicitly_disconnected')throw Error('Disconnect was not confirmed.');
        this.observationSerial++;this.observed=Object.freeze({...response});this.clear('disconnected');return true;
      }catch(error){if(this.serial===serial)this.publish('disconnect_unconfirmed',error?.message||'Disconnect unconfirmed; audio ownership was not changed.');return false;}
      finally{this.finishFlight();}
    }
  }
  if(typeof module!=='undefined'&&module.exports)module.exports={VoiceSelection,CaptureArbiter};
  else {
    root.BiggyVoiceSelection=VoiceSelection;
    root.BiggyCapture=new CaptureArbiter(engine=>{
      const micLive=typeof root._gptVoiceMicLive==='function'&&root._gptVoiceMicLive();
      const handsfree=typeof root._voiceModeActive==='function'&&root._voiceModeActive();
      return (!!root._micActive&&engine!=='dictation')||(handsfree&&engine!=='handsfree')
        ||(micLive&&engine!=='api_voice')||!!root.__biggyBrowserAudioActive||!!root.__biggyServerAudioActive
        ||!!root.speechSynthesis?.speaking||!!root.__hermesNativeTtsBusy?.()||!!root.__biggyRetainedOutputActive;
    });
  }
})(typeof window==='undefined'?globalThis:window);
