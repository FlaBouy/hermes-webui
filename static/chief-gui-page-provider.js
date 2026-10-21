(() => {
  'use strict';
  const ROOM='212320ea54408196a7cdc61cb03f148a';
  const methods=new Set(['ensure','read','submit']);
  const timings=new WeakMap(),lastByPath=new Map();
  let latestAnchor=null,sequence=0;
  const mono=()=>performance.now();
  function bounds(value){
    const timing=timings.get(value);
    if(!timing)throw Error('Chief response timing unavailable. Reconnect Chief.');
    const now=mono(),elapsed=now-timing.received;
    if(!Number.isFinite(now)||elapsed<0||elapsed>5000||timing.received-timing.started>1000)throw Error('Chief response expired. Refreshing readiness.');
    return {lower:timing.server+elapsed,upper:timing.server+(now-timing.started),rtt:timing.received-timing.started};
  }
  function issuedAt(){
    if(!latestAnchor)throw Error('Chief timing not verified. Reconnect Chief.');
    const value=bounds(latestAnchor),anchor=timings.get(latestAnchor);
    if(value.upper-value.lower>1000||mono()-anchor.received>1000)throw Error('Chief response timing is stale. Refreshing readiness.');
    // Conservative server-time lower bound. The backend's unchanged1500ms
    // admission guard still checks every NEW command. No received field changes.
    return Math.floor(value.lower);
  }
  async function request(path,body,timeoutMs=8000){
    if(typeof window.api!=='function')throw Error('Chief gateway unavailable');
    const nonce=crypto.randomUUID(),own=++sequence,started=mono();
    const value=await window.api(path,{method:'POST',body:JSON.stringify({...body,clock_probe_id:nonce}),timeoutMs,retries:0,cache:'no-store'});
    const received=mono(),proof=value?.clock_receipt,rtt=received-started;
    if(!Number.isFinite(rtt)||rtt<0)throw Error('Chief network timing could not be verified.');
    if(proof?.schema!=='chief.clock-receipt.v1'||proof.room!==ROOM||proof.nonce!==nonce||!Number.isSafeInteger(proof.observed_at_ms))throw Error('Chief response clock could not be verified. Reconnect Chief.');
    if((['/api/chief-gui/read','/api/chief-gui/ensure','/api/chief-gui/submit'].includes(path)&&(value.schema!=='chief.gui-relay.v1'||value.room!==ROOM))
      ||(path.startsWith('/api/chief-gui/connect')&&value.schema!=='chief.connect-status.v1')
      ||(path.startsWith('/api/chief-gui/call/')&&value.schema!=='biggy.chief-call-handoff.v1'))throw Error('Chief response identity could not be verified.');
    const previous=lastByPath.get(path);
    if(previous&&(own<=previous.sequence||proof.observed_at_ms<=previous.server))throw Error('Chief response is stale or out of order.');
    lastByPath.set(path,{sequence:own,server:proof.observed_at_ms});
    const timing=Object.freeze({started,received,server:proof.observed_at_ms,nonce,sequence:own});timings.set(value,timing);
    if(rtt<=1000&&(!latestAnchor||timing.sequence>timings.get(latestAnchor).sequence))latestAnchor=value;
    return value;
  }
  async function call(method,input) {
    if (!methods.has(method) || input?.schema!=='chief.gui-relay.v1' || input.room!==ROOM) throw Error('Chief gateway unavailable');
    if (method==='submit') {
      const sessionId=window.biggyWorkspaceParentSessionId?.();
      if (typeof sessionId!=='string'||!sessionId||input.session_id!==sessionId) throw Error('Existing parent session unavailable');
    }
    const result=await request('/api/chief-gui/'+method,input);
    if (!result || result.schema!=='chief.gui-relay.v1' || result.room!==ROOM) throw Error('Unqualified Chief response');
    return result;
  }
  const native=async(action,body={})=>request('/api/chief-gui/call/'+action,body,6500);
  const recovery=async(action,body={})=>request('/api/chief-gui/recovery/'+action,body,6500);
  const connect=(path,body)=>request(path,body);
  window.__chiefGuiRelayProvider={
    connect:(request_id,trigger)=>connect('/api/chief-gui/connect',{request_id,trigger}),connectStatus:()=>connect('/api/chief-gui/connect/status',{}),
    ...Object.fromEntries([...methods].map(m=>[m,input=>call(m,input)])),
    recoveryStatus:()=>recovery('status'),recoveryRequest:(request_id,action)=>recovery('request',{request_id,action}),
    callRequest:()=>native('request',{request_id:crypto.randomUUID(),issued_at_ms:issuedAt()}),
    callEnd:request_id=>native('end',{request_id,issued_at_ms:issuedAt()}),callStatus:()=>native('status'),
    callRecover:(request_id,recovery_id)=>native('recover',{request_id,recovery_id,issued_at_ms:issuedAt()}),
    callReturn:request_id=>native('return',{request_id,owner_confirmed:true}),
    timeBounds:bounds,
    copyTiming:(source,destination)=>{const value=timings.get(source);if(!value)throw Error('Chief timing unavailable');timings.set(destination,value);return destination;}
  };
})();
