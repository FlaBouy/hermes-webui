(()=>{'use strict';let view='semantic',data=null,generation=0,controller=null;
const rows=document.getElementById('rows'),status=document.getElementById('status'),filter=document.getElementById('filter');
function node(tag,text,parent){const el=document.createElement(tag);el.textContent=text;parent.appendChild(el);return el;}
function field(parent,label,value){node('dt',label,parent);node('dd',value==null?'UNKNOWN':String(value),parent);}
function render(){rows.replaceChildren();if(!data)return;
 if(view==='working'){const w=data.working||{};node('p',w.result==='OK'?'Source snapshot retrieved. Live Chief acceptance remains unverified.':'Working state unavailable: '+(w.reason||'No qualified source response'),rows);
  if(w.result!=='OK')return;node('p','Freshness '+(w.freshness||'UNKNOWN')+' · complete '+w.complete,rows);
  for(const t of w.snapshot?.tasks||[]){const a=node('article','',rows);node('h2',t.task_id||'Unknown task',a);const dl=node('dl','',a);for(const [label,value] of [['Source',w.snapshot.source],['Revision',t.revision],['State',t.state],['Display',t.display_state],['Native task ID',t.native_task_id],['Job key',t.job_key],['Heartbeat',t.heartbeat_at],['Uncertain IDs',(t.uncertain_request_ids||[]).join(', ')||'No IDs reported']])field(dl,label,value);}return;}
 const term=filter.value.toLowerCase(),list=(data.rows||[]).filter(r=>JSON.stringify(r).toLowerCase().includes(term));
 if(data.reason)node('p',data.reason,rows);
 if(!list.length&&!data.reason)node('p','No matching records in this bounded view. This does not establish an empty task list or complete memory.',rows);
 for(const row of list){const a=node('article','',rows),c=row.citation||{};node('h2',c.source_id||row.source_id||'Source unavailable',a);
  if(row.result!=='OK'){node('p','Unavailable: '+(row.reason||row.result),a);continue;}
  const dl=node('dl','',a);for(const [label,value]of [['Status',c.status],['Authority',c.authority],['Source date',c.source_at],['Observed',c.observed_at],['Storage modified',c.storage_modified_at],['Freshness',c.freshness],['Source',c.uri],['SHA256',c.sha256],['Lines',(c.lines||[]).join('–')+' / '+c.total_lines],['Supersession',(c.superseded_by||[]).join(', ')||'No reviewed link registered']])field(dl,label,value);
  const details=node('details','',a);node('summary','Read source excerpt',details);node('pre',row.excerpt||'',details);
  if(c.lines?.[1]<c.total_lines){const next=node('button','Next 25 lines',a);next.onclick=()=>loadSource(c.source_id,c.lines[1]+1);}
 }}
async function request(query){const current=++generation;controller?.abort();controller=new AbortController();data=null;rows.replaceChildren();status.textContent='Loading current source evidence…';
 try{const r=await fetch('/api/biggy/chief-memory?'+query,{credentials:'same-origin',cache:'no-store',signal:controller.signal});if(!r.ok)throw new Error(r.status===401?'Sign in to Biggy to read memory sources.':r.status===403?'This source is restricted to the Biggy profile.':'Source request failed ('+r.status+').');const value=await r.json();if(current!==generation)return;data=value.source_id||value.citation?{rows:[value],release:'chief-memory-20261025.1',observed_at:value.citation?.observed_at}:value;status.textContent='Observed '+(data.observed_at||'UNKNOWN')+' · '+data.release+' · read only';render();}
 catch(e){if(current===generation&&e.name!=='AbortError')status.textContent=e.message+' No success or empty state was inferred.';}}
function load(){return request(new URLSearchParams({view}).toString());}
function loadSource(source,start){return request(new URLSearchParams({source,start:String(start),end:String(start+24)}).toString());}
document.querySelectorAll('[data-view]').forEach(b=>b.onclick=()=>{view=b.dataset.view;filter.value='';document.querySelectorAll('[data-view]').forEach(x=>x.setAttribute('aria-selected',String(x===b)));load();});filter.oninput=render;document.getElementById('refresh').onclick=load;
window.addEventListener('pagehide',()=>{generation++;controller?.abort();data=null;rows.replaceChildren();});load();})();
