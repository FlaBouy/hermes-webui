// Compact Planner whiteboard listing. Full editing and diagrams live in the whiteboard.
import {openPhoneScreen} from './phone-screen.js?v=phone-dock-20261112';
import {dayKey} from './model.js';
import {LINE_H, layoutFlowchart, pickLatestPlan, wrapTitleLines} from './visual-chart.js?v=whiteboard-20260911';
const el=(tag,text='')=>{const n=document.createElement(tag);n.textContent=text;return n;};
const field=(label,value='',tag='input')=>{const wrap=el('label',label),input=el(tag);input.value=value;wrap.append(input);return {wrap,input};};
async function api(path,body){const r=await fetch('/api/biggy/pa/'+path,body?{method:'POST',headers:{'Content-Type':'application/json','X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},body:JSON.stringify(body)}:{});const d=await r.json();if(!r.ok)throw Error(d.error||'Request failed');return d;}
function button(label,fn,status){const b=el('button',label);b.onclick=async()=>{b.disabled=true;try{await fn();}catch(e){status.textContent=e.message;}finally{b.disabled=false;}};return b;}
const sample=()=>({title:'Project delivery',start:dayKey(new Date()),assumptions:['Example only. Durations use calendar days; review resource availability.'],tasks:[{id:'scope',title:'Confirm scope',days:2,depends:[],source:''},{id:'design',title:'Prepare design',days:3,depends:['scope'],source:''},{id:'review',title:'Review and approve',days:1,depends:['design'],source:''},{id:'delivery',title:'Delivery milestone',days:0,depends:['review'],source:''}]});
function download(value,name,type='application/json'){const u=URL.createObjectURL(new Blob([typeof value==='string'?value:JSON.stringify(value,null,2)],{type}));const a=el('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);}

const ACTIVE_PLAN_KEY='argus.visual-plan.active.v1';

export {layoutFlowchart, pickLatestPlan, wrapTitleLines};

function chart(plan,kind){
 const ns='http://www.w3.org/2000/svg';
 const svg=document.createElementNS(ns,'svg');
 const add=(tag,attrs,text)=>{const n=document.createElementNS(ns,tag);for(const [k,v]of Object.entries(attrs))n.setAttribute(k,v);if(text!=null)n.textContent=text;svg.append(n);return n;};
 svg.setAttribute('role','img');
 svg.setAttribute('aria-label',`${kind} for ${plan.title}`);
 svg.classList.add('visual-plan-chart');

 if(kind==='Gantt'){
  const height=plan.tasks.length*66+45;
  svg.setAttribute('viewBox',`0 0 850 ${height}`);
  svg.style.width='100%';svg.style.minWidth='0';svg.style.height='auto';
  const width=480/Math.max(plan.duration,1);
  const positions=new Map(plan.tasks.map((r,i)=>[r.id,{x:300+r.start_day*width,y:i*66+34}]));
  for(const r of plan.tasks){
   const p=positions.get(r.id);
   add('text',{x:8,y:p.y+4,fill:'#e1f0f3','font-size':13},`${r.id} · ${r.title}`);
   if(r.days===0)add('path',{d:`M ${p.x} ${p.y-7} l 7 7 l -7 7 l -7 -7 Z`,fill:'#efc472'});
   else add('rect',{x:p.x,y:p.y-10,width:Math.max(3,r.days*width),height:20,rx:4,fill:'#55a99d'});
   add('text',{x:300,y:p.y+27,fill:'#a9c2cb','font-size':11},`${r.start_date} → ${r.finish_date} · ${r.days?r.days+' days':'milestone'}`);
  }
  return svg;
 }

 const {positions,width,height}=layoutFlowchart(plan);
 svg.setAttribute('viewBox',`0 0 ${width} ${height}`);
 svg.setAttribute('preserveAspectRatio','xMidYMid meet');
 svg.style.width='100%';svg.style.height='100%';svg.style.minWidth='0';svg.style.display='block';

 for(const r of plan.tasks){
  for(const dep of r.depends){
   const a=positions.get(dep),b=positions.get(r.id);if(!a||!b)continue;
   const x1=a.x+a.w,y1=a.y+a.h/2,x2=b.x,y2=b.y+b.h/2;
   const mid=x1+(x2-x1)/2;
   add('path',{d:`M ${x1} ${y1} C ${mid} ${y1}, ${mid} ${y2}, ${x2} ${y2}`,fill:'none',stroke:'#789aa8','stroke-width':1.8});
   add('polygon',{points:`${x2},${y2} ${x2-8},${y2-5} ${x2-8},${y2+5}`,fill:'#92dfd5'});
  }
 }
 for(const r of plan.tasks){
  const p=positions.get(r.id);if(!p)continue;
  const rounded=kind==='Flowchart'?14:4;
  add('rect',{x:p.x,y:p.y,width:p.w,height:p.h,rx:rounded,fill:'#173c45',stroke:'#8bd6cd','stroke-width':1.5});
  add('text',{x:p.x+10,y:p.y+16,fill:'#8fc6cb','font-size':11,'font-family':'ui-monospace,SFMono-Regular,Menlo,monospace'},r.id);
  p.lines.forEach((line,i)=>add('text',{x:p.x+10,y:p.y+34+i*LINE_H,fill:'#e1f0f3','font-size':13},line));
 }
 return svg;
}

function rememberActive(plan,saved){
 try{
  localStorage.setItem(ACTIVE_PLAN_KEY,JSON.stringify({
   savedAt:Date.now(),
   savedId:saved?.id||plan?.id||null,
   version:saved?.version||plan?.version||null,
   plan,
  }));
 }catch{/* ignore quota / private mode */}
}

function readActive(){
 try{
  const raw=localStorage.getItem(ACTIVE_PLAN_KEY);if(!raw)return null;
  const data=JSON.parse(raw);return data?.plan&&Array.isArray(data.plan.tasks)?data:null;
 }catch{return null;}
}

export function mountVisual({reviewId='',workspace=false}={}){
 const root=document.getElementById('visual-workspace');if(!root)return;
 const status=el('p','Loading saved whiteboards…');status.setAttribute('role','status');
 const label=el('label','Whiteboard'),picker=el('select');picker.setAttribute('aria-label','Choose whiteboard revision');label.append(picker);
 const details=el('p'),controls=el('div');controls.className='visual-menu-controls';
 let choices=new Map(),selected=null,epoch=0;
 const key=p=>`${p.id||'draft'}:${p.version||0}`;
 const select=()=>{selected=choices.get(picker.value)||null;view.disabled=!selected;details.textContent=selected?`${selected.tasks.length} steps · ${selected.version?'Saved revision '+selected.version:'In-progress draft'}${selected.saved_at?' · '+selected.saved_at:''}`:'';};
 const view=button('View',()=>{
  if(!selected)throw Error('Choose a whiteboard first.');
  // Only explicit View selects the full whiteboard. Listing never changes drafts.
  localStorage.setItem(ACTIVE_PLAN_KEY,JSON.stringify({savedAt:Date.now(),savedId:selected.id||null,version:selected.version||null,plan:selected}));
  window.parent.postMessage({type:'argus-open-visual-whiteboard'},location.origin);
  status.textContent='Opening full whiteboard…';
 },status);view.disabled=true;
 async function load(){
  const current=++epoch,previous=picker.value;view.disabled=true;status.textContent='Loading saved whiteboards…';
  try{
   const data=await api('visual-plans');if(current!==epoch||!root.isConnected)return;
   const plans=(data.plans||[]).filter(p=>(!reviewId||p.review_project_id===reviewId)&&Array.isArray(p.tasks));
   const active=readActive();choices=new Map();picker.replaceChildren(new Option('Choose a whiteboard',''));
   // Keep an existing browser draft available without writing it or committing tasks.
   if(active?.plan&&(!reviewId||active.plan.review_project_id===reviewId||!active.plan.review_project_id)){
    const cached={...active.plan,id:active.savedId||active.plan.id,version:active.version||active.plan.version};
    choices.set('in-progress',cached);picker.append(new Option(cached.title+' · in progress','in-progress'));
   }
   for(const p of plans){const value=key(p);choices.set(value,p);picker.append(new Option(`${p.title} · revision ${p.version}`,value));}
   picker.value=choices.has(previous)?previous:choices.has('in-progress')?'in-progress':plans.length?key(plans[0]):'';
   select();status.textContent=plans.length?'Saved whiteboards loaded. View opens the full whiteboard.':'No saved whiteboards. View an existing draft or open the full whiteboard to create one.';
  }catch(e){if(current!==epoch)return;selected=null;view.disabled=true;status.textContent=e.message||'Whiteboard listing unavailable.';}
 }
 picker.onchange=()=>{select();status.textContent=selected?'Selected whiteboard. View opens it at full size.':'Choose a whiteboard.';};
 const refresh=button('Refresh list',load,status);controls.append(refresh,view);
 root.replaceChildren(label,details,controls,status);load();
}

function phoneNameKey(id){
 const wireless=id.match(/^adb-(.+)-[^.]+\._adb-tls-connect\._tcp$/);
 return 'argus.phone-name.'+(wireless?wireless[1]:id);
}
const SERVER_NAMES={};// Rick 2026-11-21: the server's names (S26 phone, Watch5 Pro) when none is saved here
function phoneName(id){let saved='';try{saved=localStorage.getItem(phoneNameKey(id))||'';}catch{}return saved||SERVER_NAMES[id]||id;}
export function mountPhone({edit}){const root=document.getElementById('phone-device-workspace');if(!root)return;const status=el('p'),devices=el('select'),text=field('Selected phone information','','textarea');text.input.rows=5;const applyDevices=d=>{const list=Array.isArray(d.devices)?d.devices:[];devices.replaceChildren(new Option('Choose phone',''));for(const device of list){if(device.name)SERVER_NAMES[device.id]=device.name;devices.append(new Option(phoneName(device.id)+(device.state==='device'?'':' · '+device.state),device.id));}status.textContent=d.detail||(d.ready?'Choose a device.':'No authorized phone is ready.');};root.append(el('p','Android device controls · wireless debugging on this LAN, or USB. Refresh rediscovers the phone. Current screen capture is manual. Review and select the text you want to turn into a task.'),devices,button('Refresh devices',async()=>{applyDevices(await api('phone-device'));},status));const endpoint=field('Wireless IP:port');endpoint.input.placeholder='192.168.0.189:42827';endpoint.input.maxLength=32;const pairEndpoint=field('Pairing IP:port (first pairing only)');pairEndpoint.input.maxLength=32;const pairCode=field('Pairing code (first pairing only)');pairCode.input.maxLength=6;pairCode.input.inputMode='numeric';root.append(endpoint.wrap,pairEndpoint.wrap,pairCode.wrap,button('Connect wireless',async()=>{const value=endpoint.input.value.trim();const code=pairCode.input.value.trim();if(!value&&!code){applyDevices(await api('phone-device',{action:'reconnect'}));return;}if(!value)throw Error('Enter the connect IP:port from Wireless debugging.');applyDevices(await api('phone-device',{action:code?'pair':'connect',endpoint:value,pair_code:code||undefined,pair_endpoint:pairEndpoint.input.value.trim()||undefined}));},status));root.append(button('Open visual phone',()=>{if(!devices.value)throw Error('Choose a connected phone first.');const selected=devices.selectedOptions[0];const label=selected?selected.textContent:'';const state=label.includes(' · ')?label.split(' · ').pop():'';if(state!=='device')throw Error('Choose an authorized phone (state must be device). Unlock the phone, keep Wireless debugging open, then refresh devices.');return openPhoneScreen(devices.value,phoneName(devices.value));},status));const name=field('Phone name');name.input.maxLength=80;
 devices.onchange=()=>{name.input.value=devices.value?phoneName(devices.value):'';};
 root.append(name.wrap,button('Save phone name',()=>{
  if(!devices.value)throw Error('Choose a connected phone first.');
  const value=name.input.value.trim();if(!value)throw Error('Enter a phone name.');
  localStorage.setItem(phoneNameKey(devices.value),value);
  for(const option of devices.options){if(option.value&&phoneNameKey(option.value)===phoneNameKey(devices.value)){const state=option.textContent.split(' · ').pop();option.textContent=value+' · '+state;}}
  status.textContent='Phone name saved in this browser.';
 },status));for(const action of ['home','back','recents','read'])root.append(button(action==='read'?'Read current screen':action[0].toUpperCase()+action.slice(1),async()=>{const d=await api('phone-device',{action,device:devices.value});status.textContent=(typeof d.warning==='string'&&d.warning)?d.warning:(d.detail||'');if(d.text!==undefined)text.input.value=d.text;},status));const apps=el('select');root.append(button('List phone apps',async()=>{const d=await api('phone-device',{action:'apps',device:devices.value});apps.replaceChildren(new Option('Choose app',''));for(const name of d.apps)apps.append(new Option(name,name));status.textContent=d.detail;},status),apps,button('Open selected app',async()=>{const d=await api('phone-device',{action:'launch',device:devices.value,package:apps.value});status.textContent=d.detail;},status));root.append(status,text.wrap,button('Review as planner task',()=>{const selected=text.input.value.slice(text.input.selectionStart,text.input.selectionEnd)||text.input.value;if(!selected.trim())throw Error('Read or enter the information first');edit({title:selected.split('\n')[0].slice(0,240),notes:selected.slice(0,5000),source:'Phone screen · user-selected text',timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,estimate:30,status:'open',priority:'normal',recurrence:'none'});},status));}

function dictation(input,status){
 const b=el('button','Dictate plan');let recorder=null,stream=null,timer=null,cancelled=false;
 const release=()=>{clearTimeout(timer);stream?.getTracks().forEach(t=>t.stop());stream=null;};
 b.onclick=async()=>{if(recorder?.state==='recording'){recorder.stop();return;}try{
  if(!navigator.mediaDevices?.getUserMedia||!window.MediaRecorder)throw Error('Microphone needs a secure browser connection. You can type the plan.');
  cancelled=false;stream=await navigator.mediaDevices.getUserMedia({audio:true});const chunks=[];recorder=new MediaRecorder(stream);const capture=recorder;
  capture.ondataavailable=e=>{if(e.data.size)chunks.push(e.data);};capture.onstop=async()=>{release();recorder=null;b.textContent='Dictate plan';if(cancelled)return;b.disabled=true;status.textContent='Transcribing locally…';try{const f=new FormData();f.append('file',new Blob(chunks,{type:capture.mimeType}),'plan.'+(capture.mimeType.includes('mp4')?'mp4':'webm'));f.append('local_only','true');const r=await fetch('/api/transcribe',{method:'POST',body:f,headers:{'X-Hermes-CSRF-Token':window.parent.__HERMES_CONFIG__?.csrfToken||''},signal:AbortSignal.timeout(60000)});const d=await r.json();if(!r.ok)throw Error(d.error||'Transcription unavailable');if(cancelled)return;const words=[input.value,d.transcript].filter(Boolean).join(' ');if(words.length>6000)throw Error('Prompt is too long; shorten it first.');input.value=words;status.textContent='Dictation ready. Review the words, then Ask local AI.';}catch(e){status.textContent=e.message;}finally{b.disabled=false;}};
  capture.start();b.textContent='Stop dictation';status.textContent='Listening · up to 60 seconds';timer=setTimeout(()=>{if(capture.state==='recording')capture.stop();},60000);
 }catch(e){release();status.textContent=e.message;}};
 const cancel=()=>{cancelled=true;if(recorder?.state==='recording')recorder.stop();release();};document.addEventListener('visibilitychange',()=>{if(document.hidden)cancel();});window.addEventListener('pagehide',cancel);return b;
}
