// Same-origin installed app, retained inside Biggy's existing central-surface pattern.
// No dispatcher, credentials, frame-policy relaxation, or owner-window navigation.
export function paperclipPath(value, origin) {
  if (typeof value !== 'string' || !value.startsWith('/paperclip/') || /[\\\u0000-\u0020]/.test(value) || /%2f|%5c|%2e/i.test(value)) return null;
  const url = new URL(value, origin);
  return url.origin === origin && url.pathname.startsWith('/paperclip/') ? url.pathname + url.search + url.hash : null;
}
export function installFrameBridge(frame, host) {
  const view = frame.contentWindow;
  if (!view || view.location.origin !== host.location.origin || !view.location.pathname.startsWith('/paperclip/')) return false;
  const root = view.document.documentElement;
  const source = host.getComputedStyle(host.document.documentElement);
  const tokens = {background:'bg',foreground:'text',card:'surface','card-foreground':'text',popover:'surface','popover-foreground':'text',primary:'accent','primary-foreground':'bg',secondary:'surface','secondary-foreground':'text',muted:'surface-subtle','muted-foreground':'muted',accent:'hover-bg','accent-foreground':'text',border:'border',input:'border2',ring:'focus-ring',sidebar:'sidebar','sidebar-foreground':'text','sidebar-border':'border','font-sans':'font-ui',radius:'radius-md'};
  for (const [target, name] of Object.entries(tokens)) {
    const value = source.getPropertyValue('--'+name).trim();
    if (value && root.style.getPropertyValue('--'+target) !== value) root.style.setProperty('--'+target, value);
  }
  root.classList.toggle('dark', host.document.documentElement.classList.contains('dark'));
  if (view.__biggyPaperclipFetchBridge) return true;
  const original = view.fetch.bind(view);
  view.fetch = (input, options = {}) => {
    const url = new URL(typeof input === 'string' || input instanceof view.URL ? String(input) : input.url, view.location.href);
    if (url.origin !== host.location.origin || !(/^\/api\//.test(url.pathname) || /^\/paperclip\/api\//.test(url.pathname))) return original(input, options);
    const scoped = url.pathname.startsWith('/api/') ? new URL('/paperclip'+url.pathname+url.search, url.origin) : url;
    const headers = new view.Headers(input instanceof view.Request ? input.headers : undefined);
    new view.Headers(options.headers).forEach((value, key) => headers.set(key, value));
    const method = (options.method || (input instanceof view.Request ? input.method : 'GET')).toUpperCase();
    // Existing Biggy iframe convention; same owner/same origin only, never stored or exported.
    const csrf = host.__HERMES_CONFIG__?.csrfToken;
    if (!['GET','HEAD','OPTIONS'].includes(method) && csrf && !headers.has('X-Hermes-CSRF-Token')) headers.set('X-Hermes-CSRF-Token', csrf);
    const request = input instanceof view.Request ? new view.Request(scoped.href, input) : scoped.href;
    return original(request, {...options, headers, credentials:'same-origin'});
  };
  view.__biggyPaperclipFetchBridge = true;
  return true;
}
export const PAPERCLIP_ISSUE_REQUEST = 'biggy:paperclip-issue-request';
export const PAPERCLIP_DECISION_SETTLED = 'biggy:paperclip-decision-settled';
const EXACT_ISSUE = /^BIGGY-[1-9][0-9]{0,9}$/;
const TASK_ID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

export function createPaperclipWorkspace({document, window:win=document.defaultView}) {
  let panel=null, frame=null, close=null, trigger=null, pending=null, selection=null, message=null, go=null, open=false;
  const retained=new Map(); let columnState=null;
  const el=(tag,text)=>{const node=document.createElement(tag);if(text)node.textContent=text;return node;};
  function restore() {
    for(const [node,state]of retained) if(node.isConnected){node.inert=state.inert;if(state.aria===null)node.removeAttribute('aria-hidden');else node.setAttribute('aria-hidden',state.aria);}
    retained.clear();
    if(columnState){const {node,inert,aria}=columnState;node.classList.remove('biggy-paperclip-monitor-covered');node.inert=inert;if(aria===null)node.removeAttribute('aria-hidden');else node.setAttribute('aria-hidden',aria);columnState=null;}
  }
  function position() {
    if(!open)return;
    const rail=document.querySelector('.biggy-top-rail-group')||document.getElementById('biggyTopRailGroup');
    const composer=document.querySelector('#mainChat .composer-wrap')||document.getElementById('composerBox');
    const top=Math.max(76,Math.round((rail?.getBoundingClientRect().bottom||64)+8));
    const bottom=Math.max(16,Math.round(win.innerHeight-(composer?.getBoundingClientRect().top||win.innerHeight-24)+8));
    const column=document.getElementById('biggyMonitorColumn'),rect=column?.getBoundingClientRect();
    const canDock=column&&!column.hidden&&rect?.width>0&&win.innerWidth-rect.width-46>=640;
    panel.style.top=`${Math.min(top,Math.max(8,win.innerHeight-180))}px`;panel.style.bottom=`${Math.min(bottom,Math.max(16,win.innerHeight-200))}px`;panel.style.left='14px';panel.style.right=canDock?`${win.innerWidth-rect.left+8}px`:'14px';
    if(column&&!canDock&&!columnState){columnState={node:column,inert:column.inert,aria:column.getAttribute('aria-hidden')};column.inert=true;column.setAttribute('aria-hidden','true');column.classList.add('biggy-paperclip-monitor-covered');}
    if(canDock&&columnState){const state=columnState;state.node.classList.remove('biggy-paperclip-monitor-covered');state.node.inert=state.inert;if(state.aria===null)state.node.removeAttribute('aria-hidden');else state.node.setAttribute('aria-hidden',state.aria);columnState=null;}
  }
  function hide({focus=true}={}) {
    if(!panel)return;open=false;panel.hidden=true;panel.inert=true;document.body.classList.remove('biggy-paperclip-active');restore();
    if(focus&&trigger?.isConnected)trigger.focus({preventScroll:true});
  }
  function create(path) {
    panel=el('section');panel.id='biggyPaperclipWorkspace';panel.className='biggy-planner-workspace';panel.setAttribute('role','region');panel.setAttribute('aria-label','Paperclip workspace');
    const bar=el('div');bar.className='biggy-planner-workspace-bar';bar.append(el('b','PAPERCLIP'));
    close=el('button','Back to Biggy');close.type='button';close.className='biggy-planner-close-workspace';close.addEventListener('click',()=>hide());bar.append(close);
    selection=el('div');selection.className='paperclip-workspace-selection';selection.hidden=true;
    message=el('span','Paperclip is already open. Your current view has been kept.');go=el('button','Open selected project');go.type='button';go.className='biggy-settings-session-control';go.addEventListener('click',()=>{if(pending){frame.src=pending;pending=null;selection.hidden=true;}});selection.append(message,go);
    frame=el('iframe');frame.title='Paperclip projects and issues';frame.referrerPolicy='same-origin';frame.setAttribute('sandbox','allow-scripts allow-same-origin allow-forms');frame.addEventListener('load',()=>{
      try{
        if(!installFrameBridge(frame,win))throw Error('unverified_frame');
        const view=frame.contentWindow;
        if(view.location.pathname==='/paperclip/biggy-coordination'){
          view.document.addEventListener('keydown',event=>{
            if(open&&event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();hide();}
          });
          view.document.addEventListener(PAPERCLIP_DECISION_SETTLED,()=>{
            if(open)document.dispatchEvent(new win.Event(PAPERCLIP_DECISION_SETTLED));
          });
        }
      }catch{selection.hidden=false;message.textContent='Paperclip could not be verified inside this GUI. Your other work is preserved.';go.hidden=true;}
    });frame.src=path;
    panel.append(bar,selection,frame);panel.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.defaultPrevented){event.preventDefault();hide();}});document.body.append(panel);
  }
  function show(value, {exactIssue=false, returnFocus=null}={}) {
    const path=paperclipPath(value,win.location.origin);
    if(!path || (!panel && document.getElementById('biggyPaperclipWorkspace')))return false;
    trigger=returnFocus?.isConnected ? returnFocus : document.activeElement;
    if(!panel)create(path);
    else {
      let current;
      try{current=frame.contentWindow.location.pathname+frame.contentWindow.location.search+frame.contentWindow.location.hash;}
      catch{current=frame.getAttribute('src');}
      if(exactIssue){
        pending=null;selection.hidden=true;go.hidden=false;
        message.textContent='Paperclip is already open. Your current view has been kept.';
        if(current!==path)frame.src=path;
      }else if(current!==path){pending=path;selection.hidden=false;}
    }
    for(const node of document.querySelectorAll('#biggyPlannerWorkspace,#biggyPlannerDockedWhiteboard'))if(!retained.has(node)){retained.set(node,{inert:node.inert,aria:node.getAttribute('aria-hidden')});node.inert=true;node.setAttribute('aria-hidden','true');}
    open=true;panel.hidden=false;panel.inert=false;document.body.classList.add('biggy-paperclip-active');position();close.focus({preventScroll:true});return true;
  }
  function openIssue(taskId, identifier, returnFocus) {
    if(typeof taskId!=='string'||!TASK_ID.test(taskId)||typeof identifier!=='string'||!EXACT_ISSUE.test(identifier))return false;
    return show('/paperclip/biggy-coordination?task='+taskId+'&issue='+identifier,{exactIssue:true,returnFocus});
  }
  const theme=new win.MutationObserver(()=>{if(open&&frame)try{installFrameBridge(frame,win);}catch{}});theme.observe(document.documentElement,{attributes:true,attributeFilter:['class','data-skin','data-theme']});win.addEventListener('resize',position);
  return {open:show,openIssue,openHistory:returnFocus=>show('/paperclip/biggy-coordination',{exactIssue:true,returnFocus}),hide,suspend:()=>hide({focus:false}),dispose(){hide({focus:false});theme.disconnect();win.removeEventListener('resize',position);panel?.remove();panel=frame=null;},get panel(){return panel;},get frame(){return frame;}};
}
