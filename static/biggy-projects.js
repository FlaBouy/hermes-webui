// Biggy Project Reviews — mirror of Claude Projects (2026-11-24, Lane B stage 2).
// Projects page · Project page (Instructions, Context, Memory, Scheduled, model/mode) · Review System memory.
// Data: /api/biggy/projects/* (api/biggy_projects.py). Opened from Engineering Tools -> PROJECT REVIEWS.

const API = '/api/biggy/projects';
const csrf = () => window.parent?.__HERMES_CONFIG__?.csrfToken || window.__HERMES_CONFIG__?.csrfToken || '';
async function get(path) {
  const r = await fetch(API + path, { credentials: 'same-origin', cache: 'no-store' });
  const v = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(v.error || `HTTP ${r.status}`);
  return v;
}
async function post(path, body) {
  const r = await fetch(API + path, {
    method: 'POST', credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf() },
    body: JSON.stringify(body),
  });
  const v = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(v.error || `HTTP ${r.status}`);
  return v;
}
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const day = (iso) => { try { const d = new Date(iso); const now = new Date(); return d.toLocaleDateString('en-US', d.getFullYear() === now.getFullYear() ? { month: 'short', day: 'numeric' } : { month: 'short', day: 'numeric', year: 'numeric' }); } catch { return ''; } };
const size = (n) => n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n >= 1e3 ? `${(n / 1e3).toFixed(1)} kB` : `${n} B`;

