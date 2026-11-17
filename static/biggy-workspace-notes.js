// First-party Notes view for Biggy's authenticated Workspace proxy only.
const SHELLS = new Set(['/biggy-workspace', '/biggy-workspace/', '/biggy-workspace/index.html']);
if (SHELLS.has(window.location.pathname)) {
  const groups = document.querySelectorAll('#tb-comms');
  const triggers = document.querySelectorAll('button[aria-controls="tb-comms"]');
  if (groups.length === 1 && triggers.length === 1 && !document.getElementById('biggy-workspace-notes-entry')) {
    installNotes(groups[0], triggers[0]);
    installContent(groups[0], triggers[0]);
  } else {
    console.warn('Workspace Notes unavailable: expected unique Comms anchors.');
  }
}

function installNotes(comms, trigger) {
  const el = (tag, text, cls) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (cls) node.className = cls;
    return node;
  };
  const group = el('section');
  group.id = 'biggy-workspace-notes-entry';
  group.setAttribute('role', 'group');group.setAttribute('aria-label', 'Notes');
  const heading = el('h3', 'Notes', 'tb-group-head');
  const open = el('button', 'Open notes', 'small');
  open.type = 'button';open.setAttribute('aria-expanded', 'false');
  open.setAttribute('aria-controls', 'biggy-workspace-notes-dialog');
  group.append(heading, open);comms.append(group);

  const dialog = el('dialog', undefined, 'notes-dialog');
  dialog.id = 'biggy-workspace-notes-dialog';
  dialog.setAttribute('aria-labelledby', 'biggy-workspace-notes-title');
  const head = el('div', undefined, 'notes-dialog-head');
  const title = el('h2', 'Notes');title.id = 'biggy-workspace-notes-title';
  const close = el('button', 'Close');close.type = 'button';
  const status = el('p');status.id = 'notes-link-status';status.setAttribute('role', 'status');
  const root = el('div', undefined, 'notes-workspace');
  head.append(title, close);dialog.append(head, status, root);document.body.append(dialog);
  // Existing scoped stylesheet includes a bounded, internally scrolling dialog.
  if (!document.getElementById('biggy-notes-style')) {
    const style = el('link');style.id = 'biggy-notes-style';style.rel = 'stylesheet';
    style.href = '/static/biggy-notes.css?v=7965b05b1f05f234';document.head.append(style);
  }
  let widget = null, opening = false, tasks = [], projects = [];
  async function readList(kind) {
    const response = await fetch('/biggy-workspace/api/v1/' + kind, {credentials: 'same-origin'});
    if (!response.ok) throw Error('Planner ' + kind + ' unavailable');
    const out = await response.json();
    if (!Array.isArray(out[kind])) throw Error('Planner ' + kind + ' response invalid');
    return out[kind];
  }
  open.addEventListener('click', async () => {
    if (opening) return;
    opening = true;open.disabled = true;
    // Use the existing menu action; do not reach into upstream lexical state.
    if (trigger.getAttribute('aria-expanded') === 'true') trigger.click();
    try {
      if (!dialog.open) dialog.showModal();
      open.setAttribute('aria-expanded', 'true');
      status.textContent = 'Loading notes and planner links…';
      const lists = await Promise.allSettled([readList('tasks'), readList('projects')]);
      tasks = lists[0].status === 'fulfilled' ? lists[0].value : [];
      projects = lists[1].status === 'fulfilled' ? lists[1].value : [];
      status.textContent = lists.every(item => item.status === 'fulfilled') ? ''
        : 'Some planner links are unavailable. Existing notes and saved references are preserved.';
      if (!widget) {
        const module = await import('/static/office-planner/notes-ui.js?v=c846e8f09051b128');
        widget = module.mountNotes(root, {getTasks: () => tasks, getProjects: () => projects,
          taskKind: 'workspace_task', projectKind: 'workspace_project'});
      } else await widget.refresh();
    } catch (error) {
      status.textContent = 'Notes could not be opened: ' + String(error.message || error);
    } finally {opening = false;open.disabled = false;}
  });
  // Keep Escape local to this modal; browser cancel still closes it normally.
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Escape') event.stopPropagation();
  });
  close.addEventListener('click', () => dialog.close());
  dialog.addEventListener('close', () => {
    open.setAttribute('aria-expanded', 'false');trigger.focus({preventScroll: true});
  });
}

// Existing authenticated first-party content view; Close hides, preserving its draft.
function installContent(comms, trigger) {
  if(document.getElementById('biggy-workspace-content-entry')) return;
  const el=(tag,text)=>{const node=document.createElement(tag);if(text!==undefined)node.textContent=text;return node;};
  const group=el('section');group.id='biggy-workspace-content-entry';group.setAttribute('role','group');group.setAttribute('aria-label','Content');
  const heading=el('h3','Content');heading.className='tb-group-head';const open=el('button','Open content toolbox');open.type='button';open.className='small';open.setAttribute('aria-controls','biggy-workspace-content-dialog');open.setAttribute('aria-expanded','false');group.append(heading,open);comms.append(group);
  // The existing central host validates the exact Workspace frame before opening.
  fetch('/api/biggy/workshop/capabilities',{credentials:'same-origin'}).then(r=>r.ok?r.json():null).then(c=>{
    if(!c?.enabled||!group.isConnected||window.parent===window)return;
    const workshop=el('button','3D Workshop');workshop.id='biggy-workshop-open';workshop.type='button';workshop.className='small';
    workshop.setAttribute('aria-expanded','false');group.append(workshop);
    workshop.addEventListener('click',()=>{if(trigger.getAttribute('aria-expanded')==='true')trigger.click();window.parent.postMessage({type:'biggy.workshop.open.v1'},location.origin);});
  }).catch(()=>{});
  const style=el('link');style.rel='stylesheet';style.href='/static/biggy-workspace-content-host.css?v=content-host-v1';document.head.append(style);
  const dialog=el('dialog');dialog.id='biggy-workspace-content-dialog';dialog.setAttribute('aria-labelledby','biggy-workspace-content-title');
  const head=el('header'),title=el('h2','Content toolbox'),close=el('button','Close');title.id='biggy-workspace-content-title';close.type='button';head.append(title,close);
  const frame=el('iframe');frame.title='Daily Bones content toolbox';frame.setAttribute('referrerpolicy','same-origin');dialog.append(head,frame);document.body.append(dialog);
  let loaded=false;
  open.addEventListener('click',()=>{if(trigger.getAttribute('aria-expanded')==='true')trigger.click();if(!loaded){frame.src='/api/biggy/pa/content/view';loaded=true;}if(!dialog.open)dialog.showModal();open.setAttribute('aria-expanded','true');if(loaded)frame.contentWindow?.postMessage({type:'biggy.content.resume.v1'},window.location.origin);});
  close.addEventListener('click',()=>dialog.close());
  dialog.addEventListener('keydown',event=>{if(event.key==='Escape')event.stopPropagation();});
  dialog.addEventListener('close',()=>{open.setAttribute('aria-expanded','false');trigger.focus({preventScroll:true});});
  window.addEventListener('message',event=>{
    if(event.origin!==window.location.origin||event.source!==frame.contentWindow||!dialog.open)return;
    const data=event.data;if(!data||typeof data!=='object'||Array.isArray(data)||Object.keys(data).length!==1||data.type!=='biggy.content.close.v1')return;
    dialog.close();
  });
}
