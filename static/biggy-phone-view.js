/* Biggy phone view: opens, refreshes and closes the visual phone when Biggy uses his phone tools.
   Polls the small view-state endpoint only while a Biggy turn is running (and a few seconds after). */
(function () {
  'use strict';
  if (window.BiggyPhoneView) return;
  const MODULE = '/static/office-planner/phone-screen.js?v=phone-dock-20261112';
  const STATE = '/api/biggy/pa/phone-device?view=1';
  let seq = null, rev = null, audioSeq = null, polling = false, tail = 0;
  const busy = () => { try { return typeof S !== 'undefined' && !!(S && S.busy); } catch (_) { return false; } };
  const box = () => document.getElementById('argus-phone-screen');
  function phoneName(id) {
    try {
      const exact = localStorage.getItem('argus.phone-name.' + id);
      if (exact) return exact;
      // Same phone under its other name (USB serial vs Wi-Fi address): use the one saved name if there is exactly one.
      const saved = Object.keys(localStorage).filter(k => k.startsWith('argus.phone-name.'));
      return saved.length === 1 ? localStorage.getItem(saved[0]) : 'Phone';
    } catch (_) { return 'Phone'; }
  }
  async function open(device) {
    // Rick 2026-11-21: when Biggy takes the phone, the Phantom pane (live mirror) opens instead of the old dock.
    if (typeof window.openPhantomPane === 'function') { window.openPhantomPane('activity'); return; }
    const module = await import(MODULE);
    module.openPhoneScreen(device, phoneName(device));
  }
  // ---- Audio pane (top rail): open a view, load a video, or bring up a show in the Library
  const wait = (test, ms = 8000) => new Promise((resolve, reject) => {
    const started = Date.now();
    (function tick() { let v = null; try { v = test(); } catch (_) {} if (v) resolve(v); else if (Date.now() - started > ms) reject(Error('Audio pane did not respond.')); else setTimeout(tick, 120); })();
  });
  async function audio(command) {
    if (!command || typeof command.view !== 'string') return;
    const dialog = () => document.getElementById('biggyMediaDialog');
    if (command.view === 'close') { dialog()?.querySelector('.biggy-vision-close-surface')?.click(); return; }
    if (!dialog()) document.getElementById('biggyMedia')?.click();
    const pane = await wait(dialog);
    const tab = pane.querySelector(`button[data-audio-view="${CSS.escape(command.view)}"]`);
    if (!tab) throw Error('Audio view not found.');
    if (tab.getAttribute('aria-pressed') !== 'true') tab.click();
    const frame = pane.querySelector('iframe');
    if (command.view === 'youtube' && /^[A-Za-z0-9_-]{11}$/.test(command.video_id || '')) {
      const doc = await wait(() => frame.contentDocument?.getElementById('youtube-form') && frame.contentDocument);
      doc.getElementById('youtube-url').value = 'https://www.youtube.com/watch?v=' + command.video_id;
      doc.getElementById('youtube-form').requestSubmit();
    } else if (command.view === 'library' && /^[A-Za-z0-9_-]{1,64}$/.test(command.album_id || '')) {
      const win = await wait(() => frame.contentWindow?.location.pathname.startsWith('/biggy-music/') && frame.contentDocument?.readyState === 'complete' && frame.contentWindow);
      win.location.hash = '#/album/' + command.album_id + '/show';
    }
  }
  async function poll() {
    if (polling) return;
    polling = true;
    try {
      const response = await fetch(STATE, {cache: 'no-store', signal: AbortSignal.timeout(4000)});
      if (!response.ok) return;
      const state = await response.json();
      if (typeof state.seq !== 'number') return;
      const first = seq === null;
      const seqChanged = !first && state.seq !== seq, revChanged = !first && state.rev !== rev;
      seq = state.seq; rev = state.rev;
      const audioChanged = !first && state.audio && state.audio.seq !== audioSeq;
      if (state.audio && typeof state.audio.seq === 'number') audioSeq = state.audio.seq;
      if (first) return;                      // never replay an old request on page load
      if (audioChanged) audio(state.audio.command).catch(() => {});
      if (seqChanged && state.open && state.device) {
        if (box()) box().dispatchEvent(new Event('phone-refresh')); else await open(state.device);
      } else if (seqChanged && !state.open) {
        box()?.dispatchEvent(new Event('phone-close'));
      } else if (revChanged) {
        box()?.dispatchEvent(new Event('phone-refresh'));
      }
    } catch (_) { /* quiet: the next tick tries again */ }
    finally { polling = false; }
  }
  setInterval(() => {
    if (busy()) tail = 4;
    if (busy() || tail-- > 0) poll();
  }, 1500);
  poll();
  window.addEventListener('biggy:clean-home', () => box()?.dispatchEvent(new Event('phone-close')));
  window.BiggyPhoneView = {poll, open, audio, state: () => ({seq, rev, audioSeq})};
})();
