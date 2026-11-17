/* Isolated candidate: request-scoped OpenCode admission recovery. */
(function(){'use strict';
  let busy=false, bound='';
  const current=()=>typeof S!=='undefined'&&S.session?.agent_runtime==='opencode'?S.session:null;
  const key=s=>'opencode-start:'+String(S.activeProfile||s.profile||'default')+':'+s.session_id;
  const draftKey=s=>'opencode-recovered-draft:'+String(S.activeProfile||s.profile||'default')+':'+s.session_id;
  function localRecord(s){try{const v=JSON.parse(localStorage.getItem(key(s))||'null');return v&&v.session_id===s.session_id&&typeof v.request_id==='string'?v:null}catch(_){return null}}
  function ensureBar(){
    let bar=document.getElementById('opencodeStartRecovery');if(bar)return bar;
    const host=document.getElementById('composerWrap')||document.getElementById('msg')?.parentElement;
    if(!host)return null;bar=document.createElement('section');bar.id='opencodeStartRecovery';bar.setAttribute('role','status');bar.hidden=true;
    const label=document.createElement('span');label.className='startRecoveryLabel';bar.append(label);
    const check=document.createElement('button');check.type='button';check.textContent='Check work';check.onclick=()=>act('reconcile');bar.append(check);
    const cancel=document.createElement('button');cancel.type='button';cancel.textContent='Cancel if not started';cancel.onclick=()=>act('cancel');bar.append(cancel);
    host.prepend(bar);return bar;
  }
  function showRecoveredDraft(s,draft){
    let box=document.getElementById('opencodeRecoveredDraft');
    if(!box){
      box=document.createElement('section');box.id='opencodeRecoveredDraft';box.setAttribute('role','status');
      const title=document.createElement('strong');title.textContent='Original unsent draft';box.append(title);
      const content=document.createElement('pre');content.className='recoveredDraftText';box.append(content);
      const files=document.createElement('span');files.className='recoveredDraftFiles';box.append(files);
      const restore=document.createElement('button');restore.type='button';restore.textContent='Restore draft to composer';
      restore.onclick=()=>{const input=document.getElementById('msg');if(!input||input.value.trim()){showToast('Your current draft is unchanged. Clear it before restoring the original.',6000,'error');return;}
        input.value=box.querySelector('.recoveredDraftText').textContent;box.dataset.restoredDraftId=localStorage.getItem(draftKey(s))||'';input.dispatchEvent(new Event('input',{bubbles:true}));
        showToast('Original text restored. Reattach any files before sending.',6000);};box.append(restore);
      const dismiss=document.createElement('button');dismiss.type='button';dismiss.textContent='Dismiss saved draft';dismiss.onclick=()=>{localStorage.removeItem(draftKey(s));box.remove();};box.append(dismiss);
      (document.getElementById('composerWrap')||document.body).prepend(box);
    }
    box.querySelector('.recoveredDraftText').textContent=draft.text||'';
    box.querySelector('.recoveredDraftFiles').textContent=(draft.files||[]).length?' Original attachments must be reattached.':'';
    box.dataset.sessionId=s.session_id;box._recoveredFiles=Array.isArray(draft.files)?draft.files:[];
  }
  async function refresh(){
    const s=current(),bar=ensureBar();if(!bar)return;
    const priorBox=document.getElementById('opencodeRecoveredDraft');
    if(priorBox&&(!s||priorBox.dataset.sessionId!==s.session_id))priorBox.remove();
    if(!s){bar.hidden=true;bound='';return}
    let local=localRecord(s);const sid=s.session_id;
    try{
      const draftId=localStorage.getItem(draftKey(s));
      if(priorBox&&priorBox.dataset.sessionId===sid&&!draftId)priorBox.remove();
      const requested=local?.request_id||draftId;
      const q='/api/opencode/start-reservation?session_id='+encodeURIComponent(sid)+(requested?'&request_id='+encodeURIComponent(requested):'');
      const data=await api(q,{retries:0,timeoutMs:8000,timeoutToast:false});
      if(!current()||current().session_id!==sid)return;
      if(data.requested_state==='cancelled'&&data.requested_draft&&(localStorage.getItem(draftKey(s))===requested||localRecord(s)?.request_id===requested)){localStorage.setItem(draftKey(s),requested);showRecoveredDraft(s,data.requested_draft)}
      if(local && (data.requested_state==='settled'||data.requested_state==='cancelled')){localStorage.removeItem(key(s));local=null}
      const rid=data.request_id||local?.request_id;
      const held=!!data.held||!!local;
      bar.hidden=!held;bound=held?sid:'';
      if(!held)return;
      bar.querySelector('.startRecoveryLabel').textContent='OpenCode request '+(rid||'unknown')+' needs checking. Do not resend it. ';
      bar.querySelectorAll('button')[1].disabled=!rid || (data.state && data.state!=='prepared');
    }catch(_){bar.hidden=false;bound=sid;bar.querySelector('.startRecoveryLabel').textContent='OpenCode status unavailable. Do not resend until it is checked. ';bar.querySelectorAll('button')[1].disabled=true}
  }
  async function act(action){
    if(busy)return;const s=current();if(!s||bound!==s.session_id)return;busy=true;
    try{
      const local=localRecord(s);const q='/api/opencode/start-reservation?session_id='+encodeURIComponent(s.session_id)+(local?'&request_id='+encodeURIComponent(local.request_id):'');
      const status=await api(q,{retries:0,timeoutMs:8000,timeoutToast:false});
      const rid=status.request_id||local?.request_id;
      if(action==='cancel'){
        if(!rid)throw Error('Original request identity is unavailable.');
        const result=await api('/api/opencode/start-cancel',{method:'POST',retries:0,body:JSON.stringify({session_id:s.session_id,request_id:rid})});
        if(result.state!=='cancelled'||result.request_id!==rid)throw Error('Cancellation not confirmed.');
        localStorage.setItem(draftKey(s),rid);
        showToast('The unstarted request was cancelled. A late arrival will be rejected.',6000);
      }else{
        if(!status.held || status.state==='prepared'){showToast('No native start is confirmed; cancel the original unstarted request to close it.',6000);}
        else {const result=await api('/api/opencode/recovery',{method:'POST',retries:0,body:JSON.stringify({session_id:s.session_id,action:'reconcile'})});if(result.draft_preserved&&rid)localStorage.setItem(draftKey(s),rid);showToast(result.message||'Recovery checked.',6000);}
      }
      await refresh();
    }catch(_){showToast('The original request is still unresolved. Nothing was resent.',6000,'error');await refresh()}
    finally{busy=false}
  }
  // Hide a recovered draft only after its exact restored content and files were
  // accepted as a new turn. The server-side original remains in the journal.
  window.__retireSubmittedOpenCodeDraft=(sid,profile,text,files,start)=>{
    const box=document.getElementById('opencodeRecoveredDraft');
    if(!box||box.dataset.sessionId!==sid||!start?.stream_id)return;
    const storageKey='opencode-recovered-draft:'+String(profile||'default')+':'+sid;const id=localStorage.getItem(storageKey);
    if(!id||box.dataset.restoredDraftId!==id||box.querySelector('.recoveredDraftText').textContent!==text)return;
    const expected=box._recoveredFiles||[],actual=Array.isArray(files)?files:[];
    if(expected.length!==actual.length||expected.some((f,i)=>String(f.name||'')!==String(actual[i]?.name||'')||Number(f.size||0)!==Number(actual[i]?.size||0)))return;
    localStorage.removeItem(storageKey);box.remove();
  };
  setInterval(refresh,4000);window.addEventListener('focus',refresh);window.addEventListener('storage',refresh);setTimeout(refresh,0);
})();