const CSS = `
.bp-pane{position:absolute;z-index:90;left:50%;top:80px;height:calc(100vh - 230px);min-height:420px;width:min(1180px,calc(100% - 270px));box-sizing:border-box;transform:translateX(-50%);display:flex;flex-direction:column;border:1px solid rgba(78,204,163,.32);border-radius:8px;background:rgba(5,10,14,.97);box-shadow:0 16px 42px rgba(0,0,0,.5);color:#d9f7ff;font:12px/1.4 ui-monospace,SFMono-Regular,Menlo,monospace;pointer-events:auto}
.bp-pane[hidden]{display:none}
.bp-head{display:flex;align-items:center;gap:10px;padding:11px 14px;border-bottom:1px solid rgba(78,204,163,.22)}
.bp-head .bp-crumb{flex:1;min-width:0;color:#75e5b8;font-weight:800;letter-spacing:.1em;font-size:11px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.bp-head .bp-crumb a{color:#8eb4c8;cursor:pointer;text-decoration:none}
.bp-btn{border:1px solid rgba(98,219,255,.35);border-radius:4px;background:rgba(9,30,40,.9);color:#9edcff;font:800 9px/1 ui-monospace,SFMono-Regular,Menlo,monospace;letter-spacing:.08em;padding:7px 9px;cursor:pointer;white-space:nowrap}
.bp-btn:hover{border-color:#75e5b8;color:#d9f7ff}.bp-btn.is-primary{background:rgba(78,204,163,.2);border-color:#75e5b8;color:#e8fff6}
.bp-btn[disabled]{opacity:.45;cursor:default}
.bp-x{border:1px solid rgba(78,204,163,.35);border-radius:4px;background:rgba(13,17,23,.82);color:#b8d6df;font:800 16px/1 ui-monospace,monospace;padding:3px 8px;cursor:pointer}
.bp-body{flex:1;min-height:0;overflow:auto;padding:16px 22px}
.bp-title{margin:0 0 4px;font:700 22px/1.2 Georgia,'Times New Roman',serif;color:#e9f7fb;letter-spacing:.01em}
.bp-desc{color:#8eb4c8;font-size:12px;margin:0 0 14px}
.bp-tools{display:flex;gap:8px;align-items:center;margin:0 0 14px}
.bp-tools input,.bp-tools select{background:rgba(6,17,25,.9);border:1px solid rgba(98,219,255,.28);border-radius:4px;color:#d9f7ff;font:11px ui-monospace,monospace;padding:6px 8px}
.bp-tools input{flex:1}
.bp-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:10px}
.bp-card{display:flex;gap:10px;align-items:center;padding:12px;border:1px solid rgba(98,219,255,.18);border-radius:6px;background:rgba(3,12,19,.72);cursor:pointer;text-align:left;color:inherit;font:inherit}
.bp-card:hover{border-color:rgba(78,204,163,.6);background:rgba(8,33,27,.6)}
.bp-card .bp-ico{width:28px;height:28px;border:1px solid rgba(98,219,255,.3);border-radius:5px;display:grid;place-items:center;color:#8eb4c8;flex:none}
.bp-card b{display:block;font-size:12px;color:#e9f7fb}.bp-card small{color:#7896a6}
.bp-card .bp-pin{margin-left:auto;color:#ffcf6b;font-size:13px}
.bp-card.is-unset{opacity:.72;border-style:dashed}
.bp-year{grid-column:1/-1;margin:10px 0 2px;color:#8eb4c8;font-weight:800;font-size:9px;letter-spacing:.14em}
.bp-proj{display:grid;grid-template-columns:minmax(0,1fr) 300px;gap:22px}
.bp-compose{border:1px solid rgba(98,219,255,.3);border-radius:8px;background:rgba(6,17,25,.85);padding:10px}
.bp-compose textarea{width:100%;box-sizing:border-box;min-height:54px;background:transparent;border:0;color:#d9f7ff;font:12px/1.4 ui-monospace,monospace;resize:vertical;outline:none}
.bp-compose .bp-row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.bp-compose select{background:#0b1520;color:#d9f7ff;border:1px solid rgba(255,255,255,.18);border-radius:4px;font:10px ui-monospace,monospace;padding:3px}
.bp-note{color:#7896a6;font-size:10px}
.bp-recents h4,.bp-side h4{margin:16px 0 6px;color:#8eb4c8;font-size:9px;letter-spacing:.14em}
.bp-recent{display:flex;justify-content:space-between;gap:10px;padding:9px 2px;border-bottom:1px solid rgba(255,255,255,.06);cursor:pointer}
.bp-recent:hover{color:#75e5b8}.bp-recent small{color:#7896a6}
.bp-side .bp-item{display:flex;align-items:center;gap:8px;padding:11px 2px;border-bottom:1px solid rgba(255,255,255,.07)}
.bp-side .bp-item span{flex:1}.bp-side .bp-item small{color:#7896a6}
.bp-side .bp-item button{background:none;border:0;color:#9edcff;font:inherit;cursor:pointer}
.bp-side .bp-item button:hover{color:#75e5b8}
.bp-ref{display:grid;gap:2px;padding:8px 2px;border-bottom:1px solid rgba(255,255,255,.07)}.bp-ref b{font-size:11px;color:#e9f7fb}.bp-ref small{color:#7896a6;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bp-ref span{display:flex;gap:10px}.bp-ref button{background:none;border:0;color:#9edcff;font:inherit;font-size:10px;cursor:pointer;padding:0}.bp-ref button:hover{color:#75e5b8}
.bp-browse{border:1px solid rgba(98,219,255,.2);border-radius:4px;max-height:260px;overflow:auto;margin:4px 0 8px}.bp-browse div{padding:6px 8px;border-bottom:1px solid rgba(255,255,255,.05);cursor:pointer}.bp-browse div:hover{background:rgba(78,204,163,.12)}.bp-crumbs{margin:4px 0;color:#9edcff}.bp-crumbs a{cursor:pointer;color:#9edcff}.bp-crumbs a:hover{color:#75e5b8}
.bp-sections{display:grid;grid-template-columns:1fr;gap:12px;margin-top:18px}.bp-sections section{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));column-gap:18px;align-items:start}.bp-sections section>h4,.bp-sections section>p,.bp-sections section>.bp-btn{grid-column:1/-1;justify-self:start}
.bp-sections section{border:1px solid rgba(98,219,255,.16);border-radius:6px;padding:8px 10px;background:rgba(3,12,19,.55);min-width:0}
.bp-sections h4{margin:2px 0 6px;color:#8eb4c8;font-size:9px;letter-spacing:.14em}
.bp-row2{display:flex;align-items:center;gap:8px;padding:5px 0;border-bottom:1px solid rgba(255,255,255,.05)}
.bp-row2>div{flex:1;min-width:0}.bp-row2 b{display:block;font-size:11px;color:#e9f7fb;font-weight:600}.bp-row2 small{display:block;color:#7896a6;font-size:10px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.bp-row2 span{display:flex;gap:8px;flex:none}.bp-row2 button{background:none;border:0;color:#9edcff;font:inherit;font-size:10px;cursor:pointer;padding:0}.bp-row2 button:hover{color:#75e5b8}
.bp-sections .bp-btn{margin-top:8px}.bp-check{cursor:pointer}.bp-check input{flex:none;margin:0}

.bp-switch{display:flex;align-items:center;gap:8px;margin-top:10px;color:#8eb4c8;font-size:10px}
.bp-modal{position:absolute;inset:0;z-index:5;background:rgba(0,0,0,.55);display:flex;align-items:center;justify-content:center;border-radius:8px}
.bp-dialog{width:min(760px,92%);max-height:86%;display:flex;flex-direction:column;background:#0a141c;border:1px solid rgba(78,204,163,.4);border-radius:8px;box-shadow:0 20px 50px rgba(0,0,0,.6)}
.bp-dialog header{display:flex;align-items:center;gap:8px;padding:12px 14px;border-bottom:1px solid rgba(255,255,255,.08)}
.bp-dialog header b{flex:1;font-size:12px;color:#e9f7fb}
.bp-dialog .bp-dbody{flex:1;min-height:0;overflow:auto;padding:12px 14px}
.bp-dialog footer{display:flex;justify-content:flex-end;gap:8px;padding:10px 14px;border-top:1px solid rgba(255,255,255,.08);align-items:center}
.bp-dialog footer .bp-note{flex:1}
.bp-dialog textarea{width:100%;box-sizing:border-box;min-height:300px;background:rgba(6,17,25,.9);border:1px solid rgba(98,219,255,.28);border-radius:4px;color:#d9f7ff;font:12px/1.45 ui-monospace,monospace;padding:8px}
.bp-dialog input[type=text],.bp-dialog input[type=number]{width:100%;box-sizing:border-box;background:rgba(6,17,25,.9);border:1px solid rgba(98,219,255,.28);border-radius:4px;color:#d9f7ff;font:12px ui-monospace,monospace;padding:7px;margin:4px 0 10px}
.bp-dialog label{color:#8eb4c8;font-size:9px;letter-spacing:.1em;font-weight:800}
.bp-table{width:100%;border-collapse:collapse}
.bp-table th{text-align:left;color:#8eb4c8;font-size:9px;letter-spacing:.1em;padding:6px;border-bottom:1px solid rgba(255,255,255,.1);position:sticky;top:0;background:#0a141c}
.bp-table td{padding:7px 6px;border-bottom:1px solid rgba(255,255,255,.05);vertical-align:middle}
.bp-table tr.is-off td{opacity:.4}
.bp-table a{color:#d9f7ff;cursor:pointer;text-decoration:none}.bp-table a:hover{color:#75e5b8}
.bp-mem{padding:10px 4px;border-bottom:1px solid rgba(255,255,255,.07);display:grid;grid-template-columns:160px 1fr auto;gap:10px;cursor:pointer}
.bp-mem:hover b{color:#75e5b8}.bp-mem small{color:#7896a6}
.bp-viewer{position:absolute;inset:0;z-index:6;background:rgba(0,0,0,.7);display:flex;flex-direction:column;border-radius:8px}
.bp-viewer header{display:flex;gap:8px;align-items:center;padding:8px 12px;background:#0a141c}
.bp-viewer header b{flex:1}
.bp-viewer iframe,.bp-viewer img{flex:1;border:0;background:#fff;min-height:0;object-fit:contain}
.bp-pane select{width:auto;max-width:260px;display:inline-block;margin:0}.bp-pane .bp-tools input{width:auto;margin:0}.bp-pane label.bp-switch{display:flex}
.bp-status{min-height:14px;color:#75e5b8;font-size:10px}.bp-status.is-error{color:#ff9b93}
.bp-prop{border:1px solid rgba(255,207,107,.35);border-radius:6px;padding:8px;margin:6px 0;background:rgba(40,30,8,.25)}
.bp-sections section>.bp-genbar,.bp-sections section>.bp-genresults{grid-column:1/-1}
.bp-genbar{display:flex;flex-wrap:wrap;gap:6px}.bp-sections .bp-genbar .bp-btn{margin-top:0}
.bp-genresults{display:grid;gap:2px;margin-top:6px}.bp-genres{color:#7896a6;font-size:10px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}.bp-genres.is-error{color:#ff9b93}
.bp-genres button{background:none;border:0;color:#9edcff;font:inherit;cursor:pointer;padding:0}.bp-genres button:hover{color:#75e5b8}
`;

function el(tag, cls, html) { const e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }

