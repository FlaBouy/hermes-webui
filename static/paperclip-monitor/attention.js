import { PAPERCLIP_DECISION_SETTLED, PAPERCLIP_ISSUE_REQUEST } from './workspace.js?v=20261109-attention-nav-1';

const PATH = '/paperclip/api/biggy-attention-notifications';
const SCHEMA = 'biggy.paperclip.owner-actions.v1';
const DIGEST = /^[0-9a-f]{64}$/;
const ISSUE = /^BIGGY-[1-9][0-9]{0,9}$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;
const KIND = Object.freeze({ decision: 'Your decision is needed' });
const LIMIT = 40;
const READ_LIMIT = 256;

function validItem(item) {
  return item && typeof item.id === 'string' && DIGEST.test(item.id) && Object.hasOwn(KIND, item.kind) &&
    typeof item.identifier === 'string' && ISSUE.test(item.identifier) &&
    typeof item.taskId === 'string' && UUID.test(item.taskId) &&
    typeof item.title === 'string' && Array.from(item.title).length <= 200 &&
    Number.isFinite(Date.parse(item.occurredAt)) && item.href === '/paperclip/BIGGY/issues/' + item.identifier;
}

function element(doc, tag, text, className) {
  const node = doc.createElement(tag);
  if (text) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function createPaperclipAttention({
  doc = document, win = window, profile, rail,
  fetcher = (...args) => win.fetch(...args), storage,
  interval = 20000, timeout = 6500,
} = {}) {
  if (!storage) try { storage = win.localStorage; } catch {}
  const details = element(doc, 'details', '', 'paperclip-attention');
  details.id = 'biggyPaperclipAttention';
  const summary = element(doc, 'summary', '', 'biggy-fleet-machine');
  const dot = element(doc, 'span', '', 'biggy-fleet-state');
  dot.setAttribute('aria-hidden', 'true');
  summary.append(dot, element(doc, 'span', 'Paperclip'));
  const badge = element(doc, 'span', '', 'paperclip-attention-count');
  badge.setAttribute('aria-hidden', 'true');
  summary.append(badge);
  const panel = element(doc, 'div', '', 'biggy-vision-menu paperclip-attention-panel');
  panel.setAttribute('aria-label', 'Paperclip notifications');
  const heading = element(doc, 'h2', 'Paperclip decisions');
  const status = element(doc, 'p', '', 'paperclip-attention-status');
  status.setAttribute('role', 'status');
  const navigationError = element(doc, 'p', '', 'paperclip-attention-status');
  navigationError.setAttribute('role', 'alert');
  navigationError.hidden = true;
  const list = element(doc, 'ul', '', 'paperclip-attention-items');
  const announcement = element(doc, 'span', '', 'paperclip-attention-announcement');
  announcement.setAttribute('aria-live', 'polite');
  announcement.setAttribute('aria-atomic', 'true');
  // pc-rail01: the popup is two links, Home and Task history. Heading and status stay as detached nodes (render() still
  // writes to them); pending decision rows and the pane-unavailable error appear under the links only when they exist.
  const home = element(doc, 'button', 'Home', 'biggy-vision-menu-item');
  home.type = 'button';
  home.addEventListener('click', () => openInPane({ mode: 'home' }));
  const history = element(doc, 'button', 'Task history', 'biggy-vision-menu-item');
  history.type = 'button';
  history.addEventListener('click', () => openInPane({ mode: 'history' }));
  panel.append(home, history, navigationError, list);
  details.append(summary, panel, announcement);

  let account = null, snapshot = null, read = new Set(), seen = new Set();
  let generation = 0, request = null, timer = null, active = false, disposed = false, connection = 'loading';
  let renderedItems = null, toastObserver = null;
  const pendingToast = new Map();
  const readKey = () => SCHEMA + '.read.' + account;

  function loadRead() {
    try {
      const values = JSON.parse(storage?.getItem(readKey()) || '[]');
      return new Set(Array.isArray(values) ? values.filter(id => DIGEST.test(id)).slice(-READ_LIMIT) : []);
    } catch { return new Set(); }
  }

  function changeAccount(next) {
    if (next === account) return;
    account = next;
    snapshot = null;
    seen = new Set();
    pendingToast.clear();
    stopWatchingToast();
    announcement.textContent = '';
    navigationError.hidden = true;
    read = next ? loadRead() : new Set();
    renderedItems = null;
  }

  function acknowledge(id) {
    if (!account || connection !== 'live' || !snapshot?.items.some(item => item.id === id)) return;
    read = new Set([...loadRead(), ...read, id]);
    pendingToast.delete(id);
    if (read.size > READ_LIMIT) read = new Set([...read].slice(-READ_LIMIT));
    try { storage?.setItem(readKey(), JSON.stringify([...read])); } catch {}
    renderedItems = null;
    render(true);
    const next = list.querySelector('button') || summary;
    next.focus({ preventScroll: true });
  }

  function openInPane(selection) {
    if (!active || !eligible()) return;
    const handled = !doc.dispatchEvent(new win.CustomEvent(PAPERCLIP_ISSUE_REQUEST, {
      cancelable: true, detail: { ...selection, returnFocus: summary },
    }));
    navigationError.hidden = handled;
    if (handled) details.open = false;
    else navigationError.textContent = 'The Paperclip pane is unavailable. Try again after Biggy finishes loading.';
  }

  function render(force = false) {
    const current = connection === 'live' ? snapshot : null;
    const pending = current?.items.length || 0;
    const unread = current?.items.filter(item => !read.has(item.id)).length || 0;
    const countText = String(pending) + (current?.limited ? '+' : '');
    const visibleCount = current ? '(' + countText + ')' : '';
    if (badge.textContent !== visibleCount) badge.textContent = visibleCount;
    summary.classList.toggle('is-online', connection === 'live' && !pending);
    summary.classList.toggle('is-busy', connection === 'live' && pending > 0);
    summary.classList.remove('is-offline');
    details.dataset.connection = connection;
    details.dataset.unread = String(unread > 0);
    const label = connection === 'live' ? 'Paperclip, ' + countText + (pending===1 && !current.limited ? ' decision pending, ' : ' decisions pending, ') + unread + ' unread' :
      connection === 'stale' ? 'Paperclip decisions unavailable' :
      connection === 'unavailable' ? 'Paperclip decisions unavailable for this account' : 'Paperclip decisions loading';
    summary.setAttribute('aria-label', label);
    summary.title = label;
    const statusText = current ? (current.limited ? 'Showing a bounded set of pending owner decisions.' : 'Only work that needs your decision appears here.') :
      connection === 'stale' ? 'Paperclip could not confirm your pending decisions.' :
      connection === 'unavailable' ? 'Sign in through an existing Biggy owner account to see Paperclip decisions.' :
      'Checking Paperclip decisions…';
    if (status.textContent !== statusText) status.textContent = statusText;

    const renderKey = current ? JSON.stringify(current.items.map(item =>
      [item.id, item.title, read.has(item.id)])) : '';
    if (renderKey === renderedItems) return;
    // A background poll must not detach the row the operator is using.
    if (!force && current && renderedItems !== null && list.contains(doc.activeElement)) return;
    renderedItems = renderKey;
    const nodes = [];
    for (const item of current?.items || []) {
      const row = element(doc, 'li', '', 'paperclip-attention-item');
      row.dataset.alert = item.id;
      const unread = !read.has(item.id);
      row.dataset.unread = String(unread);
      const body = element(doc, 'div');
      const metadata = element(doc, 'span', KIND[item.kind] + (unread ? ' · Unread' : ''),
        'paperclip-attention-kind');
      const link = element(doc, 'button', item.identifier + ' · ' + item.title, 'biggy-vision-menu-item');
      link.type = 'button';
      link.title = 'Open the exact issue in Biggy’s Paperclip pane';
      link.addEventListener('click', () => {
        if (!active || !eligible() || connection !== 'live' ||
            !snapshot?.items.some(current => current.id === item.id && current.href === item.href)) return;
        openInPane({ taskId: item.taskId, identifier: item.identifier });
      });
      body.append(metadata, link);
      row.append(body);
      if (unread) {
        const mark = element(doc, 'button', 'Mark read', 'biggy-settings-session-control');
        mark.type = 'button';
        mark.setAttribute('aria-label', 'Mark ' + item.identifier + ' notification read');
        mark.addEventListener('click', () => acknowledge(item.id));
        row.append(mark);
      }
      nodes.push(row);
    }
    list.replaceChildren(...nodes);
  }

  function stopWatchingToast() {
    toastObserver?.disconnect();
    toastObserver = null;
  }

  function alertText(items) {
    return items.length === 1 ? 'Paperclip: ' + KIND[items[0].kind] + ' for ' + items[0].identifier :
      items.length + ' new Paperclip attention items';
  }

  function notifyWhenQuiet() {
    stopWatchingToast();
    if (!active || !eligible() || doc.hidden || connection !== 'live' || !pendingToast.size) return;
    const sharedToast = doc.getElementById('toast');
    if (!sharedToast || typeof win.showToast !== 'function') return;
    if (sharedToast.classList.contains('show')) {
      toastObserver = new win.MutationObserver(notifyWhenQuiet);
      toastObserver.observe(sharedToast, { attributes: true, attributeFilter: ['class'] });
      return;
    }
    const items = [...pendingToast.values()];
    pendingToast.clear();
    win.showToast(alertText(items), 4500, 'info');
  }

  function remember(value) {
    const firstForAccount = account !== value.accountScope || !snapshot;
    changeAccount(value.accountScope);
    const items = [...new Map(value.items.filter(validItem).map(item => [item.id, item])).values()];
    const fresh = items.filter(item => !seen.has(item.id) && !read.has(item.id));
    snapshot = { ...value, items };
    for (const item of items) seen.add(item.id);
    seen = new Set([...seen].slice(-READ_LIMIT));
    connection = 'live';
    const liveIds = new Set(items.map(item => item.id));
    for (const id of pendingToast.keys()) if (!liveIds.has(id) || read.has(id)) pendingToast.delete(id);
    if (!firstForAccount && fresh.length) {
      announcement.textContent = alertText(fresh);
      for (const item of fresh) pendingToast.set(item.id, item);
    }
    notifyWhenQuiet();
  }

  function eligible() { return !disposed && profile() === 'biggy' && Boolean(rail()); }

  function clearTimer() { if (timer !== null) win.clearTimeout(timer); timer = null; }

  function pause() {
    clearTimer();
    generation++;
    request?.abort();
    request = null;
    stopWatchingToast();
  }

  function schedule() {
    clearTimer();
    if (active && !doc.hidden) timer = win.setTimeout(() => { timer = null; void refresh(); }, interval);
  }

  async function refresh() {
    if (!active || !eligible() || doc.hidden || request) return;
    clearTimer();
    const serial = generation;
    const controller = new win.AbortController();
    request = controller;
    let deadline;
    try {
      const call = async () => {
        const res = await fetcher(PATH, {
          method: 'GET', credentials: 'same-origin', cache: 'no-store', signal: controller.signal,
          headers: { Accept: 'application/json' },
        });
        const forbidden = res.redirected || [401, 403].includes(res.status);
        if (forbidden) return { forbidden };
        return { res, value: await res.json() };
      };
      const { res, value, forbidden } = await Promise.race([call(), new Promise((_, reject) => {
        deadline = win.setTimeout(() => {
          controller.abort();
          reject(new Error('Paperclip attention timeout'));
        }, timeout);
      })]);
      if (serial !== generation || !eligible()) return;
      if (forbidden) {
        changeAccount(null);
        connection = 'unavailable';
        details.open = false;
      } else if (value?.schema !== SCHEMA || (typeof value.accountScope !== 'string' || !DIGEST.test(value.accountScope))) {
        throw new Error('Paperclip attention identity unavailable');
      } else if (res.status === 503) {
        changeAccount(value.accountScope);
        connection = 'stale';
      } else if (!res.ok || !Array.isArray(value.items) || value.items.length > LIMIT ||
                 !value.items.every(validItem) || !Number.isFinite(Date.parse(value.observedAt))) {
        throw new Error('Invalid Paperclip attention response');
      } else {
        remember(value);
      }
    } catch {
      if (serial !== generation || !eligible()) return;
      connection = 'stale';
    } finally {
      win.clearTimeout(deadline);
      if (serial === generation) {
        request = null;
        if (eligible()) {
          if (connection !== 'live') stopWatchingToast();
          render();
        }
        schedule();
      }
    }
  }

  function sync() {
    const on = eligible();
    if (!on) {
      if (active) {
        active = false;
        pause();
        changeAccount(null);
        connection = 'loading';
        details.open = false;
      }
      details.remove();
      return;
    }
    if (details.parentNode !== rail()) rail().append(details);
    if (active) return;
    active = true;
    render();
    if (!doc.hidden) void refresh();
  }

  function visibility() {
    if (doc.hidden) pause();
    else { sync(); void refresh(); }
  }

  function storageChanged(event) {
    if (!account || event.key !== readKey()) return;
    read = loadRead();
    for (const id of pendingToast.keys()) if (read.has(id)) pendingToast.delete(id);
    render();
    notifyWhenQuiet();
  }

  function closeOnEscape(event) {
    if (event.key !== 'Escape' || !details.open) return;
    event.stopPropagation();
    details.open = false;
    summary.focus({ preventScroll: true });
  }

  function hiddenPage() {
    pause();
    changeAccount(null);
    connection = 'loading';
    details.open = false;
    render();
  }
  function online() { sync(); void refresh(); }
  function offline() {
    if (!active) return;
    pause();
    connection = 'stale';
    render();
  }

  details.addEventListener('keydown', closeOnEscape);
  list.addEventListener('focusout', () => win.requestAnimationFrame(() => { if (!disposed) render(); }));
  doc.addEventListener('visibilitychange', visibility);
  doc.addEventListener(PAPERCLIP_DECISION_SETTLED, online);
  win.addEventListener('storage', storageChanged);
  win.addEventListener('online', online);
  win.addEventListener('offline', offline);
  win.addEventListener('pageshow', online);
  win.addEventListener('pagehide', hiddenPage);
  sync();
  return { sync, refresh, dispose() {
    disposed = true;
    sync();
    doc.removeEventListener('visibilitychange', visibility);
    doc.removeEventListener(PAPERCLIP_DECISION_SETTLED, online);
    win.removeEventListener('storage', storageChanged);
    win.removeEventListener('online', online);
    win.removeEventListener('offline', offline);
    win.removeEventListener('pageshow', online);
    win.removeEventListener('pagehide', hiddenPage);
  } };
}

const app = createPaperclipAttention({
  profile: () => typeof S === 'undefined' ? '' : String(S.activeProfile || S.session?.profile || ''),
  // Rick: Paperclip lives in GUI Settings; do not mount its top-rail dropdown.
  rail: () => null,
});
let queued = false;
new MutationObserver(() => {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => { queued = false; app.sync(); });
}).observe(document.body, { childList: true, subtree: true });
