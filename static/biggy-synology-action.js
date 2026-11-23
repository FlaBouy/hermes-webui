/* Fixed owner-directed Synology view action. No caller URL, selectors, credentials or general browser operation. */
(()=>{'use strict';
 const TARGET='net-ds1618',URL='https://192-168-0-17.lastimagesnas.direct.quickconnect.to:6033/#/signin',seen=new Set();
 const domain=text=>/\b(?:synology|ds1618\+?|lastimages[_ -]?nas|truenas|nas)\b/i.test(String(text||''));
 const reservations=new Map();
 const clearLogin=text=>/^\s*(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:open|launch|show|bring up|pull up)\b/i.test(text)&&/\b(?:synology|ds1618\+?|lastimages[_ -]?nas)\b/i.test(text)&&/\b(?:login|log[ -]in|sign[ -]in|dsm)\b/i.test(text)&&!/["“”`']|\b(?:and|then|also|not|never|without|don't|truenas|password|credentials|reboot|restart|delete|configure|phone|watch|s26)\b/i.test(text);
 const blankOwned=r=>{try{return !r.tab.closed&&r.tab.location.href==='about:blank'&&r.tab.document.title===r.token&&r.tab.document.body.innerHTML===r.body;}catch(_){return false;}};
 function release(request_id){const r=reservations.get(request_id);if(!r)return;reservations.delete(request_id);clearTimeout(r.timer);if(blankOwned(r))try{r.tab.close();}catch(_){};}
 function reserveTyped({text,request_id,client_id,session_id}){
  if(!clearLogin(String(text||''))||!navigator.userActivation?.isActive||document.hidden||!request_id||!client_id||!session_id||reservations.has(request_id))return false;
  let tab;try{tab=window.open('about:blank','_blank');if(!tab)return false;tab.opener=null;const token='Synology sign-in pending '+crypto.randomUUID();tab.document.title=token;tab.document.body.textContent='Waiting for this Biggy request to be verified. No NAS sign-in has been opened.';const r={tab,token,body:tab.document.body.innerHTML,client_id,session_id,timer:null};reservations.set(request_id,r);r.timer=setTimeout(()=>release(request_id),30000);return true;}catch(_){try{tab?.close();}catch(_){}return false;}
 }
 const visible=n=>!!n&&!!(n.offsetWidth||n.offsetHeight||n.getClientRects().length);
 const delay=ms=>new Promise(r=>setTimeout(r,ms));
 async function run({mode,command_id,expires_at,request_id='',client_id='',session_id='',reservation_required=false,admitted,onTabCreated=()=>{}}){
  if(!['find','login'].includes(mode)||!/^[a-f0-9]{32}$/.test(command_id||'')||typeof admitted!=='function'||!Number.isFinite(expires_at)||Date.now()>=expires_at)throw Error('synology_invalid_command');
  if(seen.has(command_id))throw Error('synology_duplicate_command');seen.add(command_id);if(seen.size>128)seen.delete(seen.values().next().value);
  const current=()=>Date.now()<expires_at&&admitted()===true;
  const check=()=>{if(!current())throw Error('synology_stale_scope');};check();
  if(document.body.classList.contains('argus-property-editing'))throw Error('synology_existing_editor_preserved');
  let panel=document.getElementById('argusSentinelPanel');
  if(!panel){const b=document.getElementById('biggyCockpitSentinel');if(!visible(b)||b.disabled)throw Error('synology_sentinel_unavailable');b.click();}
  let sentinel;
  while(current()){
   panel=document.getElementById('argusSentinelPanel');const f=panel?.querySelector('iframe');
   try{if(f?.contentWindow?.BiggySynologyBridge?.protocol===1){sentinel=f;break;}}catch(_){}
   await delay(40);
  }
  check();if(!sentinel)throw Error('synology_sentinel_bridge_unavailable');
  const selected=await new Promise((resolve,reject)=>{
   let timer;const end=(fn,x)=>{clearInterval(timer);window.removeEventListener('message',message);fn(x);};
   const message=e=>{const d=e.data;if(e.source!==sentinel.contentWindow||e.origin!==location.origin||d?.type!=='biggy.synology.selected.v1'||d.command_id!==command_id)return;
    if(!current())return end(reject,Error('synology_stale_scope'));
    if(d.target!==TARGET||d.scope!=='photo-rack'||d.selected!==true||d.state!=='selected')return end(reject,Error(d.reason||'synology_card_unconfirmed'));end(resolve,d);};
   window.addEventListener('message',message);
   timer=setInterval(()=>{if(!current())end(reject,Error('synology_stale_scope'));},40);
   sentinel.contentWindow.postMessage({type:'biggy.synology.select.v1',command_id,expires_at},location.origin);
  });
  check();const out={schema:'biggy.synology.view.v1',command_id,mode,target:TARGET,state:'card_selected',card_selected:true,login_tab_created:false,sign_in_observed:false,reason:''};
  if(mode==='find')return out;
  if(selected.manual_login_available!==true||selected.target_version!=='synology-dsm-6033-v1')return {...out,state:'unavailable',reason:'synology_manual_link_unavailable'};
  // Native popup policy remains authoritative. The blank page contains no remote code before opener isolation.
  let tab;const reserved=reservations.get(request_id);if(reserved){if(reserved.client_id!==client_id||reserved.session_id!==session_id)return {...out,state:'click_required',reason:'reserved_tab_binding_mismatch'};reservations.delete(request_id);clearTimeout(reserved.timer);if(!blankOwned(reserved))return {...out,state:'click_required',reason:'reserved_tab_changed_use_existing_card_link'};tab=reserved.tab;}else{if(reservation_required||[...reservations.values()].some(r=>r.client_id===client_id&&r.session_id===session_id))return {...out,state:'click_required',reason:'reserved_tab_unavailable_no_reopen'};try{tab=window.open('about:blank','_blank');}catch(_){}}
  if(!tab)return {...out,state:'click_required',reason:'browser_popup_refused_use_existing_card_link'};
  try{tab.opener=null;const a=tab.document.createElement('a');a.href=URL;a.rel='noreferrer';a.referrerPolicy='no-referrer';a.textContent='Open the fixed DSM sign-in';tab.document.body.append(a);onTabCreated(command_id);a.click();return {...out,state:'tab_requested',login_tab_created:true};}
  catch(_){try{tab.close();}catch(_){}return {...out,state:'click_required',reason:'browser_navigation_unconfirmed_use_existing_card_link'};}
 }
 const typedPending=new Map();
 const currentSession=()=>typeof S!=='undefined'?S.session?.session_id||'':'';
 const bareName=text=>/^\s*(?:the\s+)?(?:synology|ds1618\+?|lastimages[_ -]?nas)[.!]?\s*$/i.test(String(text));
 function cardText(text){const original=String(text||'').trim(),candidate=original.replace(/\b(?:(?:do\s+not|don[’']t|never)\s+(?:open|launch)|without\s+(?:opening|launching))\s+(?:(?:a|the|its|any)\s+)?(?:login|sign[ -]in|dsm)(?:\s+(?:tab|page))?[.!]?/gi,' ');return candidate!==original&&/^(?:(?:can|could|would|will) you\s+)?(?:please\s+)?(?:find|locate|select|focus|show|display|bring|pull|take)\b/i.test(candidate)&&/\b(?:synology|ds1618\+?|lastimages[_ -]?nas)\b/i.test(candidate)&&!/\b(?:login|log[ -]in|sign[ -]in|dsm)\b/i.test(candidate)?candidate:original;}
 function isActionRequest(text){
  const q=cardText(text);
  if(bareName(q))return (typedPending.get(currentSession()||'home')||0)>Date.now();
  if(!domain(q)||/^\s*(?:where|how|what|why|explain|tell me about)\b/i.test(q)||/["“”`']|\b(?:not|never|don't|hypothetically|example|quoted|pretend|imagine|password|credentials|reboot|restart|delete|erase|format|configure|install)\b/i.test(q)||/\bdo not\b|\bon (?:my|the) (?:phone|watch|handset|s26)\b/i.test(q)||/\b(?:note|guide|lesson|instructions?|they|he|she)\b.{0,25}\b(?:says?|said|asked|wrote)\b/i.test(q)||/^\s*(?:(?:can|could|would) you\s+)?(?:please\s+)?(?:log|sign)\s+(?:me\s+)?(?:in|into)\b/i.test(q))return false;
  if(/\b(?:status|health|online|offline|capacity|traffic|ip address)\b/i.test(q)&&!/\b(?:login|log in|sign in|dsm|card)\b/i.test(q))return false;
  return /^(?:(?:can|could|would|will) you\s+)?(?:please\s+)?(?:open|launch|find|locate|select|focus|show|display|pull|bring|take)\b/i.test(q);
 }
 function markTypedTurn(text,session_id=currentSession()||'home'){if(!isActionRequest(text))return;if(/\bnas\b/i.test(text)&&!/\b(?:synology|ds1618|lastimages|truenas)\b/i.test(text)){if(typedPending.size>=16)typedPending.delete(typedPending.keys().next().value);typedPending.set(session_id,Date.now()+90000);}}
 window.BiggySynologyAction=Object.freeze({protocol:1,isRequest:domain,isActionRequest,markTypedTurn,reserveTyped,release,clearLogin,run});
})();
