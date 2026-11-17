/* Latest interaction timings; display-only, no requests or session ownership. */
(() => {
  'use strict';
  const OVERLAY_KEY = 'biggy:round-trip-overlay:v1';
  const rows = new Map();
  let selected = '', serial = 0, pedalPhase = '';
  const readOverlayVisible = () => {
    try {
      const stored = localStorage.getItem(OVERLAY_KEY);
      return stored === null ? true : stored !== '0';
    } catch (_) { return true; }
  };
  let overlayVisible = readOverlayVisible();
  const ms = value => Number.isFinite(value) ? (value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`) : '—';
  const model = value => String(value === 'deterministic' ? 'rules (no model)' : value || 'not reported').replace(/^qwen\//, '').replace(/^openai\//, '');
  const box = document.createElement('aside');
  box.id = 'biggyCoreMonitor';
  box.setAttribute('aria-label', 'Biggy round trip monitor');
  box.style.cssText = 'position:fixed;top:8px;left:8px;width:360px;max-width:calc(100vw - 16px);box-sizing:border-box;padding:6px 9px;border:1px solid #415864;border-radius:4px;background:rgba(7,15,21,.94);color:#a4c3d1;font:10px/1.5 ui-monospace,monospace;z-index:40;pointer-events:none;overflow-wrap:anywhere';
  const line1 = document.createElement('div'), line2 = document.createElement('div'), line3 = document.createElement('div');
  const line4 = document.createElement('div'), line5 = document.createElement('div'), line6 = document.createElement('div');
  box.append(line1, line2, line3, line4, line5, line6);
  document.body.appendChild(box);
  const current = row => rows.get(row.sid) === row;
  const releaseOverlaySpace = () => {
    ['biggyArgusConversationLane', 'biggyArgusRagOverview'].forEach(id => {
      const panel = document.getElementById(id);
      if (panel?.style?.removeProperty) panel.style.removeProperty('top');
    });
  };

  function paint() {
    if (overlayVisible) box.hidden = false;
    const rail = document.getElementById('biggyTopRailGroup');
    const lane = document.getElementById('biggyArgusConversationLane');
    const dialog = lane?.querySelector('.biggy-argus-dialog');
    if (lane && lane.getBoundingClientRect().width > 0) {
      const inset = dialog ? dialog.getBoundingClientRect().left - lane.getBoundingClientRect().left : 2;
      lane.style.left = `${8 - (lane.offsetParent?.getBoundingClientRect().left || 0) - inset}px`;
    }
    const laneRect = (dialog || lane)?.getBoundingClientRect();
    if (laneRect?.width > 0) {
      box.style.width = `${laneRect.width}px`;
    }
    // Use the corner when there is room beside the rail; avoid covering controls on small windows.
    const railRect = rail?.getBoundingClientRect();
    const boxRect = box.getBoundingClientRect();
    box.style.top = `${railRect && railRect.left < boxRect.right + 8 && railRect.right > 8 ? Math.max(8, railRect.bottom + 4) : 8}px`;
    const row = rows.get(selected);
    line1.textContent = row ? `ROUND TRIP ${row.approx ? '≈ ' : ''}${ms(row.elapsed ?? performance.now() - row.start)} · ${row.done ? row.failed ? 'failed' : 'returned' : 'running'} · ${row.origin}` : 'ROUND TRIP · ready';
    line2.textContent = row ? `Core ${ms(row.core?.round_trip_ms)} · decision ${ms(row.core?.decision_ms)} · ${model(row.core?.model || row.model)}` : 'Core — · decision — · model not reported';
    line3.textContent = row?.reflex ? `Observe ${ms(row.reflex.duration_ms)} · ${model(row.reflex.model)} · ${row.reflex.status}` : row?.bypass ? 'Core bypassed · local conversation' : 'Observe — · awaiting measured data';
    const tools = row?.core?.tools || {};
    line4.textContent = `Tools · cal ${ms(tools.calendar_ms)} · dest ${ms(tools.destination_ms)} · travel ${ms(tools.travel_ms)}`;
    if (row?.bypass) line4.textContent = `Text · first token ${ms(row.voiceTiming?.first_model_token_ms)} · complete ${ms(row.voiceTiming?.final_text_ms)}`;
    if (row?.document) {
      line2.textContent = `RAG ${ms(row.document.retrieval_ms)} · ${row.document.assistant_identity || 'specialist'} · ${model(row.document.document_model)}`;
      line3.textContent = 'Observe — · not run for document retrieval';
      const retrieval = row.document.document_progress === 'ready' ? 'retrieved' : row.document.document_progress || 'retrieving';
      line4.textContent = `Document · ${retrieval} · viewer ${row.viewer?.state || 'not opened'} · ${ms(row.viewer?.elapsed)} · PDF page ${row.document.active_document?.page_hint || '—'}`;
    }
    line6.style.display = row?.bypass ? '' : 'none';
    line6.textContent = `Voice · STT ${ms(row?.playback?.transcription_ms)} · prep ${ms(row?.playback?.speech_prepare_ms)} · playback ${ms(row?.playback?.first_playback_ms)}`;
    const outside = row?.done && Number.isFinite(row.core?.round_trip_ms) && row.elapsed >= row.core.round_trip_ms ? row.elapsed - row.core.round_trip_ms : undefined;
    line5.textContent = `First reply (seen) ${ms(row?.ackMs)} · outside Core ≈ ${ms(outside)}`;
    box.title = (row?.approx ? 'Pedal timing begins when this tab observes processing; it excludes earlier capture/transcription. Core times are server-measured.' : 'Round trip: prompt submission to final response received by this tab, including completion polling. Core: adapter webhook round trip. Decision: deterministic selection or planner elapsed time. Observe: advisory classifier, off the response path. Calendar and travel tools overlap; their durations must not be added. Outside Core is the observed residual, including handoff and polling, not a direct network measurement. First reply is the first response observed by this browser. Missing measurements are shown as —.') + ' First reply is browser-observed data, not the start of sound. Calendar and travel may run concurrently. Outside Core includes handoff and polling; — means unavailable. Voice STT is transcription; prep is the first speech segment preparation; playback is the first verified player launch since pedal release processing began, not an acoustic measurement. Text complete is model response time. Stories prepare and play segments while later text is generated.';
    box.hidden = !overlayVisible;
    if (!overlayVisible) { releaseOverlaySpace(); return; }
    const bottom = box.getBoundingClientRect().bottom + 8;
    ['biggyArgusConversationLane', 'biggyArgusRagOverview'].forEach(id => {
      const panel = document.getElementById(id);
      if (panel) panel.style.top = `${bottom - (panel.offsetParent?.getBoundingClientRect().top || 0)}px`;
    });
  }

  async function inspect(row) {
    if (!current(row) || !row.corr || row.inspectBusy || row.polls >= 8) return;
    row.inspectBusy = true;
    row.polls++;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 2000);
    try {
      const response = await fetch(`/api/biggy/core-reflex?session_id=${encodeURIComponent(row.sid)}&correlation_id=${encodeURIComponent(row.corr)}`, {signal: controller.signal, cache: 'no-store'});
      if (!response.ok) return;
      const data = await response.json();
      if (!current(row) || data.session_id !== row.sid || data.correlation_id !== row.corr) return;
      row.core = data.core || row.core;
      if (data.status !== 'not_observed') row.reflex = data;
    } catch (_) { /* Measurement loss must not affect a conversation. */ }
    finally { clearTimeout(timer); row.inspectBusy = false; paint(); }
  }

  const monitor = {
    ptt(status, sid, existing = []) {
      if (!status || !sid || (status.ptt_instance && status.ptt_instance !== 'biggy')) return;
      const owner = status.linked_session_id || status.session_id;
      if (owner && owner !== sid) return;
      const phase = String(status.phase || '');
      if (phase === 'processing' && pedalPhase !== 'processing') {
        monitor.start(sid, 'pedal observed', true);
        rows.get(sid).baseline = new Set(existing.map(m => JSON.stringify([m.timestamp, m.role, m.content])));
      }
      if (phase === 'error' && rows.get(sid)?.approx) monitor.finish(sid, {error: true});
      pedalPhase = phase;
    },
    start(sid, origin = 'typed', approx = false) {
      if (!sid) return;
      selected = sid;
      const row = {sid, origin, approx, id: ++serial, start: performance.now(), wallStart: Date.now() / 1000, polls: 0, done: false};
      rows.set(sid, row);
      while (rows.size > 20) rows.delete(rows.keys().next().value);
      paint();
      return row.id;
    },
    response(sid, data = {}, id) {
      const row = rows.get(sid);
      if (!row || (id && id !== row.id)) return;
      const corr = data.correlation_id || data._correlation_id;
      if (row.corr && corr && row.corr !== corr) return;
      row.corr = corr || row.corr;
      if (data.document_progress) row.document = data;
      row.model = data.voice_model || data.model || row.model;
      row.bypass = !!data.biggy_fast_voice_route;
      row.voiceTiming = data.voice_timing || row.voiceTiming;
      row.playback = data.voice_playback || row.playback;
      if (data.error) row.failed = true;
      if (row.ackMs === undefined) row.ackMs = performance.now() - row.start;
      const pending = data._live || data.ask_argus_pending || data.ask_jarvis_pending || data.stream_id;
      if (!pending) { row.done = true; row.elapsed = performance.now() - row.start; }
      if (row.corr) { row.polls = 0; void inspect(row); }
      paint();
    },
    finish(sid, data = {}, id) { monitor.response(sid, {...data, stream_id: null, ask_argus_pending: false, ask_jarvis_pending: false}, id); },
    visible() { return overlayVisible; },
    setVisible(on) {
      overlayVisible = on !== false;
      try { localStorage.setItem(OVERLAY_KEY, overlayVisible ? '1' : '0'); } catch (_) {}
      paint();
      const toggle = document.getElementById('biggySettingsRoundTripToggle');
      if (toggle) {
        toggle.textContent = `Round Trip: ${overlayVisible ? 'On' : 'Off'}`;
        toggle.setAttribute('aria-pressed', overlayVisible ? 'true' : 'false');
        toggle.title = overlayVisible ? 'Hide the round trip overlay' : 'Show the round trip overlay';
        toggle.setAttribute('aria-label', toggle.title);
      }
    },
    view(sid, messages) {
      selected = sid || '';
      const row = rows.get(sid);
      if (row?.voiceTiming?.request_id) {
        const measured = [...(messages || [])].reverse().find(m => m.role === 'assistant' && m.voice_timing?.request_id === row.voiceTiming.request_id);
        if (measured?.voice_playback) row.playback = measured.voice_playback;
      }
      if (row?.approx && !row.done) {
        const fresh = (messages || []).filter(m => Number(m.timestamp) >= row.wallStart - 2
          && !row.baseline?.has(JSON.stringify([m.timestamp, m.role, m.content])));
        const user = [...fresh].reverse().find(m => m.role === 'user');
        if (user) {
          const corr = user._correlation_id || user.correlation_id;
          const final = fresh.slice(fresh.indexOf(user) + 1).find(m => m.role === 'assistant'
            && !m.ask_argus_pending && !m.ask_jarvis_pending && !m._live
            && (corr ? (m._correlation_id || m.correlation_id) === corr : !m._correlation_id));
          if (final) monitor.finish(sid, final, row.id);
          else if (corr && row.corr !== corr) monitor.response(sid, {correlation_id: corr, ask_argus_pending: true}, row.id);
        }
      }
      paint();
    },
  };
  window.__biggyRoundTrip = monitor;
  monitor.viewer = (sid, correlation, state) => {
    const row = rows.get(sid);
    if (!row || !correlation || ![row.corr, row.document?._correlation_id].includes(correlation)) return;
    const start = row.viewer?.start ?? performance.now();
    row.viewer = {state, start, elapsed: state === 'loading' ? undefined : performance.now() - start};
    paint();
  };
  setInterval(() => {
    if (document.hidden) return;
    paint();
    const row = rows.get(selected);
    if (row?.corr && (!row.done || !row.core || row.reflex?.status === 'pending')) void inspect(row);
  }, 1000);
  window.addEventListener('resize', paint);
  paint();
})();
