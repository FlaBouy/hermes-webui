/* Cognitive Assurance pane (Settings). Rick 2026-11-20: "teach Biggy to know when he is wrong", watched on the glass.
   Read-only view of Core's /v1/assurance via /api/biggy/core/assurance. Changes nothing. */
(()=>{'use strict';
const config=window.BIGGY_NATIVE_CONFIG;
if(!config||location.origin!==config.hostOrigin)return;
let button=null,panel=null,trigger=null,timer=0,request=null,queued=false,generation=0,status=null,body=null;
const el=(tag,cls,text)=>{const n=document.createElement(tag);if(cls)n.className=cls;if(text!==undefined)n.textContent=text;return n;};
const local=iso=>{if(!iso)return 'never';const d=new Date(iso);return isNaN(d)?String(iso):d.toLocaleString([], {month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});};
const LEVEL={robust:'Robust',reliable:'Reliable',demonstrated:'Demonstrated',attempted:'Attempted',blocked:'Blocked',absent:'Not run'};
function section(title){const s=el('section','as-section');s.append(el('h2',null,title));return s;}
function pause(){clearTimeout(timer);timer=0;generation++;request?.abort();request=null;}
function close({focus=true}={}){pause();panel?.remove();panel=null;document.dispatchEvent(new Event('biggy-monitor-pane-change'));if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});}
function render(r){
 body.replaceChildren();
 const v=el('p','as-verdict',r.headline||'');v.dataset.level=r.verdict||'unknown';body.append(v);
 const s=r.summary||{};
 body.append(el('p','as-muted',(s.proven_on_this_build??'?')+' of '+(s.skills??'?')+' skills proven on the installed build · '+(s.routines_served??'?')+' of '+(s.routines??'?')+' approved routines being served.'));
 const a=section('Needs attention');const al=el('ul','as-alerts');
 for(const x of (r.alerts||[])){const li=el('li','as-'+(x.level||'medium'),x.text);al.append(li);}
 if(!al.children.length)al.append(el('li','as-muted','Nothing. Everything Rick relies on is proven and served on this build.'));
 a.append(al);body.append(a);
 const rt=section('Your routines');const rl=el('ul','as-list');
 for(const x of (r.routines||[])){const li=el('li',x.served?null:'as-high');li.append(el('strong',null,x.task_key+' · '+(x.served?'served':'NOT served')),el('span',null,x.served?(x.intent||''):(x.reason||x.state)));
  if(x.evidence_recorded_at)li.append(el('span',null,'Evidence '+(x.auto_reattached?'re-attached automatically by Core':'recorded by '+(x.evidence_recorded_by||'?'))+' '+local(x.evidence_recorded_at)+'.'));rl.append(li);}
 if(!rl.children.length)rl.append(el('li','as-muted','No owner routines defined.'));
 rt.append(rl);body.append(rt);
 const ls=section('Lessons proposed (awaiting your review)');const ll=el('ul','as-list');
 for(const x of (r.lessons||[])){const li=el('li','as-medium');li.append(el('strong',null,x.skill+' · '+x.variant+' · failed '+x.failures+' of '+x.runs),el('span',null,x.lesson),el('span',null,'Recheck after: '+(x.recheck_after||[]).join(', ')+' · last failed '+local(x.last_failed)));ll.append(li);}
 if(!ll.children.length)ll.append(el('li','as-muted','None. No exercise is still failing because of Biggy’s own behaviour.'));
 ls.append(ll);
 const notes=r.lesson_notes||[];
 if(notes.length){const d=el('details');d.append(el('summary',null,notes.length+' other miss'+(notes.length===1?'':'es')+' that are not lessons'));const nl=el('ul','as-list');for(const n of notes)nl.append(el('li',null,n.exercise_id+' — '+n.cause));d.append(nl);ls.append(d);}
 ls.append(el('p','as-muted','Proposals only. Nothing is taught to Biggy or changed until you decide.'));body.append(ls);
 const at=r.action_tiers||{},ts=section('Action tiers'+(at.ratified_by?' (ratified by '+at.ratified_by+')':' (proposed — awaiting your ratification)'));
 if(at.error){ts.append(el('p','as-high','Could not check: '+at.error));}
 else{
  const c=at.counts||{};ts.append(el('p','as-muted',(c.read_only??0)+' read-only · '+(c.reversible??0)+' reversible · '+(c.high_impact??0)+' high-impact · '+(c.unclassified??0)+' unclassified. '+((at.problems||[]).length?'':'Every rule is met.')));
  const order=['high_impact','reversible','read_only','unclassified'],names={high_impact:'High-impact',reversible:'Reversible',read_only:'Read-only',unclassified:'Unclassified'};
  for(const tier of order){const rows=(at.tools||[]).filter(t=>t.tier===tier);if(!rows.length)continue;
   const d=el('details');d.open=tier==='high_impact'||tier==='unclassified'||rows.some(t=>!t.rule_met);d.append(el('summary',null,names[tier]+' ('+rows.length+')'));
   const ul=el('ul','as-list');for(const t of rows){const li=el('li',t.rule_met?null:'as-high');li.append(el('strong',null,t.tool+' · '+t.path+(t.rule_met?'':' · RULE NOT MET')),el('span',null,t.why+(t.note?' — '+t.note:'')));ul.append(li);}
   d.append(ul);ts.append(d);}
  const sc=at.self_promotion_scan||{};ts.append(el('p',sc.clean?'as-muted':'as-high',(sc.clean?'No self-promotion found: ':'Self-promotion risk: ')+(sc.clean?'the voice code does not reach owner credentials or approval endpoints ('+(sc.scope||'')+').':(sc.findings||[]).join('; '))));
  if(at.rules)ts.append(el('p','as-muted','Rules: read-only — '+at.rules.read_only+' Reversible — '+at.rules.reversible+' High-impact — '+at.rules.high_impact));
 }
 body.append(ts);
 const sk=section('Skills on the installed build');const tbl=el('table','as-skills');
 const hd=el('tr');for(const h of ['Skill','Now','Before','Last verified'])hd.append(el('th',null,h));tbl.append(hd);
 for(const x of (r.skills||[])){const tr=el('tr',x.lost_standing?'as-lost':(x.label!=='proven on this build'?'as-unproven':null));
  tr.append(el('td',null,x.name),el('td',null,LEVEL[x.level]||x.level),el('td',null,LEVEL[x.previous_level]||x.previous_level),el('td',null,local(x.last_verified)));
  tr.title=x.label+' · '+x.passes+' pass, '+x.fails+' fail, '+x.unknown+' unknown';tbl.append(tr);}
 sk.append(tbl,el('p','as-muted','"Before" is the previous build. Amber rows lost standing when the build changed. Hover a row for counts.'));body.append(sk);
 const j=r.judges||{},jg=section('Judges (the graders)');
 const e=j.empty_votes||{};
 jg.append(el('p',j.healthy?null:'as-high',(j.healthy?'Healthy. ':'Not healthy. ')+'Last '+(j.looked_at??'?')+' results: empty votes '+Object.entries(e).map(([m,n])=>m.split('/').pop()+' '+n).join(', ')+'; real disagreements '+(j.real_disagreements??'?')+'.'));
 body.append(jg);
 const b=r.build||{},bd=section('Build');
 bd.append(el('p','as-muted','Installed VoiceModule '+String(b.current_commit||'?').slice(0,8)+', first graded '+local(b.current_first_seen)+'. Previous '+String(b.previous_commit||'?').slice(0,8)+', last graded '+local(b.previous_last_seen)+'. '+(b.counted_outcomes??'?')+' results count now; '+(b.history_outcomes??'?')+' are history.'));
 body.append(bd,el('p','as-muted','Observer only: this pane reads Cognitive Core and changes nothing.'));
}
async function sample(){
 if(!panel||document.hidden||request)return;
 const own=panel,epoch=generation,ctl=new AbortController();request=ctl;const dl=setTimeout(()=>ctl.abort(),6000);
 try{const res=await fetch('/api/biggy/core/assurance',{credentials:'same-origin',cache:'no-store',signal:ctl.signal});
  const r=await res.json();if(panel!==own||epoch!==generation)return;
  if(!res.ok||r.schema!=='biggy.cogcore.assurance.v1'||r.available===false)throw Error(r.error||'unavailable');
  render(r);status.textContent='Live · '+new Date().toLocaleTimeString()+' · updates every 15 s';
 }catch(err){if(panel===own&&epoch===generation)status.textContent='Cognitive Core not answering · retrying ('+(err.message||'error')+')';}
 finally{clearTimeout(dl);if(request===ctl)request=null;if(panel===own&&epoch===generation&&!document.hidden)timer=setTimeout(sample,15000);}
}
function open(){if(panel){panel.querySelector('button').focus();return;}trigger=button;generation++;
 panel=el('section');panel.id='biggyAssurance';panel.setAttribute('role','dialog');panel.setAttribute('aria-modal','false');panel.setAttribute('aria-labelledby','biggyAssuranceTitle');
 const bar=el('div','biggy-planner-workspace-bar');const t=el('b',null,'COGNITIVE ASSURANCE');t.id='biggyAssuranceTitle';
 const back=el('button','biggy-planner-close-workspace','Close · Back to Biggy');back.type='button';back.addEventListener('click',()=>close());bar.append(t,back);
 status=el('p','as-status','Reading Cognitive Core…');status.setAttribute('role','status');body=el('div');
 panel.append(bar,status,body);panel.addEventListener('keydown',e=>{if(e.key==='Escape'){e.preventDefault();e.stopPropagation();close();}});
 document.body.append(panel);document.dispatchEvent(new Event('biggy-monitor-pane-change'));back.focus({preventScroll:true});sample();
}
const style=document.createElement('style');style.textContent=`#biggyAssurance{position:fixed;top:90px;right:22px;width:min(560px,calc(100vw - 28px));max-height:calc(100dvh - 110px);overflow:auto;z-index:200000;background:#04050a;border:1px solid rgba(98,219,255,.34);border-radius:8px;color:#d7e4ec;box-shadow:0 15px 80px rgba(0,0,0,.55);font:12px ui-monospace,SFMono-Regular,Menlo,monospace}
#biggyAssurance .biggy-planner-workspace-bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 12px;border-bottom:1px solid rgba(98,219,255,.28);font-size:11px}
#biggyAssurance button{min-height:36px;background:#09161f;color:#d7e4ec;border:1px solid rgba(98,219,255,.34);border-radius:5px;padding:6px 10px;cursor:pointer;font:11px inherit}
#biggyAssurance button:focus-visible{outline:1px solid rgba(103,232,249,.72);outline-offset:2px}
#biggyAssurance .as-status{margin:8px 16px 0;font-size:10px;color:#6f8a96}
#biggyAssurance .as-verdict{margin:10px 16px 4px;padding:10px 12px;border-radius:6px;font-size:13px;line-height:1.45;border:1px solid rgba(98,219,255,.3)}
#biggyAssurance .as-verdict[data-level="ok"]{border-color:rgba(110,231,183,.55);color:#bdf5dc}
#biggyAssurance .as-verdict[data-level="watch"]{border-color:rgba(228,181,92,.65);color:#f3d9a4}
#biggyAssurance .as-verdict[data-level="attention"]{border-color:rgba(255,107,107,.65);color:#ffb4b4}
#biggyAssurance h2{font-size:12px;letter-spacing:.08em;margin:18px 16px 8px;color:#c3f1ff}
#biggyAssurance .as-section>*:not(h2){margin-left:16px;margin-right:16px}
#biggyAssurance ul{padding-left:18px;margin:4px 0}#biggyAssurance li{padding:4px 0;line-height:1.45}
#biggyAssurance li>strong{display:block;font-weight:normal}#biggyAssurance li>span{display:block;font-size:11px;color:#9db6c2}
#biggyAssurance .as-high{color:#ffb4b4}#biggyAssurance .as-medium{color:#f3d9a4}
#biggyAssurance .as-muted,#biggyAssurance p{color:#8aa3ae;font-size:11px;line-height:1.5;margin:8px 16px}
#biggyAssurance table{border-collapse:collapse;width:calc(100% - 32px);font-size:11px}
#biggyAssurance th{text-align:left;color:#9db6c2;font-weight:normal;border-bottom:1px solid rgba(98,219,255,.2);padding:4px 6px}
#biggyAssurance td{padding:4px 6px;border-bottom:1px solid rgba(98,219,255,.08)}
#biggyAssurance details{margin:6px 16px}#biggyAssurance summary{cursor:pointer;color:#9db6c2;font-size:11px;padding:4px 0}
#biggySettingsAssurance[data-level="watch"]{border-color:rgba(228,181,92,.7)!important;color:#f3d9a4!important}
#biggySettingsAssurance[data-level="attention"]{border-color:rgba(255,107,107,.75)!important;color:#ffb4b4!important}
#biggySettingsAssurance[data-level="ok"]{border-color:rgba(110,231,183,.6)!important}
#biggyAssuranceToast{position:fixed;right:22px;bottom:96px;z-index:200001;width:min(420px,calc(100vw - 28px));background:#140707;border:1px solid rgba(255,107,107,.7);border-radius:8px;padding:10px 12px;color:#ffd6d6;font:12px ui-monospace,SFMono-Regular,Menlo,monospace;box-shadow:0 10px 50px rgba(0,0,0,.6)}
#biggyAssuranceToast b{font-size:11px;letter-spacing:.1em;color:#ffb4b4}#biggyAssuranceToast p{margin:6px 0 8px;line-height:1.45}
#biggyAssuranceToast div{display:flex;gap:8px}#biggyAssuranceToast button{min-height:32px;background:#1f0b0b;color:#ffd6d6;border:1px solid rgba(255,107,107,.5);border-radius:5px;padding:4px 10px;cursor:pointer;font:11px inherit}
#biggyAssurance tr.as-lost td{color:#f3d9a4}#biggyAssurance tr.as-unproven td{color:#ffb4b4}`;document.head.append(style);
// ---- Phase 4 alerts on the glass (Rick 2026-11-20 05:18). The button always shows the state; a new serious problem
// raises a toast once. Kept in the GUI on purpose: alerts must not change Biggy's build (a VoiceModule change
// switches off Rick's approved routines until they are re-proven).
let watchTimer=0,watching=false,lastState=null,toast=null,watchAvailable=null,lastObservedAt=0;
const SEEN='biggyAssuranceSeenAlerts';
function seenGet(){try{return JSON.parse(localStorage.getItem(SEEN)||'{}')||{};}catch{return {};}}
function seenPut(map){try{const keep=Object.entries(map).sort((a,b)=>b[1]-a[1]).slice(0,200);localStorage.setItem(SEEN,JSON.stringify(Object.fromEntries(keep)));}catch{}}
// Rick 2026-11-21: same problem, same toast once. Counts and times in the text change as passes land, so they
// are not part of what makes an alert new.
function alertKey(a){return String(a.text||'').replace(/[0-9]+/g,'#').replace(/\s+/g,' ').trim();}
function paintButton(){
 if(!button||(!lastState&&watchAvailable!==false))return;
 if(watchAvailable===false){
  button.textContent='Assurance · unavailable';button.dataset.level='attention';
  const title='Cognitive Assurance is unavailable. '+(lastObservedAt?'Last successful check '+new Date(lastObservedAt).toLocaleTimeString()+'. Last known: '+(lastState?.headline||'unknown'):'No successful check in this page.');
  button.title=title;button.setAttribute('aria-label',title);return;
 }
 const high=(lastState.alerts||[]).filter(a=>a.level==='high').length,all=(lastState.alerts||[]).length;
 const label='Assurance'+(high?' · '+high+' !':all?' · '+all:'');
 if(button.textContent!==label)button.textContent=label;
 const lvl=lastState.verdict||'';if(button.dataset.level!==lvl)button.dataset.level=lvl;
 const title='Cognitive Assurance: '+(lastState.headline||'')+(all?' '+all+' item'+(all===1?'':'s')+' need a look.':'');
 if(button.title!==title){button.title=title;button.setAttribute('aria-label',title);}
}
function showToast(alert){
 toast?.remove();toast=el('div');toast.id='biggyAssuranceToast';toast.setAttribute('role','alert');
 const t=el('b',null,'COGNITIVE ASSURANCE');const m=el('p',null,alert.text);const actions=el('div');
 const openB=el('button',null,'Open Assurance');openB.type='button';openB.addEventListener('click',()=>{toast?.remove();toast=null;open();});
 const x=el('button',null,'Dismiss');x.type='button';x.addEventListener('click',()=>{toast?.remove();toast=null;});
 actions.append(openB,x);toast.append(t,m,actions);document.body.append(toast);
 setTimeout(()=>{if(toast&&toast.contains(m)){toast.remove();toast=null;}},60000);
}
async function watch(){
 clearTimeout(watchTimer);
 if(!button||button.hidden||document.hidden||watching){watchTimer=setTimeout(watch,60000);return;}
 watching=true;
 try{const ctl=new AbortController(),dl=setTimeout(()=>ctl.abort(),6000);
  const res=await fetch('/api/biggy/core/assurance',{credentials:'same-origin',cache:'no-store',signal:ctl.signal});clearTimeout(dl);
  const r=await res.json();
  if(res.ok&&r.schema==='biggy.cogcore.assurance.v1'&&r.available!==false){
   lastState=r;watchAvailable=true;lastObservedAt=Date.now();paintButton();
   const seen=seenGet(),now=Date.now();let fresh=null;
   for(const a of r.alerts||[]){const k=alertKey(a);if(a.level==='high'&&!seen[k]&&!seen[a.text]&&!fresh)fresh=a;if(a.level==='high')seen[k]=seen[k]||now;}
   seenPut(seen);if(fresh&&!panel)showToast(fresh);
  }else{watchAvailable=false;paintButton();}
 }catch{watchAvailable=false;paintButton();}
 finally{watching=false;watchTimer=setTimeout(watch,60000);}
}
function mount(){const profile=typeof S==='undefined'?'':String(S.activeProfile||S.session?.profile||'');const row=document.querySelector('#biggySettingsSessionControls .biggy-settings-session-control-row');
 if(profile!=='biggy'||!row){if(button&&!button.hidden)button.hidden=true;if(panel)close({focus:false});return;}
 if(!button){button=document.createElement('button');button.type='button';button.id='biggySettingsAssurance';button.className='biggy-settings-session-control';button.textContent='Assurance';button.title='Cognitive Assurance: what Biggy has proven on this build';button.addEventListener('click',open);}
 if(button.hidden)button.hidden=false;if(button.parentElement!==row)row.append(button);
 if(!watchTimer&&!watching)watch();
}
function schedule(){if(queued)return;queued=true;setTimeout(()=>{queued=false;mount();},100);}
const observer=new MutationObserver(schedule);observer.observe(document.documentElement,{childList:true,subtree:true});
document.addEventListener('visibilitychange',()=>{pause();if(panel&&!document.hidden)sample();if(!document.hidden)watch();});
window.addEventListener('pagehide',()=>{observer.disconnect();close({focus:false});});window.addEventListener('pageshow',()=>{observer.observe(document.documentElement,{childList:true,subtree:true});schedule();});mount();
})();
