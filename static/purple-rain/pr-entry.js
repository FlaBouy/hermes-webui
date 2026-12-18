// Purple Rain entry points (Rick 2026-12-17).
// 1. Tools > PROJECTS > PURPLE RAIN button (toolsButton).
// 2. "PURPLE RAIN ▾" menus on the Project Review pane: project header, PDF rows in Context, PDF outputs, the file viewer (attachProjectReviews).
// Both call the same window.PurpleRain.open() — one module, one store, one set of permissions.
// Every control stays hidden until the Purple Rain service answers, so nothing shown is a dead button.

const MAIN = '/static/purple-rain/purple-rain.js?v=c3447bbc9da3';
const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
let ready = null;
export function available() {
  if (!ready) ready = fetch('/api/purple-rain/status', { credentials: 'same-origin', cache: 'no-store' }).then((r) => r.ok).catch(() => false);
  return ready;
}
async function main() { return (await import(MAIN)).default; }

const CSS = `
[data-purple-rain-tools][hidden],[data-pr-entry][hidden]{display:none!important}
.pr-entry-menu{position:fixed;z-index:2147482900;min-width:250px;background:#0c1520;border:1px solid #7c5cff;border-radius:4px;box-shadow:0 12px 30px rgba(0,0,0,.6);padding:4px 0;font:12px system-ui,-apple-system,Segoe UI,sans-serif;color:#dfe8f2}
.pr-entry-menu .h{padding:5px 12px 3px;font:800 9px ui-monospace,monospace;letter-spacing:.1em;color:#b39dff}
.pr-entry-menu button{display:block;width:100%;text-align:left;border:0;background:transparent;color:inherit;padding:6px 12px;font:inherit;cursor:pointer}
.pr-entry-menu button:hover:not(:disabled),.pr-entry-menu button:focus-visible{background:#26204a;outline:0}
.pr-entry-menu button:disabled{color:#6b7684;cursor:not-allowed}
.pr-entry-menu small{display:block;color:#8a96a6;font-size:10px}
[data-pr-entry]{border-color:rgba(124,92,255,.65)!important;color:#c9b6ff!important}`;
function style() { if (!document.getElementById('prEntryCss')) { const s = document.createElement('style'); s.id = 'prEntryCss'; s.textContent = CSS; document.head.append(s); } }

// ---------------------------------------------------------------- menu
let menuEl = null;
function closeMenu() { menuEl?.remove(); menuEl = null; document.removeEventListener('pointerdown', outside, true); document.removeEventListener('keydown', keys, true); }
function outside(e) { if (menuEl && !menuEl.contains(e.target)) closeMenu(); }
function keys(e) {
  if (!menuEl) return;
  const items = [...menuEl.querySelectorAll('button:not(:disabled)')]; const k = items.indexOf(document.activeElement);
  if (e.key === 'Escape') { e.preventDefault(); e.stopPropagation(); const f = menuEl.__focus; closeMenu(); f?.focus(); }
  else if (e.key === 'ArrowDown') { e.preventDefault(); items[(k + 1) % items.length]?.focus(); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); items[(k - 1 + items.length) % items.length]?.focus(); }
}
function showMenu(anchor, title, items) {
  closeMenu(); style();
  const m = document.createElement('div'); m.className = 'pr-entry-menu'; m.setAttribute('role', 'menu'); m.setAttribute('aria-label', 'Purple Rain');
  m.innerHTML = `<div class="h">${esc(title)}</div>` + items.map((it, k) => `<button role="menuitem" data-k="${k}"${it.disabled ? ` disabled title="${esc(it.disabled)}"` : ''}>${esc(it.label)}${it.disabled ? `<small>${esc(it.disabled)}</small>` : it.hint ? `<small>${esc(it.hint)}</small>` : ''}</button>`).join('');
  document.body.append(m);
  const r = anchor.getBoundingClientRect(); const w = 260;
  m.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.right - w)) + 'px';
  m.style.top = Math.min(innerHeight - m.offsetHeight - 8, r.bottom + 4) + 'px';
  m.__focus = anchor;
  m.addEventListener('click', (e) => { const b = e.target.closest('button[data-k]'); if (!b || b.disabled) return; const it = items[+b.dataset.k]; closeMenu(); it.run(); });
  menuEl = m;
  setTimeout(() => { document.addEventListener('pointerdown', outside, true); document.addEventListener('keydown', keys, true); m.querySelector('button:not(:disabled)')?.focus(); }, 0);
}

