/* Owner-triggered Reolink viewing. No discovery, device polling or embedded credentials. */
export const CAMERA_TARGETS=Object.freeze({
 'camera-driveway':{label:'Driveway',model:'Argus 4 Pro'},
 'camera-back-yard':{label:'Back Yard',model:'Argus 4 Pro'},
 'net-reolink-hub':{label:'Reolink Home Hub',model:'Home Hub Pro'},
});
/** Owner-verified 2026-11-23: hub 192.168.0.70 (HTTPS on), channel 1 Driveway, channel 2 Backyard, via the Smedley relay. */
const BUILTIN_ROUTES=Object.freeze({
 'camera-driveway':'/api/reolink/driveway.mp4',
 'camera-back-yard':'/api/reolink/backyard.mp4',
 'net-reolink-hub':'https://192.168.0.70/',
});
function builtinRoute(win,id){
 // Hub sign-in goes through the Network pane's device admin pass-through (port 5282), which allows framing.
 if(id==='net-reolink-hub')return `${win.location.protocol}//${win.location.hostname}:5282/__gear/open?id=net-reolink-hub`;
 const r=BUILTIN_ROUTES[id];if(!r)return null;
 try{return validateCameraRoute(new URL(r,win.location.origin).href,id==='net-reolink-hub');}catch{return null;}
}
const PREF_KEY='sentinel:reolink-routes:v1';

/** Only ordinary, nonsecret operator-entered routes belong in browser preferences. */
export function validateCameraRoute(value,hub=false){
 if(typeof value!=='string'||value.length>500)return null;
 try{
  const u=new URL(value.trim());
  if(!['http:','https:'].includes(u.protocol)||u.username||u.password||u.search||u.hash)return null;
  // Signed/opaque session routes are deliberately unsupported. Use a private relay with a stable route.
  const segments=u.pathname.split('/').filter(Boolean);
  if(segments.some(s=>s.length>48||!/^[-a-zA-Z0-9_.]+$/.test(s)||/(?:token|secret|password|signature|session|apikey|authorization)/i.test(s)||/[a-f0-9]{16,}/i.test(s)||/[a-z0-9_-]{28,}/i.test(s)))return null;
  if(hub&&u.pathname!=='/')return null;
  if(!hub&&!/\.(mp4|webm|m3u8)$/i.test(u.pathname))return null;
  return u.href;
 }catch{return null;}
}

/** Called only after the operator opens a view; nothing reads preferences on page load. */
function savedRoute(win,id){
 try{
  const saved=JSON.parse(win.localStorage.getItem(PREF_KEY)||'{}');
  return validateCameraRoute(saved[id],id==='net-reolink-hub');
 }catch{return null;}
}