export function createProjectReviews(host) {
  const style = el('style'); style.textContent = CSS; document.head.append(style);
  const pane = el('section', 'bp-pane');
  pane.id = 'biggyProjectsV2'; pane.hidden = true;
  pane.setAttribute('aria-label', 'Project Reviews');
  (host || document.querySelector('.layout') || document.body).append(pane);
  let navigationSerial=0;
  pane.addEventListener('click',()=>{navigationSerial++;},true);
  pane.addEventListener('input',()=>{navigationSerial++;},true);
  pane.addEventListener('change',()=>{navigationSerial++;},true);
  const st = { list: null, project: null, filter: '', sort: 'recent', gen: {}, view: '' };
  // Purple Rain menus on this pane (Rick 2026-12-17) share the one Purple Rain workspace; hidden until its service answers.
  import('/static/purple-rain/pr-entry.js?v=e58dbcbbe4cb').then((m) => m.attachProjectReviews(pane, () => st)).catch((e) => console.warn('[purple rain] entry', e));

  function shell(crumb, actions = '') {
    pane.innerHTML = `<div class="bp-head"><div class="bp-crumb">${crumb}</div>${actions}<button class="bp-x" data-act="close" aria-label="Close project reviews">×</button></div><div class="bp-body"></div>`;
    return pane.querySelector('.bp-body');
  }
  function status(msg, err) {
    let s = pane.querySelector('.bp-status');
    if (!s) { s = el('div', 'bp-status'); pane.querySelector('.bp-body')?.prepend(s); }
    s.textContent = msg || ''; s.classList.toggle('is-error', !!err);
  }

  // ---------- Projects page ----------
  async function showList(admitted = () => true) {
    const serial=++navigationSerial;
    st.view = 'loading';
    st.project = null;
    const body = shell('SMEDLEY // PROJECTS', '<button class="bp-btn" data-act="system">REVIEW SYSTEM</button><button class="bp-btn is-primary" data-act="new">NEW PROJECT</button>');
    body.innerHTML = '<p class="bp-note">Loading projects…</p>';
    let next; try { next = await get('/list'); } catch (e) { body.innerHTML = `<p class="bp-status is-error">Projects unavailable: ${esc(e.message)}</p>`; return; }
    if(!admitted()||serial!==navigationSerial)throw Error('project_reviews_scope_changed');
    st.list=next;
    renderList();
  }
  function renderList() {
    st.view='list';
    const body = pane.querySelector('.bp-body');
    const q = st.filter.toLowerCase();
    let items = st.list.projects.filter((p) => !q || (p.title + ' ' + p.folder + ' ' + p.description).toLowerCase().includes(q));
    if (st.sort === 'name') items = items.slice().sort((a, b) => a.title.localeCompare(b.title));
    if (st.sort === 'number') items = items.slice().sort((a, b) => a.folder.localeCompare(b.folder));
    body.innerHTML = `<h2 class="bp-title">Projects</h2>
      <div class="bp-tools"><input type="search" placeholder="Search projects" value="${esc(st.filter)}" data-in="filter"><select data-in="sort">
      <option value="recent"${st.sort === 'recent' ? ' selected' : ''}>Recent</option><option value="name"${st.sort === 'name' ? ' selected' : ''}>Name</option><option value="number"${st.sort === 'number' ? ' selected' : ''}>Number</option></select></div>
      <div class="bp-grid"></div>`;
    const grid = body.querySelector('.bp-grid');
    const setUp = items.filter((p) => p.setup);
    const notSet = items.filter((p) => !p.setup);
    for (const p of setUp) grid.append(card(p));
    if (notSet.length) {
      grid.append(el('div', 'bp-year', 'FOLDERS NOT SET UP AS PROJECTS'));
      for (const p of notSet) grid.append(card(p));
    }
    if (!items.length) grid.append(el('p', 'bp-note', 'No projects match.'));
  }
  function card(p) {
    const c = el('button', 'bp-card' + (p.setup ? '' : ' is-unset'));
    c.type = 'button';
    c.innerHTML = `<span class="bp-ico">▤</span><span><b>${esc(p.title)}</b><small>${p.setup ? esc(day(p.updated)) : esc(p.rel) + ' · click to set up'}</small></span>${p.pinned ? '<span class="bp-pin" title="Pinned">📌</span>' : ''}`;
    c.onclick = () => p.setup ? openProject(p.rel) : setupPrompt(p);
    return c;
  }
  function setupPrompt(p) {
    modal(`Set up ${esc(p.folder)} as a project`, `<p>Adds a <b>_Project</b> folder (instructions, memory, chats, outputs) to <code>${esc(p.rel)}</code>. Nothing already in the folder is moved or changed.</p>
      <label>TITLE</label><input type="text" data-f="title" value="${esc(p.folder)}"><label>DESCRIPTION</label><input type="text" data-f="description" placeholder="One line about the project">`,
      async (d) => { const r = await post('/setup', { rel: p.rel, title: d.querySelector('[data-f=title]').value, description: d.querySelector('[data-f=description]').value }); closeModal(); await openProject(r.rel); }, 'Set up');
  }
  function newProject() {
    const y = new Date().getFullYear();
    modal('New project', `<label>YEAR FOLDER</label><input type="number" data-f="year" value="${y}" min="2000" max="2100">
      <label>PROJECT NUMBER (folder name)</label><input type="text" data-f="number" placeholder="e.g. 26BR-131">
      <label>TITLE</label><input type="text" data-f="title" placeholder="e.g. 26BR-131 B2 FEEDWATER PUMPS">
      <label>DESCRIPTION</label><input type="text" data-f="description" placeholder="One line about the project">
      <p class="bp-note">Creates RAG_Pool/Library/Projects/Projects - YEAR/NUMBER and its _Project folder. Drop the review documents into that folder.</p>`,
      async (d) => {
        const v = (k) => d.querySelector(`[data-f=${k}]`).value.trim();
        if (!v('number')) throw new Error('Project number is required');
        const r = await post('/create', { year: v('year'), number: v('number'), title: v('title') || v('number'), description: v('description') });
        closeModal(); await openProject(r.rel);
      }, 'Create');
  }

  // ---------- Project page ----------
  async function openProject(rel, admitted = () => true) {
    const serial=++navigationSerial;
    st.view='loading';
    shell(`<a data-act="list">PROJECTS</a> / …`);
    let next; try { next = await get('/project?rel=' + encodeURIComponent(rel)); } catch (e) { status('Could not open project: ' + e.message, true); return; }
    if(!admitted()||serial!==navigationSerial)throw Error('project_reviews_scope_changed');
    st.project=next;
    if(next.setup!==true)throw Error('project_reviews_project_not_configured');
    renderProject();
  }
  function renderProject() {
    st.view='project';
    const p = st.project, m = p.meta;
    const body = shell(`<a data-act="list">PROJECTS</a> / ${esc(m.title)}`, `<button class="bp-btn" data-pr-entry="project" aria-haspopup="menu" title="Open this project's drawings in Purple Rain" hidden>PURPLE RAIN ▾</button><button class="bp-btn" data-act="pin">${m.pinned ? 'UNPIN' : 'PIN'}</button>`);
    const modelOpts = (p.models || []).map((o) => `<option value="${o.provider}|${o.name}"${m.model?.provider === o.provider && m.model?.name === o.name ? ' selected' : ''}>${esc(o.label)}</option>`).join('');
    const recents = p.recents.length ? p.recents.map((r) => `<div class="bp-recent" data-chat="${esc(r.id)}"><span>${esc(r.title)}</span><small>${esc(day(r.updated))}</small></div>`).join('')
      : '<p class="bp-note">No review sessions yet.</p>';
    body.innerHTML = `<div class="bp-status"></div><h2 class="bp-title" data-act="edit-head" title="Edit title and description" style="cursor:pointer">${esc(m.title)}</h2>
      <p class="bp-desc" data-act="edit-head" style="cursor:pointer">${esc(m.description || 'Add a description')}</p>
      <div class="bp-proj"><div>
        <div class="bp-compose"><textarea data-in="prompt" placeholder="New session in ${esc(m.title)}" disabled></textarea>
          <div class="bp-row"><button class="bp-btn" data-act="attach" title="Add a file to the project folder">+ FILE</button>
          <button class="bp-btn" data-act="ref-add">ADD REFERENCE</button><span style="flex:1"></span>
          <select data-in="model" title="Reviewer model">${modelOpts}</select>
          <select data-in="effort" title="Effort">${['low', 'medium', 'high'].map((e) => `<option${m.model?.effort === e ? ' selected' : ''}>${e}</option>`).join('')}</select>
          <select data-in="mode" title="Mode"><option value="ask"${m.mode !== 'auto' ? ' selected' : ''}>Ask first</option><option value="auto"${m.mode === 'auto' ? ' selected' : ''}>Auto</option></select></div>
          <p class="bp-note">Review sessions are the next build stage; instructions, context and memory set here are what each session will start from.</p></div>
        <div class="bp-recents"><h4>RECENTS</h4>${recents}</div>
        ${p.outputs.length ? `<div class="bp-recents"><h4>OUTPUTS</h4>${p.outputs.map((o) => `<div class="bp-recent" data-out="${esc(o.name)}"><span>${esc(o.name)}</span>${/\.pdf$/i.test(o.name) ? `<button class="bp-btn" data-pr-entry="output" data-pr-file="${esc(o.name)}" data-pr-outputs="1" aria-haspopup="menu" hidden>PURPLE RAIN ▾</button>` : ''}<small>${esc(day(o.modified))}</small></div>`).join('')}</div>` : ''}
      </div><aside class="bp-side">
        <div class="bp-item"><span>Instructions</span><button data-act="instructions">Edit</button></div>
        <div class="bp-item"><span>Context <small>${p.context.length} files</small></span><button data-act="context">View</button><button data-act="attach">Add</button></div>
        <div class="bp-item"><span>Memory <small>${p.memory.length} entries</small></span><button data-act="memory">View</button></div>
        <div class="bp-item"><span>Scheduled</span><button data-act="scheduled">Add</button></div>
        <p class="bp-note" style="margin-top:12px">${esc(p.rel)}</p>
      </aside></div>
      <div class="bp-sections">
        <section data-sec="gen">${genSection(p)}</section>
        <section><h4>REFERENCES</h4>
          ${(p.references || []).map((r, i) => `<div class="bp-row2"><div><b>${esc(r.label)}</b><small title="${esc(r.path)}">${esc(r.path)} · ${r.files < 0 ? 'missing' : r.files + ' files'}</small></div><span><button data-ref-edit="${i}">Change</button><button data-ref-del="${i}">Remove</button></span></div>`).join('') || '<p class="bp-note">Point at the NEC, plant specs, equipment cut sheets and anything else that supports the drawings.</p>'}
          <button class="bp-btn" data-act="ref-add">+ ADD REFERENCE</button></section>
        <section><h4>PLANT TEMPLATES</h4>
          ${(p.templates || []).map((r) => `<div class="bp-row2"><div><b>${esc(r.label)}</b><small title="${esc(r.path)}">${r.path ? esc(r.path) + ' · ' + (r.files < 0 ? 'missing' : r.files + ' files') : 'Not set'}</small></div><span><button data-tpl-set="${esc(r.label)}">${r.path ? 'Change' : 'Set'}</button>${r.path ? `<button data-tpl-clear="${esc(r.label)}">Clear</button>` : ''}</span></div>`).join('')}
          <button class="bp-btn" data-act="tpl-add">+ ADD TEMPLATE</button></section>
        <section><h4>SHARED LIBRARIES</h4>
          <label class="bp-row2 bp-check"><input type="checkbox" data-in="library"${m.use_library !== false ? ' checked' : ''}><div><b>Use the shared library</b><small>ARGUS searches the checked areas during reviews</small></div></label>
          ${(p.library_roots || []).map((n) => `<label class="bp-row2 bp-check"><input type="checkbox" data-lib="${esc(n)}"${(p.libraries || []).includes(n) ? ' checked' : ''}${m.use_library === false ? ' disabled' : ''}><div><b>${esc(n)}</b></div></label>`).join('')}
        </section>
      </div>`;
  }
  // ---------- drawing generators ----------
  const genKey = (kind) => `${st.project.rel}|${kind}`;
  function genResult(g) {             // one short line, only after a run
    const s = st.gen[genKey(g.kind)];
    if (!s || s.state === 'running') return '';
    const r = s.result || {};
    const text = s.state === 'failed' ? `${g.label}: failed — ${r.error || 'see report'}`
      : `${g.label}: ${(r.dwg || '').split('/').pop()} · ${r.verify.found}/${r.verify.expected} read back · ${(r.flags || []).length} to check`;
    return `<span class="bp-genres${s.state === 'failed' ? ' is-error' : ''}" title="${esc(r.dwg || r.error || '')}">${esc(text)}${r.report ? ` <button data-gen-report="${esc(g.kind)}">report</button>` : ''}</span>`;
  }
  function genButton(g) {
    const s = st.gen[genKey(g.kind)];
    const busy = s && s.state === 'running';
    return `<button class="bp-btn" data-gen="${esc(g.kind)}" title="${'Open the ' + esc(g.label.toLowerCase()) + ' review pane'}">${esc(g.label.toUpperCase())}${busy ? ` · ${s.elapsed || 0}S` : ''}</button>`;
  }
  function genSection(p) {
    const gens = p.generators || [];
    const results = gens.map(genResult).filter(Boolean).join('');
    return `<h4>DRAWING GENERATORS</h4><div class="bp-genbar">${gens.map(genButton).join('')}<button class="bp-btn" data-act="create-3d" title="Build and review a 3D model from the steel sheet drawing">CREATE 3D</button><button class="bp-btn" data-act="gen-setup" title="Files and settings for the generators">SETUP</button></div>${results ? `<div class="bp-genresults">${results}</div>` : ''}`;
  }
  function genSetupPick() {
    const gens = st.project.generators || [];
    modal('Generator setup', `<div class="bp-genbar">${gens.map((g) => `<button class="bp-btn" data-gen-setup="${esc(g.kind)}">${esc(g.label.toUpperCase())}</button>`).join('')}</div>`, null);
  }
  function genRefresh() { const sec = pane.querySelector('[data-sec=gen]'); if (sec && st.project) sec.innerHTML = genSection(st.project); }
  async function genSetup(kind, runAfter) {
    const c = await get('/generate/config?rel=' + encodeURIComponent(st.project.rel));
    const cfg = c.config, sec = cfg[kind] || {}, entry = c.catalog.find((x) => x.kind === kind);
    const opts = (list, val) => `<option value=""></option>` + list.map((f) => `<option${f === val ? ' selected' : ''}>${esc(f)}</option>`).join('');
    const sel = (k, list, label, val) => `<label>${label}</label><select data-c="${k}" style="width:100%;max-width:none">${opts(list, val)}</select>`;
    const txt = (k, label, val, ph = '') => `<label>${label}</label><input type="text" data-c="${k}" value="${esc(val || '')}" placeholder="${esc(ph)}">`;
    const extraLabels = { source_note: ['INCOMING SOURCE NOTE (\\P = new line)', 'e.g. 8-XX 1000 KVA\\PTRANSFORMER\\PSECONDARY'], panel_secondary: ['LIGHTING PANEL TRANSFORMER SECONDARY (optional)', 'e.g. 120/240V 1PH'] };
    modal(`Set up ${esc(entry.label)} generator`, `<p class="bp-note">Settings are saved to oda-generator.json in the project folder and shared by all generators. Files are picked from the project folder.</p>
      ${txt('job_no', 'JOB NUMBER (badge)', cfg.job_no)}${txt('mcc_tag', 'MCC TAG', cfg.mcc_tag, 'e.g. 8-XX')}${txt('old_mcc_text', 'OLD MCC TEXT TO REPLACE ON THE TEMPLATE (optional)', cfg.old_mcc_text, 'e.g. MCC 8-9B')}
      ${sel('rockwell_submittal', c.files.docx, 'ROCKWELL SUBMITTAL (.docx)', cfg.rockwell_submittal)}${sel('motor_list', c.files.xlsx, 'MOTOR LIST', cfg.motor_list)}${txt('motor_list_sheet', 'MOTOR LIST SHEET (blank = second sheet)', cfg.motor_list_sheet)}
      ${sel('badge_source', c.files.dwg, 'DRAWING WITH THE EGS BADGE (job number only)', cfg.badge_source)}${txt('output_dir', 'SAVE DRAWINGS IN (project folder path)', cfg.output_dir)}
      ${sel('k:template', c.files.dwg, `${esc(entry.label.toUpperCase())} DRAWING TO BUILD ON`, sec.template)}${txt('k:base_name', 'DRAWING NUMBER (file name before GENERATED)', sec.base_name)}
      ${entry.extra.map((k) => txt('k:' + k, extraLabels[k]?.[0] || k, sec[k], extraLabels[k]?.[1] || '')).join('')}`,
      async (d) => {
        const out = { [kind]: {} };
        d.querySelectorAll('[data-c]').forEach((x) => { const k = x.dataset.c; if (k.startsWith('k:')) out[kind][k.slice(2)] = x.value; else out[k] = x.value; });
        const r = await post('/generate/config', { rel: st.project.rel, config: out });
        st.project.generators = r.generators; closeModal(); genRefresh();
        if (runAfter && r.generators.find((x) => x.kind === kind)?.configured) await generate(kind);
        else if (runAfter) status('Some settings are still missing for this generator.', true);
      }, runAfter ? 'Save and generate' : 'Save');
  }
  async function generate(kind) {
    if (!(st.project.generators || []).find((x) => x.kind === kind)?.configured) return genSetup(kind, true);
    const key = genKey(kind);
    const r = await post('/generate', { rel: st.project.rel, kind });
    st.gen[key] = { job: r.job, state: 'running', elapsed: 0 };
    genRefresh();
    const poll = async () => {
      try {
        const s = await get('/generate/status?job=' + encodeURIComponent(r.job));
        st.gen[key] = { job: r.job, state: s.state, elapsed: s.elapsed, result: s.result };
      } catch (e) { st.gen[key] = { job: r.job, state: 'failed', result: { error: e.message } }; }
      genRefresh();
      if (st.gen[key].state === 'running') setTimeout(poll, 3000);
    };
    setTimeout(poll, 2000);
  }
  async function genReport(kind) {
    const g = st.gen[genKey(kind)];
    const r = await get('/generate/report?job=' + encodeURIComponent(g.job));
    modal(esc(r.name), `<p class="bp-note">${esc(r.path)}</p><pre style="white-space:pre-wrap">${esc(r.text)}</pre>`, null);
  }

  async function update(fields) {
    st.project = await post('/update', { rel: st.project.rel, ...fields });
    renderProject();
  }

  function editHead() {
    const m = st.project.meta;
    modal('Project details', `<label>TITLE</label><input type="text" data-f="title" value="${esc(m.title)}"><label>DESCRIPTION</label><input type="text" data-f="description" value="${esc(m.description)}">`,
      async (d) => { await update({ title: d.querySelector('[data-f=title]').value, description: d.querySelector('[data-f=description]').value }); closeModal(); }, 'Save');
  }
  function instructions() {
    modal('Set project instructions', `<p class="bp-note">Instructions and information for every review session in ${esc(st.project.meta.title)}. They work alongside the Review System knowledge.</p><textarea data-f="text">${esc(st.project.instructions)}</textarea>`,
      async (d) => { st.project = await post('/instructions', { rel: st.project.rel, text: d.querySelector('[data-f=text]').value }); closeModal(); renderProject(); }, 'Save instructions');
  }
  function context() {
    const p = st.project;
    const excluded = new Set(p.meta.context?.excluded || []);
    const rows = p.context.map((f) => `<tr><td><a data-open="${esc(f.name)}">${esc(f.name)}</a>${f.linked ? ' <small class="bp-note">(added folder)</small>' : ''}${/\.pdf$/i.test(f.name) ? ` <button class="bp-btn" data-pr-entry="file" data-pr-file="${esc(f.name)}" aria-haspopup="menu" hidden>PURPLE RAIN ▾</button>` : ''}</td><td>${size(f.size)}</td><td>${esc(day(f.modified))}</td></tr>`).join('');
    const folders = (p.meta.context?.added_folders || []).map((x) => `<li>${esc(x)}</li>`).join('');
    modal('Context', `<div class="bp-tools"><input type="search" placeholder="Search files" data-f="q"></div>
      <table class="bp-table"><thead><tr><th>NAME</th><th>SIZE</th><th>DATE</th></tr></thead><tbody>${rows}</tbody></table>
      ${folders ? `<h4 class="bp-note" style="margin-top:12px">ADDED FOLDERS</h4><ul>${folders}</ul>` : ''}
      <p class="bp-note">Excluded from context: ${esc([...excluded].join(', ') || 'none')}</p>`,
      null, null, `${p.context.length} files · ${size(p.context_bytes)}`);
    const d = pane.querySelector('.bp-dialog');
    d.querySelector('[data-f=q]').oninput = (e) => {
      const q = e.target.value.toLowerCase();
      for (const tr of d.querySelectorAll('tbody tr')) tr.hidden = q && !tr.textContent.toLowerCase().includes(q);
    };
  }
  async function memory() {
    const p = st.project;
    const list = p.memory.map((mm) => `<div class="bp-mem" data-mem="${esc(mm.name)}"><b>${esc(mm.name)}</b><small>${esc(mm.summary)}</small><small>Updated ${esc(day(mm.updated))}</small></div>`).join('');
    modal('Memory', `${list || '<p class="bp-note">No memory entries yet.</p>'}<p class="bp-note" style="margin-top:10px">Project memory carries a review across sessions. Lessons that apply to every review go to the Review System.</p>`,
      null, null, '', '<button class="bp-btn" data-act="mem-new">NEW ENTRY</button>');
  }
  async function memoryEntry(name) {
    const r = await get(`/memory?rel=${encodeURIComponent(st.project.rel)}&name=${encodeURIComponent(name)}`);
    modal(`Memory · ${esc(name)}`, `<textarea data-f="text">${esc(r.text)}</textarea>`,
      async (d) => { st.project = await post('/memory', { rel: st.project.rel, name, text: d.querySelector('[data-f=text]').value }); closeModal(); renderProject(); memory(); }, 'Save');
  }
  function memoryNew() {
    modal('New memory entry', '<label>NAME</label><input type="text" data-f="name" placeholder="e.g. Open Items">',
      async (d) => { const name = d.querySelector('[data-f=name]').value.trim(); if (!name) throw new Error('Name is required'); st.project = await post('/memory', { rel: st.project.rel, name, text: `# ${name}\n` }); closeModal(); memoryEntry(name); }, 'Create');
  }
  function addFolder() {
    const cur = (st.project.meta.context?.added_folders || []).join('\n');
    modal('Add folder', `<p class="bp-note">Link folders from the Library as extra context for this project, one per line, relative to RAG_Pool (for example <code>Library/Vendor Data/Allen Bradley</code> or <code>Library/Electrical Resources/GP Brewton</code>). Files stay where they are.</p><textarea data-f="folders" style="min-height:140px">${esc(cur)}</textarea>`,
      async (d) => { await update({ added_folders: d.querySelector('[data-f=folders]').value.split('\n').map((s) => s.trim()).filter(Boolean) }); closeModal(); }, 'Save');
  }
  async function refEditor(index) {
    const p = st.project;
    const refs = (p.meta.references || []).map((r) => ({ ...r }));
    const cur = index != null ? refs[index] : { label: (p.reference_labels || [])[0] || 'Other', path: '' };
    const labels = p.reference_labels || [];
    modal(index != null ? 'Change reference' : 'Add reference', `<label>WHAT IT IS</label>
      <input type="text" data-f="label" list="bpRefLabels" value="${esc(cur.label)}"><datalist id="bpRefLabels">${labels.map((l) => `<option value="${esc(l)}">`).join('')}</datalist>
      <label>FOLDER IN THE LIBRARY</label><div class="bp-crumbs" data-f="crumbs"></div><div class="bp-browse" data-f="browse"></div>
      <p class="bp-note">Selected: <b data-f="sel">${esc(cur.path || 'none')}</b></p>`,
      async (d) => {
        const path = d.querySelector('.bp-dialog').__path || '';
        if (!path) throw new Error('Pick a folder (open it, then Save)');
        const item = { label: d.querySelector('[data-f=label]').value.trim() || 'Other', path };
        if (index != null) refs[index] = item; else refs.push(item);
        await update({ references: refs }); closeModal();
      }, 'Save');
    const d = pane.querySelector('.bp-dialog');
    async function go(path) {
      let r; try { r = await get('/browse?path=' + encodeURIComponent(path)); } catch (e) { d.querySelector('[data-f=browse]').innerHTML = `<div>${esc(e.message)}</div>`; return; }
      d.__path = r.path;
      d.querySelector('[data-f=sel]').textContent = r.path || 'Library (pick a folder)';
      const parts = r.path ? r.path.split('/') : [];
      d.querySelector('[data-f=crumbs]').innerHTML = '<a data-go="">Library</a>' + parts.map((x, i) => ` / <a data-go="${esc(parts.slice(0, i + 1).join('/'))}">${esc(x)}</a>`).join('');
      d.querySelector('[data-f=browse]').innerHTML = (r.folders.map((n) => `<div data-go="${esc((r.path ? r.path + '/' : '') + n)}">📁 ${esc(n)}</div>`).join('') || '<div class="bp-note">No subfolders</div>')
        + `<div class="bp-note">${r.files} files in this folder</div>`;
    }
    d.addEventListener('click', (e) => { const g = e.target.closest('[data-go]'); if (g) { e.stopPropagation(); go(g.dataset.go); } });
    go(cur.path ? cur.path : '');
  }
  function folderPicker(title, startPath, labelValue, labels, onPick) {
    modal(title, `<label>WHAT IT IS</label>
      <input type="text" data-f="label" list="bpPickLabels" value="${esc(labelValue)}"><datalist id="bpPickLabels">${(labels || []).map((l) => `<option value="${esc(l)}">`).join('')}</datalist>
      <label>FOLDER IN THE LIBRARY</label><div class="bp-crumbs" data-f="crumbs"></div><div class="bp-browse" data-f="browse"></div>
      <p class="bp-note">Selected: <b data-f="sel">${esc(startPath || 'none')}</b></p>`,
      async (m) => {
        const path = m.querySelector('.bp-dialog').__path || '';
        if (!path) throw new Error('Pick a folder (open it, then Save)');
        await onPick(m.querySelector('[data-f=label]').value.trim(), path); closeModal();
      }, 'Save');
    const d = pane.querySelector('.bp-dialog');
    async function go(path) {
      let r; try { r = await get('/browse?path=' + encodeURIComponent(path)); } catch (e) { d.querySelector('[data-f=browse]').innerHTML = `<div>${esc(e.message)}</div>`; return; }
      d.__path = r.path;
      d.querySelector('[data-f=sel]').textContent = r.path || 'Library (pick a folder)';
      const parts = r.path ? r.path.split('/') : [];
      d.querySelector('[data-f=crumbs]').innerHTML = '<a data-go="">Library</a>' + parts.map((x, i) => ` / <a data-go="${esc(parts.slice(0, i + 1).join('/'))}">${esc(x)}</a>`).join('');
      d.querySelector('[data-f=browse]').innerHTML = (r.folders.map((n) => `<div data-go="${esc((r.path ? r.path + '/' : '') + n)}">📁 ${esc(n)}</div>`).join('') || '<div class="bp-note">No subfolders</div>')
        + `<div class="bp-note">${r.files} files in this folder</div>`;
    }
    d.addEventListener('click', (e) => { const g = e.target.closest('[data-go]'); if (g) { e.stopPropagation(); go(g.dataset.go); } });
    go(startPath || '');
  }
  function tplSet(label) {
    const cur = (st.project.templates || []).find((x) => x.label === label) || { label: label || '', path: '' };
    folderPicker(label ? `Template folder · ${label}` : 'Add template', cur.path, cur.label, st.project.template_slots, async (newLabel, path) => {
      const list = (st.project.meta.templates || []).filter((x) => x.label !== label && x.label !== newLabel);
      list.push({ label: newLabel || label || 'Template', path });
      await update({ templates: list });
    });
  }
  async function tplClear(label) {
    await update({ templates: (st.project.meta.templates || []).filter((x) => x.label !== label) });
  }
  async function refDelete(index) {
    const refs = (st.project.meta.references || []).filter((_, i) => i !== index);
    await update({ references: refs });
  }
  function attach() {
    const input = el('input'); input.type = 'file'; input.multiple = true;
    input.onchange = async () => {
      for (const f of input.files) {
        status(`Adding ${f.name}…`);
        try {
          const b64 = await new Promise((res, rej) => { const fr = new FileReader(); fr.onload = () => res(String(fr.result).split(',')[1] || ''); fr.onerror = rej; fr.readAsDataURL(f); });
          const r = await post('/upload', { rel: st.project.rel, name: f.name, b64 });
          st.project = r.project; status(`Added ${r.saved}`);
        } catch (e) { status(`${f.name}: ${e.message}`, true); }
      }
      renderProject(); status('Files added to the project folder.');
    };
    input.click();
  }
  function scheduled() {
    modal('New scheduled task', '<p>Scheduled review tasks (name, instructions, model, daily/weekly trigger) run on Smedley and post a session in this project. They arrive with the review sessions stage.</p>', null, null);
  }
  function openFile(name, outputs = false) {
    const url = `${API}/file?rel=${encodeURIComponent(st.project.rel)}&name=${encodeURIComponent(outputs ? 'Outputs/' + name : name)}`;
    const v = el('div', 'bp-viewer');
    const lower = name.toLowerCase();
    const inline = /\.(pdf|png|jpe?g|gif|webp|txt|md|csv)$/.test(lower);
    v.innerHTML = `<header><b>${esc(name)}</b><a class="bp-btn" href="${url}" target="_blank" rel="noopener">OPEN IN NEW TAB</a>${/\.pdf$/.test(lower) ? `<button class="bp-btn" data-pr-entry="viewer" data-pr-file="${esc(name)}"${outputs ? ' data-pr-outputs="1"' : ''} aria-haspopup="menu" hidden>PURPLE RAIN ▾</button>` : ''}<button class="bp-x" data-act="close-viewer">×</button></header>`
      + (inline ? (/\.(png|jpe?g|gif|webp)$/.test(lower) ? `<img src="${url}" alt="">` : `<iframe src="${url}" title="${esc(name)}"></iframe>`)
        : `<div class="bp-dbody" style="padding:20px">This file type opens in its own app. <a class="bp-btn" href="${url}" download>DOWNLOAD</a></div>`);
    pane.append(v);
  }

  // ---------- Review System ----------
  async function reviewSystem(admitted = () => true) {
    const serial=++navigationSerial;
    st.view='loading';
    const body = shell('<a data-act="list">PROJECTS</a> / REVIEW SYSTEM');
    body.innerHTML = '<p class="bp-note">Loading…</p>';
    let s; try { s = await get('/system'); } catch (e) { body.innerHTML = `<p class="bp-status is-error">${esc(e.message)}</p>`; return; }
    if(!admitted()||serial!==navigationSerial)throw Error('project_reviews_scope_changed');
    st.view='system';
    const props = s.proposed.length ? s.proposed.map((p) => `<div class="bp-prop"><b>${esc(p.kind || 'Decisions')}</b> · <small class="bp-note">${esc(p.project || '')} ${esc(p.session || '')}</small><p>${esc(p.text || '')}</p>
      <button class="bp-btn is-primary" data-accept="${esc(p.file)}">ACCEPT</button> <button class="bp-btn" data-reject="${esc(p.file)}">REJECT</button></div>`).join('') : '<p class="bp-note">Nothing waiting.</p>';
    body.innerHTML = `<h2 class="bp-title">Review System</h2><p class="bp-desc">Knowledge learned across all project reviews — every session reads it. Rule and process changes wait here for your OK.</p>
      <h4 class="bp-note">WAITING FOR YOUR OK</h4>${props}
      <h4 class="bp-note" style="margin-top:16px">KNOWLEDGE</h4>${s.knowledge.map((k) => `<div class="bp-mem" data-sys="${esc(k.name)}"><b>${esc(k.name)}</b><small>${esc(k.summary)}</small><small>Updated ${esc(day(k.updated))}</small></div>`).join('')}`;
    pane.__system = s;
  }

  // ---------- modal helper ----------
  function modal(title, html, onSave, saveLabel, footNote = '', extraButtons = '') {
    navigationSerial++;
    closeModal();
    const m = el('div', 'bp-modal');
    m.innerHTML = `<div class="bp-dialog" role="dialog" aria-label="${esc(title)}"><header><b>${title}</b>${extraButtons}<button class="bp-x" data-act="close-modal" aria-label="Close">×</button></header>
      <div class="bp-dbody">${html}</div><footer><span class="bp-note">${esc(footNote)}</span><span class="bp-status"></span>${onSave ? `<button class="bp-btn" data-act="close-modal">CANCEL</button><button class="bp-btn is-primary" data-act="save-modal">${esc(saveLabel || 'Save').toUpperCase()}</button>` : '<button class="bp-btn" data-act="close-modal">CLOSE</button>'}</footer></div>`;
    m.__save = onSave;
    pane.append(m);
    m.querySelector('input,textarea')?.focus();
  }
  function closeModal() { pane.querySelector('.bp-modal')?.remove(); }

  // ---------- events ----------
  pane.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-act],[data-chat],[data-out],[data-open],[data-mem],[data-sys],[data-accept],[data-reject],[data-ref-edit],[data-ref-del],[data-tpl-set],[data-tpl-clear],[data-gen],[data-gen-report],[data-gen-setup]');
    if (!t) return;
    try {
      if (t.dataset.gen) {             // Rick 2026-11-25: each generator opens its own pane (report, GENERATE, dialog with LOCAL / CLAUDE)
        const kind = t.dataset.gen; const g = (st.project.generators || []).find((x) => x.kind === kind);
        const m = await import('/static/biggy-genpane.js?v=20261126.2');
        return m.openGenPane({ pane, rel: st.project.rel, kind, label: g?.label || kind, get, post, esc, setup: () => genSetup(kind, false) });
      }
      if (t.dataset.genReport) return genReport(t.dataset.genReport);
      if (t.dataset.genSetup) { closeModal(); return genSetup(t.dataset.genSetup, false); }
      if (t.dataset.open) return openFile(t.dataset.open);
      if (t.dataset.out) return openFile(t.dataset.out, true);
      if (t.dataset.mem) return memoryEntry(t.dataset.mem);
      if (t.dataset.chat) return status('Review sessions open in the next build stage.');
      if (t.dataset.refEdit != null) return refEditor(Number(t.dataset.refEdit));
      if (t.dataset.tplSet != null) return tplSet(t.dataset.tplSet);
      if (t.dataset.tplClear != null) return tplClear(t.dataset.tplClear);
      if (t.dataset.refDel != null) return refDelete(Number(t.dataset.refDel));
      if (t.dataset.sys) { const k = pane.__system.knowledge.find((x) => x.name === t.dataset.sys); return modal(`Review System · ${esc(k.name)}`, `<pre style="white-space:pre-wrap">${esc(k.text)}</pre>`, null); }
      if (t.dataset.accept || t.dataset.reject) { await post('/system/decide', { file: t.dataset.accept || t.dataset.reject, accept: !!t.dataset.accept }); return reviewSystem(); }
      switch (t.dataset.act) {
        case 'close': return close();
        case 'list': return showList();
        case 'new': return newProject();
        case 'system': return reviewSystem();
        case 'pin': return update({ pinned: !st.project.meta.pinned });
        case 'edit-head': return editHead();
        case 'instructions': return instructions();
        case 'context': return context();
        case 'memory': return memory();
        case 'mem-new': return memoryNew();
        case 'scheduled': return scheduled();
        case 'attach': return attach();
        case 'addfolder': return addFolder();
        case 'ref-add': return refEditor(null);
        case 'tpl-add': return tplSet('');
        case 'gen-setup': return genSetupPick();
        case 'create-3d': { const m = await import('/static/biggy-create3d.js?v=20261125.6'); return m.openCreate3D({ pane, rel: st.project.rel, get, post, esc }); }
        case 'close-modal': return closeModal();
        case 'close-viewer': return t.closest('.bp-viewer').remove();
        case 'save-modal': {
          const m = t.closest('.bp-modal'); const s = m.querySelector('footer .bp-status');
          t.disabled = true; s.textContent = 'Saving…'; s.classList.remove('is-error');
          try { await m.__save(m); } catch (err) { s.textContent = err.message; s.classList.add('is-error'); t.disabled = false; }
          return;
        }
      }
    } catch (err) { status(err.message, true); }
  });
  pane.addEventListener('input', (e) => {
    if (e.target.dataset.in === 'filter') { st.filter = e.target.value; const pos = e.target.selectionStart; renderList(); const i = pane.querySelector('[data-in=filter]'); i.focus(); i.setSelectionRange(pos, pos); }
  });
  pane.addEventListener('change', async (e) => {
    const k = e.target.dataset.in;
    try {
      if (k === 'sort') { st.sort = e.target.value; renderList(); }
      if (k === 'model' || k === 'effort') {
        const [provider, name] = pane.querySelector('[data-in=model]').value.split('|');
        await update({ model: { provider, name, effort: pane.querySelector('[data-in=effort]').value } });
      }
      if (k === 'mode') await update({ mode: e.target.value });
      if (k === 'library') await update({ use_library: e.target.checked });
      if (e.target.dataset.lib) await update({ libraries: [...pane.querySelectorAll('[data-lib]')].filter((x) => x.checked).map((x) => x.dataset.lib) });
    } catch (err) { status(err.message, true); }
  });
  pane.addEventListener('keydown', (e) => { if (e.key === 'Escape') { if (pane.querySelector('.c3d') && !pane.querySelector('.bp-modal')) return; if (pane.querySelector('.bp-viewer')) pane.querySelector('.bp-viewer').remove(); else if (pane.querySelector('.bp-modal')) closeModal(); } });

  function inspectNavigation() {
    const visible=!pane.hidden && pane.isConnected && pane.offsetWidth>0;
    const dialog=pane.querySelector('.bp-modal .bp-dialog');
    const label=dialog?.getAttribute('aria-label');
    const modal=pane.querySelector('.bp-modal');
    const view=dialog ? (!modal.__save && ['Context','Memory'].includes(label) ? label.toLowerCase() : 'editor') : st.view;
    const ready=visible && !pane.querySelector('.bp-status.is-error') &&
      (view==='list' ? !!pane.querySelector('.bp-grid') : view==='system' ? pane.querySelector('.bp-title')?.textContent==='Review System'
        : ['project','context','memory'].includes(view) && !!pane.querySelector('.bp-proj') && st.project?.setup===true);
    const pane_ready=visible && !pane.querySelector('.bp-body > .bp-status.is-error') &&
      (st.view==='list' ? !!pane.querySelector('.bp-grid') : st.view==='system' ? pane.querySelector('.bp-title')?.textContent==='Review System'
        : st.view==='project' && !!pane.querySelector('.bp-proj') && st.project?.setup===true);
    return {view,project_rel:['project','context','memory'].includes(view)?st.project?.rel||'':'',ready,pane_ready};
  }
  async function navigate(request, admitted) {
    const current=inspectNavigation();
    if(!admitted() || pane.hidden || !pane.isConnected)throw Error('project_reviews_not_open');
    if(!['list','system','project','context','memory'].includes(request.view))throw Error('project_reviews_view_invalid');
    if(current.ready && current.view===request.view && current.project_rel===request.project_rel)return current;
    if(pane.querySelector('.bp-modal,.bp-viewer,.c3d,[aria-busy="true"],button:disabled')
       || [...pane.querySelectorAll('textarea')].some(n=>n.value.trim()))throw Error('project_reviews_editor_preserved');
    if(request.view==='list')await showList(admitted);
    else if(request.view==='system')await reviewSystem(admitted);
    else {
      if(st.project?.rel!==request.project_rel || st.view!=='project' || !current.ready)await openProject(request.project_rel,admitted);
      if(!admitted())throw Error('project_reviews_scope_changed');
      if(!inspectNavigation().ready)throw Error('project_reviews_not_ready');
      if(request.view==='context')context();
      if(request.view==='memory')await memory();
    }
    if(!admitted())throw Error('project_reviews_scope_changed');
    const observed=inspectNavigation();
    if(!observed.ready||observed.view!==request.view||observed.project_rel!==request.project_rel)throw Error('project_reviews_not_ready');
    return observed;
  }
  function open(rel) { pane.hidden = false; return rel ? openProject(rel) : (st.project ? openProject(st.project.rel) : showList()); }
  function close() { navigationSerial++; pane.hidden = true; closeModal(); }
  return { open, close, pane, openProject, navigate, inspectNavigation };
}

let instance = null;
export function openProjectReviews(rel) {
  if (!instance) instance = createProjectReviews();
  window.BiggyProjects = instance;
  return instance.open(rel);
}
window.addEventListener('biggy:projects-open', (e) => openProjectReviews(e?.detail?.rel));

// Finite read-only navigation; intentionally does not expose update/approval handlers.
export async function navigateProjectReviews(request, admitted) {
  if(!instance)throw Error('project_reviews_not_open');
  return instance.navigate(request,admitted);
}