async function launch(ctx, anchor, label) {
  try {
    const PR = await main();
    await PR.open({ ...ctx, origin: { label, focus: anchor } });
  } catch (e) {
    console.warn('[purple rain] open failed', e);
    const t = document.createElement('div'); t.setAttribute('role', 'alert');
    t.style.cssText = 'position:fixed;z-index:2147483300;left:50%;bottom:34px;transform:translateX(-50%);padding:7px 14px;border-radius:5px;background:#3d1518;border:1px solid #ff6b6b;color:#fff;font:11px ui-monospace,monospace';
    t.textContent = `Purple Rain could not open: ${e.message || e}`; document.body.append(t); setTimeout(() => t.remove(), 6000);
  }
}

// ---------------------------------------------------------------- 1. Tools > PROJECTS button
export function toolsButton(group, make) {
  if (!group || group.querySelector('[data-purple-rain-tools]')) return null;
  const b = make();
  b.dataset.purpleRainTools = '1'; b.hidden = true;
  b.title = 'Purple Rain — drawing review, markup, measurement and revision compare';
  b.innerHTML = '<span class="biggy-fleet-state" aria-hidden="true"></span><span>PURPLE RAIN</span>';
  b.addEventListener('click', () => launch({ mode: 'open' }, b, 'Tools'));
  group.append(b);
  available().then((ok) => { b.hidden = !ok; });
  return b;
}

// ---------------------------------------------------------------- 2. Project Review pane menus
let attached = new WeakSet();
export function attachProjectReviews(pane, getState) {
  if (!pane || attached.has(pane)) return;
  attached.add(pane); style();
  window.BiggyProjectReviewContext = () => {
    const st = getState(); const p = st?.project;
    if (pane.hidden || !p || st.view !== 'project') return null;
    return { rel: p.rel, title: p.meta?.title || p.rel };
  };
  const reveal = () => available().then((ok) => { if (ok) pane.querySelectorAll('[data-pr-entry][hidden]').forEach((b) => { b.hidden = false; }); });
  new MutationObserver(reveal).observe(pane, { childList: true, subtree: true });
  reveal();
  pane.addEventListener('click', (e) => {
    const b = e.target.closest('[data-pr-entry]'); if (!b) return;
    e.preventDefault(); e.stopPropagation();          // the row behind the button keeps its own click
    const st = getState(); const p = st?.project; if (!p) return;
    const rel = p.rel, title = p.meta?.title || rel;
    const pdfs = [...(p.context || []).filter((f) => /\.pdf$/i.test(f.name)).map((f) => f.name), ...(p.outputs || []).filter((f) => /\.pdf$/i.test(f.name)).map((f) => 'Outputs/' + f.name)];
    const file = b.dataset.prFile ? (b.dataset.prOutputs ? 'Outputs/' + b.dataset.prFile : b.dataset.prFile) : null;
    const noPdf = pdfs.length ? null : 'This project has no PDF drawings yet';
    const go = (mode) => () => launch({ project: rel, file, mode }, b, 'Project Reviews');
    const items = file ? [
      { label: 'Open in Purple Rain', hint: file, run: go('open') },
      { label: 'Review / Markup', hint: 'Cloud, text, callout tools ready', run: go('markup') },
      { label: 'Measure', hint: 'Calibrate first if the sheet is not calibrated', run: go('measure') },
      { label: 'Compare Revisions', hint: 'Pick the baseline in the Compare panel', run: go('compare') },
      { label: 'Review Issues', hint: `Issues for ${title}`, run: go('issues') },
    ] : [
      { label: 'Open in Purple Rain', hint: noPdf ? 'Open a PDF from disk inside Purple Rain' : `${pdfs.length} PDF drawing(s) — you choose which`, run: go('open') },
      { label: 'Review / Markup', disabled: noPdf, hint: 'Choose a drawing, markup tools ready', run: go('markup') },
      { label: 'Measure', disabled: noPdf, hint: 'Choose a drawing, then calibrate', run: go('measure') },
      { label: 'Compare Revisions', disabled: noPdf, hint: 'Choose the newer drawing, then its baseline', run: go('compare') },
      { label: 'Review Issues', hint: `Issues for ${title}`, run: go('issues') },
    ];
    showMenu(b, `PURPLE RAIN · ${title}`, items);
  }, true);
}
style();   // the [hidden] rule must exist before any entry button is created (GUI button classes set display)