export function createCameraPane(win,doc,id,onClosed=()=>{},options={}){
 const target=CAMERA_TARGETS[id];if(!target)return null;
 const paneOwner=Symbol.for('biggy.sentinel.camera-pane');win[paneOwner]?.close();
 const hub=id==='net-reolink-hub',prior=doc.activeElement;
 let route=options.fixed&&id!=='net-reolink-hub'?new URL('/api/reolink/'+(id==='camera-driveway'?'driveway':'backyard')+(options.mode==='still'?'.jpg':'.mp4'),win.location.origin).href:savedRoute(win,id)||builtinRoute(win,id),media=null,frame=null,stillImage=null,timeout=0,closed=false;
 const view=doc.createElement('section');view.id='argusSentinelCameraView';
 view.setAttribute('role','dialog');view.setAttribute('aria-modal','true');view.setAttribute('aria-label',`${target.label} · ${hub?'Sign in':'Camera'}`);
 view.style.cssText='position:fixed;inset:0;z-index:2147483000;display:flex;flex-direction:column;background:#06121d;color:#d8e9f2;font:14px system-ui;box-sizing:border-box;padding:20px;gap:12px';
 const style=doc.createElement('style');style.textContent='#argusSentinelCameraView button,#argusSentinelCameraView input{font:inherit;color:inherit;background:#173245;border:1px solid #547083;border-radius:6px;padding:10px}#argusSentinelCameraView button{cursor:pointer}#argusSentinelCameraView :focus-visible{outline:3px solid #83e6cf;outline-offset:3px}#argusSentinelCameraView p{margin:0;line-height:1.5}#argusSentinelCameraView form{max-width:780px;display:grid;gap:12px;margin:auto;width:100%}';
 const header=doc.createElement('header');header.style.cssText='display:flex;align-items:center;gap:14px;flex-wrap:wrap';
 const title=doc.createElement('h2');title.style.cssText='margin:0;flex:1';title.textContent=`${target.label} · ${target.model}`;
 const back=doc.createElement('button');back.type='button';back.textContent='Close · Back to Monitor Wall';
 const configure=doc.createElement('button');configure.type='button';configure.textContent=hub?'Configure hub login':'Configure camera';
 const state=doc.createElement('p');state.setAttribute('role','status');state.setAttribute('aria-live','polite');
 const body=doc.createElement('div');body.style.cssText='flex:1;min-height:0;display:flex;flex-direction:column;justify-content:center;gap:12px';
 function stop(){
  if(stillImage){stillImage.onload=null;stillImage.onerror=null;stillImage.removeAttribute('src');stillImage.remove();stillImage=null;}
  if(timeout)win.clearTimeout(timeout);timeout=0;
  if(media){media.pause();media.removeAttribute('src');media.load();media.remove();media=null;}
  if(frame){frame.src='about:blank';frame.remove();frame=null;}
 }
 function close(){
  if(closed)return;closed=true;stop();observer.disconnect();
  doc.removeEventListener('keydown',key,true);win.removeEventListener('popstate',close);win.removeEventListener('pagehide',close);
  if(win[paneOwner]?.view===view)delete win[paneOwner];
  view.remove();prior?.focus?.({preventScroll:true});onClosed();
 }
 function setup(){
  stop();body.replaceChildren();state.textContent=route?'Configuration · playback is stopped.':'Unconfigured · no camera or hub has been contacted.';
  const form=doc.createElement('form');
  const intro=doc.createElement('p');intro.textContent=hub?'Enter the exact Home Hub sign-in origin you have verified.':'Enter the exact browser-ready relay URL for '+target.label+'. Confirm this route belongs to this camera; channel order is never assumed.';
  const label=doc.createElement('label');label.textContent=hub?'Home Hub login origin':'Camera relay URL';
  const input=doc.createElement('input');input.type='url';input.autocomplete='off';input.spellcheck=false;input.required=true;input.value=route||'';input.placeholder=hub?'https://verified-hub-host/':'https://your-private-relay/cameras/'+(id==='camera-driveway'?'driveway':'back-yard')+'.mp4';input.style.cssText='width:100%;box-sizing:border-box;margin-top:8px';label.append(input);
  const help=doc.createElement('p');help.textContent=hub?'Use an origin only. Sign in on the Hub’s own page after opening it.':'Supported: browser-decodable MP4, WebM, or native HLS (.m3u8). RTSP/ONVIF requires a separately configured private relay. Native HLS depends on this browser.';
  const privacy=doc.createElement('p');privacy.textContent='Save only an ordinary nonsecret route. No passwords, tokens, signed URLs, query strings or session paths. The route stays in this browser’s local preferences and survives reload. No camera credentials are stored here.';
  const confirmLabel=doc.createElement('label'),confirm=doc.createElement('input');confirm.type='checkbox';confirm.required=true;confirmLabel.append(confirm,doc.createTextNode(' I verified this exact '+(hub?'Hub origin':'camera binding')+' and it contains no secret.'));
  const save=doc.createElement('button');save.type='submit';save.textContent='Save configuration';
  const forget=doc.createElement('button');forget.type='button';forget.textContent='Clear saved configuration';
  forget.onclick=()=>{try{const all=JSON.parse(win.localStorage.getItem(PREF_KEY)||'{}');delete all[id];win.localStorage.setItem(PREF_KEY,JSON.stringify(all));route=null;input.value='';state.textContent='Unconfigured · saved route cleared.';}catch{state.textContent='Browser preferences could not be updated.';}};
  form.onsubmit=event=>{
   event.preventDefault();const checked=validateCameraRoute(input.value,hub);
   if(!checked){state.textContent='Use a nonsecret HTTP(S) '+(hub?'origin only.':'MP4, WebM or native HLS route without credentials, query strings, fragments or opaque session paths.');return;}
   if(win.location.protocol==='https:'&&checked.startsWith('http:')){state.textContent='This secure GUI requires an HTTPS relay or Hub origin. Configure HTTPS before saving.';return;}
   try{const all=JSON.parse(win.localStorage.getItem(PREF_KEY)||'{}');all[id]=checked;win.localStorage.setItem(PREF_KEY,JSON.stringify(all));route=checked;idle();}catch{state.textContent='Configuration could not be saved in this browser.';}
  };
  form.append(intro,label,help,privacy,confirmLabel,save,forget);body.append(form);input.focus();
 }
 function idle(){
  stop();body.replaceChildren();state.textContent=hub?'Configured · sign-in page is closed.':'Configured · camera is stopped.';
  const start=doc.createElement('button');start.type='button';start.textContent=hub?'Open Home Hub sign-in':`Play ${target.label} camera`;start.onclick=startView;body.append(start);start.focus();
 }
 function startView(){
  if(!route){setup();return;}
  stop();body.replaceChildren();
  if(win.location.protocol==='https:'&&route.startsWith('http:')){state.textContent='HTTPS is required inside this secure GUI. Configure an HTTPS route.';return;}
  if(hub){
   state.textContent='Opening Home Hub sign-in. If the Hub refuses embedding, use its verified origin in your browser.';
   const external=doc.createElement('a');external.href=route;external.target='_blank';external.rel='noopener noreferrer';external.textContent='Open verified Home Hub sign-in in browser';external.style.color='#83e6cf';
   frame=doc.createElement('iframe');frame.title='Reolink Home Hub sign-in';frame.referrerPolicy='no-referrer';frame.setAttribute('sandbox','allow-scripts allow-forms allow-same-origin');frame.style.cssText='flex:1;width:100%;border:0;background:white';frame.src=route;body.append(external,frame);return;
  }
  if(options.mode==='still'&&options.fixed){
   state.textContent='Loading one '+target.label+' still · no scene description.';
   const image=doc.createElement('img');stillImage=image;image.alt=target.label+' camera still';image.style.cssText='width:100%;height:100%;min-height:0;object-fit:contain;background:black';
   image.onload=()=>{if(!closed)state.textContent=target.label+' still received · no scene description.';};image.onerror=()=>{if(!closed)state.textContent='Still unavailable · no scene verified.';};
   image.src=route;body.append(image);return;
  }
  const video=doc.createElement('video');media=video;video.controls=true;video.autoplay=true;video.playsInline=true;video.preload='none';video.style.cssText='width:100%;height:100%;min-height:0;object-fit:contain;background:black';video.setAttribute('aria-label',`${target.label} camera video`);
  if(/\.m3u8$/i.test(new URL(route).pathname)&&!video.canPlayType('application/vnd.apple.mpegurl')){state.textContent='This browser cannot play native HLS. Configure a browser-decodable MP4/WebM relay.';media=null;return;}
  state.textContent='Connecting to '+target.label+' · waiting for video frames…';
  const fail=()=>{if(media!==video)return;stop();state.textContent='No playable video received. Check this camera’s exact binding and relay, then retry manually.';const retry=doc.createElement('button');retry.textContent='Retry '+target.label;retry.onclick=startView;body.replaceChildren(retry);};
  video.addEventListener('error',fail);
  let confirmed=false;
  const decoded=()=>{if(media!==video||confirmed)return;if(video.videoWidth>0&&video.videoHeight>0&&video.readyState>=2){confirmed=true;if(timeout)win.clearTimeout(timeout);timeout=0;state.textContent='Playing '+target.label+' · video frames received.';}else if(video.requestVideoFrameCallback)video.requestVideoFrameCallback(decoded);};
  if(video.requestVideoFrameCallback)video.requestVideoFrameCallback(decoded);
  for(const ev of ['playing','loadeddata','timeupdate'])video.addEventListener(ev,decoded);
  timeout=win.setTimeout(fail,30000);body.append(video);video.src=route;video.load();const playing=video.play();if(playing&&playing.catch)playing.catch(()=>{if(media===video)state.textContent='Press Play to start '+target.label+' · no frames confirmed yet.';});
 }
 const key=event=>{
  if(event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();}
  if(event.key==='Tab'){
   const nodes=[...view.querySelectorAll('button,input,video,iframe')].filter(n=>!n.disabled);
   if(event.shiftKey&&doc.activeElement===nodes[0]){event.preventDefault();nodes.at(-1)?.focus();}
   else if(!event.shiftKey&&doc.activeElement===nodes.at(-1)){event.preventDefault();nodes[0]?.focus();}
  }
 };
 const observer=new win.MutationObserver(()=>{if(!view.isConnected)close();});
 back.onclick=close;configure.onclick=setup;header.append(title,configure,back);view.append(style,header,state,body);doc.body.append(view);
 observer.observe(doc.body,{childList:true,subtree:true});doc.addEventListener('keydown',key,true);win.addEventListener('popstate',close);win.addEventListener('pagehide',close);
 if(route)startView();else setup();back.focus();
 const handle={close,view,cameraId:id};win[paneOwner]=handle;return handle;
}

