/* Add labels only to original Temporal table cells. Native link targets and data remain intact. */
const namespace = '/temporal/namespaces/temporal-task-controller';
const workflowsPath = namespace + '/workflows';
const workersPath = namespace + '/workers';
const uuid = '[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}';
const workflowLink = new RegExp('^'+workflowsPath+'/(durable-task-[0-9a-f]{64})/'+uuid+'/timeline$');
const workerLink = new RegExp('^'+workersPath+'/'+uuid+'$');
const mark = 'data-biggy-temporal-native-label';
const cache = new Map();
let previousPath = '', pending = false, timer = 0;

function headers(table) {
  return [...table.querySelectorAll('thead th')].map(cell => cell.textContent.trim());
}

function nativeText(anchor) {
  return [...anchor.childNodes].filter(node => node.nodeType===Node.TEXT_NODE).map(node=>node.textContent).join('').trim();
}

function exactPath(anchor, pattern) {
  if(!anchor)return null;
  const url = new URL(anchor.href);
  return url.origin===location.origin && !url.search && !url.hash ? url.pathname.match(pattern) : null;
}

function decorate(anchor, kind, title, subtitle) {
  const existing = anchor.querySelector(':scope > ['+mark+']');
  if(existing?.dataset.labelKey===kind+'|'+title+'|'+subtitle)return;
  existing?.remove();
  const label = document.createElement('span');
  label.setAttribute(mark,kind);
  label.dataset.labelKey=kind+'|'+title+'|'+subtitle;
  Object.assign(label.style,{display:'block',whiteSpace:'normal',maxWidth:'32rem',lineHeight:'1.3',marginBlock:'2px'});
  const text = document.createElement('strong');
  text.textContent=title;
  const detail = document.createElement('small');
  detail.textContent=subtitle;
  detail.style.display='block';
  detail.style.opacity='.85';
  label.append(text,detail);
  anchor.prepend(label);
}

function workflows() {
  const table = document.querySelector('tr[data-testid="workflows-summary-configurable-table-row"]')?.closest('table');
  if(!table)return [];
  const names=headers(table), id=names.indexOf('Workflow ID'), type=names.indexOf('Type');
  if(id<0)return [];
  const output=[];
  for(const row of [...table.querySelectorAll('tbody tr[data-testid="workflows-summary-configurable-table-row"]')].slice(0,1000)) {
    if(type>=0 && row.cells[type]?.textContent.trim()!=='DurableTask')continue;
    const anchor=row.cells[id]?.querySelector('a');
    const matched=exactPath(anchor,workflowLink);
    if(matched&&nativeText(anchor)===matched[1])output.push({id:matched[1],anchor});
  }
  return output;
}

function workers() {
  for(const table of document.querySelectorAll('table')) {
    const names=headers(table);
    const columns=['Instance','Task Queue','Identity','Host Name','Worker SDK'].map(name=>names.indexOf(name));
    if(columns.includes(-1))continue;
    const [instance,queue,identity,host,sdk]=columns;
    for(const row of [...table.querySelectorAll('tbody tr')].slice(0,100)) {
      const anchor=row.cells[instance]?.querySelector('a');
      const hostname=row.cells[host]?.textContent.trim();
      const name=row.cells[identity]?.textContent.trim();
      if(exactPath(anchor,workerLink) && hostname && /^[A-Za-z0-9][A-Za-z0-9.-]{0,79}$/.test(hostname) &&
         /^[1-9][0-9]{0,9}$/.test(name?.split('@')[0]||'') && name?.split('@')[1]===hostname &&
         name.split('@').length===2 && row.cells[queue]?.textContent.trim()==='durable-task-controller' &&
         /\bPython\b/.test(row.cells[sdk]?.textContent||'')) {
        decorate(row.cells[instance],'worker','Temporal task runner · '+hostname,'Current AI task association unavailable');
      }
    }
  }
}

async function fetchLabels(ids) {
  const search=new URLSearchParams(ids.map(id=>['workflow',id]));
  const response=await fetch('/temporal/native-table-labels?'+search,
    {credentials:'same-origin',cache:'no-store',signal:AbortSignal.timeout(5000)});
  if(!response.ok)throw Error('Native labels unavailable');
  const result=await response.json();
  if(result.schema!=='biggy.temporal.native-table-labels.v1'||!result.labels||typeof result.labels!=='object')throw Error('Unrecognized native label source');
  const retry=Date.now()+20000;
  for(const id of ids) {
    const label=Object.hasOwn(result.labels,id)?result.labels[id]:null;
    cache.set(id,{label:label&&typeof label.task_label==='string'&&label.task_label.length<=120 ? label:null,retry});
  }
  while(cache.size>1200)cache.delete(cache.keys().next().value);
}

async function update() {
  const path=location.pathname.replace(/\/$/,'');
  if(path!==previousPath) {
    document.querySelectorAll('['+mark+']').forEach(node=>node.remove());
    previousPath=path;
  }
  if(path===workersPath) {workers();return;}
  if(path!==workflowsPath)return;
  const rows=workflows();
  const missing=new Set();
  for(const row of rows) {
    const known=cache.get(row.id);
    if(known?.label) {
      const {task_label,project_label}=known.label;
      decorate(row.anchor,'workflow',task_label,typeof project_label==='string'&&project_label.length<=120?
        project_label:'Project unavailable');
    } else if(!known||known.retry<=Date.now())missing.add(row.id);
  }
  if(pending||!missing.size)return;
  pending=true;
  const ids=[...missing].slice(0,128);
  try {
    const pages=[];
    for(let i=0;i<ids.length;i+=32)pages.push(fetchLabels(ids.slice(i,i+32)));
    await Promise.all(pages);
    schedule();
  } catch {
    for(const id of ids)if(!cache.has(id))cache.set(id,{label:null,retry:Date.now()+20000});
  } finally {pending=false;}
}

function schedule() {
  if(!timer)timer=setTimeout(()=>{timer=0;void update();},45);
}
if(!window.__biggyTemporalNativeTableLabels) {
  window.__biggyTemporalNativeTableLabels=true;
  const observer=new MutationObserver(schedule);
  const observe=()=>{observer.observe(document.body,{childList:true,subtree:true,characterData:true});schedule();};
  observe();
  window.addEventListener('pageshow',observe);
  window.addEventListener('pagehide',()=>{observer.disconnect();clearTimeout(timer);timer=0;});
}
