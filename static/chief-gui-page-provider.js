(() => {
  'use strict';
  const ROOM='212320ea54408196a7cdc61cb03f148a';
  const methods=new Set(['ensure','read','submit']);
  async function call(method,input) {
    if (!methods.has(method) || input?.schema!=='chief.gui-relay.v1' || input.room!==ROOM || typeof window.api!=='function') throw Error('Chief gateway unavailable');
    if (method==='submit') {
      const sessionId=window.biggyWorkspaceParentSessionId?.();
      if (typeof sessionId!=='string'||!sessionId||input.session_id!==sessionId) throw Error('Existing parent session unavailable');
    }
    // Existing API wrapper supplies its CSRF token. No page pairing key or Chrome dependency.
    const result=await window.api('/api/chief-gui/'+method,{method:'POST',body:JSON.stringify(input),timeoutMs:8000,retries:0});
    if (!result || result.schema!=='chief.gui-relay.v1' || result.room!==ROOM) throw Error('Unqualified Chief response');
    return result;
  }
  const native=async(action,body={})=>{if(typeof window.api!=='function')throw Error('Chief gateway unavailable');return window.api('/api/chief-gui/call/'+action,{method:'POST',body:JSON.stringify(body),timeoutMs:6500,retries:0});};
  const recovery=async(action,body={})=>{if(typeof window.api!=='function')throw Error('Chief gateway unavailable');return window.api('/api/chief-gui/recovery/'+action,{method:'POST',body:JSON.stringify(body),timeoutMs:6500,retries:0});};
  window.__chiefGuiRelayProvider={...Object.fromEntries([...methods].map(m=>[m,input=>call(m,input)])),recoveryStatus:()=>recovery('status'),recoveryRequest:(request_id,action)=>recovery('request',{request_id,action}),callRequest:()=>native('request',{request_id:crypto.randomUUID(),issued_at_ms:Date.now()}),callEnd:request_id=>native('end',{request_id,issued_at_ms:Date.now()}),callStatus:()=>native('status'),callReturn:request_id=>native('return',{request_id,owner_confirmed:true})};
})();