/** Biggy owns the fullscreen pane; a child supplies only the fixed camera identity. */
export function installSentinelCameraViewer(win=window,doc=document){
 let current=null,covered=null;
 const receive=event=>{
  const d=event.data;if(d?.type!=='argus-sentinel:open-camera'||!Object.hasOwn(CAMERA_TARGETS,d.id)||typeof d.requestId!=='string'||d.requestId.length>100)return;
  const panel=doc.getElementById('argusSentinelPanel'),sentinel=panel?.querySelector('iframe');let network;
  try{network=sentinel?.contentDocument?.querySelector('iframe[data-local-fleet-frame]');}catch{return;}
  if(!network||event.source!==network.contentWindow)return;
  let origin;try{origin=new URL(network.getAttribute('src'),win.location.href).origin;}catch{return;}
  if(event.origin!==origin||(origin!==win.location.origin&&origin!=='https://smedley.tail061f03.ts.net:5280'))return;
  current?.close();covered={node:sentinel,inert:sentinel.inert,aria:sentinel.getAttribute('aria-hidden')};sentinel.inert=true;sentinel.setAttribute('aria-hidden','true');
  current=createCameraPane(win,doc,d.id,()=>{
   if(covered){covered.node.inert=covered.inert;if(covered.aria===null)covered.node.removeAttribute('aria-hidden');else covered.node.setAttribute('aria-hidden',covered.aria);covered=null;}
   current=null;try{event.source.postMessage({type:'argus-sentinel:camera-closed'},event.origin);}catch{}
  });
  try{event.source.postMessage({type:'argus-sentinel:camera-owned',requestId:d.requestId},event.origin);}catch{}
 };
 const observer=new win.MutationObserver(()=>{if(current&&!doc.getElementById('argusSentinelPanel'))current.close();});observer.observe(doc.body,{childList:true,subtree:true});
 win.addEventListener('message',receive);return {dispose(){current?.close();observer.disconnect();win.removeEventListener('message',receive);}};
}
if(typeof window!=='undefined'&&!window.__sentinelCameraViewer)window.__sentinelCameraViewer=installSentinelCameraViewer();
