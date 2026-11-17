// Rolodex: Google Contacts, read-only, shown below Today's calendar in the Office Planner.
const $ = id => document.getElementById(id);
const el = (tag, text = '', cls = '') => { const n = document.createElement(tag); if (text) n.textContent = text; if (cls) n.className = cls; return n; };
const csrf = () => window.parent.__HERMES_CONFIG__?.csrfToken || window.__HERMES_CONFIG__?.csrfToken || '';
let serial = 0;

async function get(path) {
  const r = await fetch(path, {cache: 'no-store', signal: AbortSignal.timeout(30000)});
  const d = await r.json(); if (!r.ok) throw Error(d.error || 'Rolodex is unavailable.');
  return d;
}
function card(person) {
  const box = el('div', '', 'rolodex-card'); box.style.cssText = 'padding:8px 0;border-top:1px solid #8884';
  box.append(el('strong', person.name));
  if (person.org && person.org !== person.name) box.append(el('small', ' · ' + person.org));
  for (const p of person.phones || []) {
    const line = el('div'); const a = el('a', p.number); a.href = 'tel:' + p.number.replace(/[^\d+]/g, '');
    line.append(a); if (p.label) line.append(el('small', ' ' + p.label)); box.append(line);
  }
  for (const e of person.emails || []) { const line = el('div'); const a = el('a', e); a.href = 'mailto:' + e; line.append(a); box.append(line); }
  return box;
}
// One Google sign-in covers Mail, Calendar, Contacts and YouTube. Always reachable, not only when something is broken.
function connect(out, detail, quiet = false) {
  const box = quiet ? el('details') : el('div');
  if (quiet) box.append(el('summary', 'Google sign-in · Mail, Calendar, Contacts, YouTube')); else out.replaceChildren(el('p', detail));
  const begin = el('button', quiet ? 'Reconnect Google' : 'Allow Google Contacts'); begin.type = 'button';
  const paste = el('input'); paste.placeholder = 'After approving, paste the address from that browser tab here'; paste.maxLength = 4096; paste.hidden = true; paste.style.width = '100%';
  const finish = el('button', 'Finish'); finish.type = 'button'; finish.hidden = true;
  const note = el('small');
  begin.onclick = async () => {
    begin.disabled = true;
    try {
      const d = await get('/api/biggy/pa/google/reconnect');
      window.open(d.auth_url, '_blank', 'noopener');
      note.textContent = 'Approve in the Google tab (leave every box ticked). The tab then shows an address that will not load; copy that whole address and paste it here.';
      paste.hidden = finish.hidden = false;
    } catch (e) { note.textContent = e.message; } finally { begin.disabled = false; }
  };
  finish.onclick = async () => {
    const code = paste.value.trim(); if (!code) { note.textContent = 'Paste the address first.'; return; }
    finish.disabled = true;
    try {
      const r = await fetch('/api/biggy/pa/google/reconnect/complete', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Hermes-CSRF-Token': csrf()}, body: JSON.stringify({code})});
      const d = await r.json(); if (!r.ok) throw Error(d.error || 'Google did not accept that. Start again.');
      const on = Object.entries(d.services || {}).filter(([, ok]) => ok).map(([name]) => name);
      window.__rolodexSignInNote = on.length ? 'Google connected: ' + on.join(', ') + (d.youtube === 'connected' ? '' : ' (YouTube: ' + (d.youtube || 'not connected') + ')') + '.' : '';
      find(true);
    } catch (e) { note.textContent = e.message; } finally { finish.disabled = false; }
  };
  box.append(begin, paste, finish, note); out.append(box);
}
async function find(refresh = false) {
  const out = $('rolodex-results'), q = $('rolodex-query').value.trim(), mine = ++serial;
  out.textContent = 'Looking…';
  try {
    const d = await get('/api/biggy/pa/planner?' + new URLSearchParams(refresh ? {rolodex: q, rolodex_refresh: '1'} : {rolodex: q}));
    if (mine !== serial) return;
    if (!d.connected) { d.reason === 'needs_permission' || d.reason === 'reconnect' ? connect(out, d.detail) : (out.replaceChildren(el('p', d.detail)), connect(out, '', true)); return; }
    out.replaceChildren();
    if (window.__rolodexSignInNote) { out.append(el('small', window.__rolodexSignInNote)); window.__rolodexSignInNote = ''; }
    if (!q) { out.append(el('p', `${d.total} contacts from Google Contacts. Type a name to find one.`)); connect(out, '', true); return; }
    if (!d.matches.length) out.append(el('p', `No contact named “${q}”.`));
    for (const p of d.matches) out.append(card(p));
    if (d.count > d.matches.length) out.append(el('small', `Showing ${d.matches.length} of ${d.count}. Add more of the name to narrow it.`));
    if (d.near.length) { out.append(el('p', d.matches.length ? 'Similar names:' : 'Did you mean:')); for (const p of d.near) out.append(card(p)); }
    connect(out, '', true);
  } catch (e) { if (mine === serial) out.textContent = e.message; }
}
if ($('rolodex')) {
  $('rolodex-form').onsubmit = event => { event.preventDefault(); find(); };
  $('rolodex-refresh').onclick = () => find(true);
  find();
}
