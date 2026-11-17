/* The Biggy host owns one Glass view; requests contain a kind, never a URL. */
export const GLASS_DESTINATIONS=Object.freeze({
 'primary-glass':{label:'Primary Glass',url:'https://smedley.tail061f03.ts.net:5280/hal-glass/primary/'},
 'secondary-glass':{label:'Secondary Glass',url:'https://smedley.tail061f03.ts.net:5280/hal-glass/secondary/'},
});
const PAPERCLIP_ID=/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const ISSUE=/^BIGGY-[1-9][0-9]{0,9}$/;
const TEMPORAL_ID=/^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}$/;

export function ownerCardRequest(data) {
 if(!data||typeof data!=='object'||Array.isArray(data)||data.type!=='biggy:open-owner-card'||
    typeof data.taskId!=='string'||!Object.hasOwn(data,'type')||!Object.hasOwn(data,'system')||
    !Object.hasOwn(data,'taskId'))return null;
 if(data.system==='paperclip'&&Object.keys(data).length===4&&Object.hasOwn(data,'identifier')&&
    PAPERCLIP_ID.test(data.taskId)&&typeof data.identifier==='string'&&ISSUE.test(data.identifier)) {
  return {event:'biggy:paperclip-issue-request',taskId:data.taskId,identifier:data.identifier};
 }
 if(data.system==='temporal'&&Object.keys(data).length===3&&TEMPORAL_ID.test(data.taskId))
  return {event:'biggy:temporal-task-request',taskId:data.taskId};
 return null;
}

export function installSentinelGlassViewer(win=window,doc=document){
 let view=null,iframe=null,source=null,sourceOrigin='',kind='',timer=0,returnFocus=null,covered=null,glassLoads=0;
 function networkFrame(){
  const panel=doc.getElementById('argusSentinelPanel');
  const sentinel=panel?.querySelector('iframe');
  try{return {panel,sentinel,network:sentinel?.contentDocument?.querySelector('iframe[data-local-fleet-frame]')};}catch{return {};}
 }
 function reply(target,origin,data){try{target?.postMessage(data,origin);}catch{/* a disposed child needs no fallback */}}
 function close(restore=true){
  if(timer)win.clearTimeout(timer);timer=0;
  const previous=source,origin=sourceOrigin;
  view?.remove();view=null;iframe=null;source=null;sourceOrigin='';kind='';glassLoads=0;
  if(covered){covered.node.inert=covered.inert;if(covered.aria===null)covered.node.removeAttribute('aria-hidden');else covered.node.setAttribute('aria-hidden',covered.aria);covered=null;}
  if(restore){reply(previous,origin,{type:'argus-sentinel:glass-closed'});returnFocus?.focus?.({preventScroll:true});}
  returnFocus=null;
 }
 function receive(event){
  const data=event.data;
  if(data?.type==='biggy:open-owner-card') {
   const primary=GLASS_DESTINATIONS['primary-glass'];
   if(kind!=='primary-glass'||glassLoads!==1||!view?.isConnected||!iframe?.isConnected||
      iframe.getAttribute('src')!==primary.url||event.source!==iframe.contentWindow||
      event.origin!==new URL(primary.url).origin)return;
   const request=ownerCardRequest(data);
   if(!request)return;
   const {event:name,...detail}=request;
   const navigation=new win.CustomEvent(name,{detail:{...detail,returnFocus},cancelable:true});
   if(!doc.dispatchEvent(navigation))close(false);
   return;
  }
  if(data?.type!=='argus-sentinel:open-glass'||typeof data.requestId!=='string'||data.requestId.length>100||!Object.hasOwn(GLASS_DESTINATIONS,data.kind))return;
  const {panel,sentinel,network}=networkFrame();if(!panel||!sentinel||!network||event.source!==network.contentWindow)return;
  let origin;try{origin=new URL(network.getAttribute('src'),win.location.href).origin;}catch{return;}
  if(event.origin!==origin)return;
  // Only the installed proxy or the existing fixed Network origin may request a view.
  if(origin!==win.location.origin&&origin!=='https://smedley.tail061f03.ts.net:5280')return;
  const target=GLASS_DESTINATIONS[data.kind];
  if(view&&kind===data.kind){reply(event.source,event.origin,{type:'argus-sentinel:glass-owned',requestId:data.requestId});view.querySelector('button')?.focus();return;}
  close(false);source=event.source;sourceOrigin=event.origin;kind=data.kind;returnFocus=doc.activeElement;
  view=doc.createElement('section');view.id='argusSentinelGlassView';view.setAttribute('role','dialog');view.setAttribute('aria-modal','true');view.setAttribute('aria-label',target.label);
  Object.assign(view.style,{position:'absolute',inset:'40px 0 0',display:'flex',flexDirection:'column',background:'#040b12',zIndex:'2'});
  const bar=doc.createElement('div');bar.className='sentinel-host-bar';
  const title=doc.createElement('b');title.textContent=target.label;
  const back=doc.createElement('button');back.type='button';back.textContent='Close · Back to Monitor Wall';back.onclick=()=>close();bar.append(title,back);
  const status=doc.createElement('p');status.setAttribute('role','status');status.style.cssText='margin:0;padding:6px 12px;color:#c9e2ec;font:12px system-ui';status.textContent='Opening '+target.label+' inside SENTINEL…';
  const next=doc.createElement('iframe');iframe=next;next.title=target.label;next.referrerPolicy='no-referrer';
  // No popup or top-navigation authority. Existing destination/session auth stays with its origin.
  next.setAttribute('sandbox','allow-scripts allow-same-origin');next.style.cssText='flex:1;min-height:0;width:100%;border:0;background:#08121e';
  const unavailable=()=>{if(iframe===next)status.textContent=target.label+' could not be confirmed. Close this view to return to Monitor Wall.';};
  next.addEventListener('error',unavailable);
  next.addEventListener('load',()=>{if(iframe!==next)return;glassLoads+=1;if(timer)win.clearTimeout(timer);timer=0;status.textContent='View only · Close returns to Monitor Wall.';});
  timer=win.setTimeout(unavailable,15000);next.src=target.url;view.append(bar,status,next);panel.append(view);covered={node:sentinel,inert:sentinel.inert,aria:sentinel.getAttribute('aria-hidden')};sentinel.inert=true;sentinel.setAttribute('aria-hidden','true');back.focus();
  reply(event.source,event.origin,{type:'argus-sentinel:glass-owned',requestId:data.requestId});
 }
 const key=event=>{if(view&&event.key==='Escape'){event.preventDefault();event.stopImmediatePropagation();close();}};
 const observer=new win.MutationObserver(()=>{if(view&&!view.isConnected)close(false);});observer.observe(doc.body,{childList:true,subtree:true});
 win.addEventListener('message',receive);doc.addEventListener('keydown',key,true);
 return {close,dispose(){close(false);observer.disconnect();win.removeEventListener('message',receive);doc.removeEventListener('keydown',key,true);}};
}
if(typeof window!=='undefined'&&!window.__sentinelGlassViewer)window.__sentinelGlassViewer=installSentinelGlassViewer();
