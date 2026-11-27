/* Latest interaction timings; display-only, no requests or session ownership. */
(() => {
  'use strict';
  const OVERLAY_KEY = 'biggy:round-trip-overlay:v1';
  const rows = new Map();
  let selected = '', chiefSelected = '', voiceSelected = '', serial = 0, pedalPhase = '';
  const readOverlayVisible = () => {
    try {
      const stored = localStorage.getItem(OVERLAY_KEY);
      return stored === null ? false : stored !== '0';
    } catch (_) { return false; }
  };
  let overlayVisible = false;
  const ms = value => Number.isFinite(value) ? (value >= 1000 ? `${(value / 1000).toFixed(2)} s` : `${Math.round(value)} ms`) : '—';
  const model = value => String(value === 'deterministic' ? 'rules (no model)' : value || 'not reported').replace(/^qwen\//, '').replace(/^openai\//, '');
  const box = document.createElement('aside');
  box.id = 'biggyCoreMonitor';
  box.setAttribute('aria-label', 'Biggy round trip monitor');
  box.style.cssText = 'position:fixed;top:8px;right:8px;width:360px;max-width:calc(100vw - 16px);box-sizing:border-box;padding:6px 9px;border:1px solid #415864;border-radius:4px;background:rgba(7,15,21,.94);color:#a4c3d1;font:10px/1.5 ui-monospace,monospace;z-index:40;pointer-events:none;overflow-wrap:anywhere';
  const line1 = document.createElement('div'), line2 = document.createElement('div'), line3 = document.createElement('div');
  const line4 = document.createElement('div'), line5 = document.createElement('div'), line6 = document.createElement('div');
  const details = document.createElement('details');
  details.id = 'biggyCoreMonitorDetails';
  details.style.cssText = 'pointer-events:auto;margin-top:2px';
  const summary = document.createElement('summary');
  summary.textContent = 'Details';
  summary.style.cssText = 'cursor:pointer;color:#d5e7ef';
  const detailBody = document.createElement('div');
  detailBody.id = 'biggyCoreMonitorDetailBody';
  detailBody.style.whiteSpace = 'pre-wrap';
  details.append(summary, detailBody);
  box.append(line1, line2, line3, line4, line5, line6, details);
  document.body.appendChild(box);
  const current = row => rows.get(row.sid) === row;
  const releaseOverlaySpace = () => {
    ['biggyArgusRagOverview'].forEach(id => {
      const panel = document.getElementById(id);
      if (panel?.style?.removeProperty) panel.style.removeProperty('top');
    });
  };

  function paint() {
    if (overlayVisible) box.hidden = false;
    const rail = document.getElementById('biggyTopRailGroup');
    // Fixed responsive right-side width; unrelated left dialog does not size this monitor.
    // Use the corner when there is room beside the rail; avoid covering controls on small windows.
    const railRect = rail?.getBoundingClientRect();
    const boxRect = box.getBoundingClientRect();
    box.style.top = `${railRect && railRect.left < boxRect.right + 8 && railRect.right > boxRect.left ? Math.max(8, railRect.bottom + 4) : 8}px`;
    const row = rows.get(voiceSelected || chiefSelected || selected);
    const tools = row?.core?.tools || {};
    const state = !row ? 'ready' : row.physicalOutcome || (row.cancelled ? 'cancelled' : row.failed ? 'failed' : row.done ? 'response received' : 'running');
    const useful = row?.useful ? `${ms(row.useful.elapsed)} · ${row.useful.kind}` : (row ? 'pending' : 'not measured');
    const presented = !row ? 'not measured' : row.presentation ? `${ms(row.presentation.elapsed)} · ${row.presentation.state}` : (row.done ? 'pending' : 'pending');
    line1.textContent = row ? `Ack ${row.approx ? '≈ ' : ''}${ms(row.ackMs)} · ${row.ackKind || 'not measured'}` : 'Ack · ready';
    line2.textContent = `First useful ${useful}`;
    line3.textContent = row ? `Response ${row.approx ? '≈ ' : ''}${ms(row.elapsed ?? (row.done ? undefined : performance.now() - row.start))} · ${state} · ${row.origin}` : 'Response · ready';
    line4.textContent = `Presentation ${presented}`;
    line5.textContent = row ? `Core ${ms(row.core?.round_trip_ms)} · decision ${ms(row.core?.decision_ms)} · ${model(row.core?.model || row.model)}` : 'Core — · decision — · model not reported';
    if(row?.chief){line3.textContent=`Chief reply receipt ${ms(row.elapsed)} · ${row.done?'received':'pending'}`;if(row.failed)line3.textContent=`Response — · ${row.failureReason || 'not completed'} · Chief`;line5.textContent='Chief · browser submit → visible reply';line6.textContent='Native timings · not measured by this tab';}
    if (row?.document) {
      line5.textContent = `RAG ${ms(row.document.retrieval_ms)} · ${row.document.assistant_identity || 'specialist'} · ${model(row.document.document_model)}`;
    }
    line6.textContent = row?.chief ? 'Native timings · not measured by this tab' : row?.reflex ? `Observe ${ms(row.reflex.duration_ms)} · ${model(row.reflex.model)} · ${row.reflex.status} · advisory` : row?.bypass ? 'Observe · not run · Core bypassed · local conversation' : row?.document ? 'Observe · not run · document retrieval' : 'Observe — · awaiting measured data';
    const residual = row?.done && Number.isFinite(row.core?.round_trip_ms) && Number.isFinite(row.elapsed) && row.elapsed >= row.core.round_trip_ms ? row.elapsed - row.core.round_trip_ms : undefined;
    const voiceLimit = row?.playback?.first_playback_ms != null ? 'player launch, not acoustic output' : (row?.approx ? 'not measured in this tab' : 'not run');
    detailBody.textContent = [
      `Input · ${row?.origin || 'none'} · ${row?.physicalPress ? 'released-audio acknowledgment → rendered result; browser clock' : row?.approx ? 'processing observed → ack/response; includes possible transcription; not server acceptance' : 'typed submit'}`,
      `STT ${ms(row?.playback?.transcription_ms)} · ${row?.playback?.transcription_ms != null ? 'pedal clock' : 'not measured'}`,
      `Dispatch wait ${ms(row?.ackMs)} · first payload observed by this tab`,
      `Tools · cal ${ms(tools.calendar_ms)} · dest ${ms(tools.destination_ms)} · travel ${ms(tools.travel_ms)} · overlap, do not add`,
      `Text · first token ${ms(row?.voiceTiming?.first_model_token_ms)} · complete ${ms(row?.voiceTiming?.final_text_ms)}`,
      `Document · ${row?.document?.document_progress || 'not run'} · viewer ${row?.viewer?.state || 'not opened'} · ${ms(row?.viewer?.elapsed)} · PDF page ${row?.document?.active_document?.page_hint || '—'}`,
      `Map · ${row?.map?.state || 'not run'} · data arrival is not presentation`,
      `Card · ${row?.card?.state || 'not run'}`,
      `Voice · prep ${ms(row?.playback?.speech_prepare_ms)} · playback ${ms(row?.playback?.first_playback_ms)} · ${voiceLimit}`,
      `Unallocated residual ≈ ${ms(residual)} · browser elapsed minus Core round trip; different clocks; not network latency`,
      row?.chief ? `Chief request ${row.requestId || 'awaiting queue receipt'} · hash ${row.payloadHash || '—'}\nTarget ${row.target || '—'} · turn ${row.nativeTurn || 'not provided'} · final ${row.nativeFinal || 'not provided'}` : `Request ${row?.id ?? '—'} · ${row?.corr || 'no correlation'}`,
      row?.chief ? 'Queue acknowledgment is not a Chief reply. Only this tab’s new submissions are timed; retained history is not retroactively measured.' : '',
    ].join('\n');
    if (row?.voiceModule) {
      const t = row.voiceModule.timings;
      line1.textContent = 'Ack — · not measured by VoiceModule';
      line2.textContent = 'First useful — · not measured by VoiceModule';
      line3.textContent = `Response ${ms(t.total_s)} · ${row.voiceModule.status} · ${row.origin}`;
      line4.textContent = 'Presentation · Voice dialogue displayed; duration not measured';
      line5.textContent = `Core ${ms(t.core_s)} · VoiceModule server spans`;
      line6.textContent = `Speech generation ${ms(t.speak_s)} · playback not measured`;
      detailBody.textContent = [
        `Input · ${row.origin} · VoiceModule recorded turn`,
        `Turn ${row.corr} · ${row.voiceModule.at || 'time not reported'}`,
        `Total ${ms(t.total_s)} · server processing through speech generation; excludes playback`,
        ...Object.entries(t).filter(([key]) => key !== 'total_s').map(([key, value]) => `${key} ${ms(value)} · server span`),
        'Stage spans may overlap or be nested; do not add. Missing values are not measured.',
        'Ack, first useful, browser presentation duration and speaker playback are not measured by this record.',
      ].join('\n');
    }
    box.title = 'Ack is the first payload this tab observes. First useful is verified dialog text, a loaded map image, a rendered card, or a loaded document viewer — not an acknowledgement, spinner, empty panel, or a prior request. Response received is the final payload. Presentation complete is that useful surface, or an explicit unavailable/not-run outcome after the response; it does not wait forever. Core and tool times are server spans and are not added to browser marks. Observe is advisory. Unallocated residual is browser elapsed minus Core round trip across different clocks, not network latency. Playback is player launch, not acoustic output.';
    box.hidden = !overlayVisible;
    if (!overlayVisible) { releaseOverlaySpace(); return; }
    const bottom = box.getBoundingClientRect().bottom + 8;
    ['biggyArgusRagOverview'].forEach(id => {
      const panel = document.getElementById(id);
      if(panel){const r=panel.getBoundingClientRect(),b=box.getBoundingClientRect();if(r.right>b.left&&r.left<b.right)panel.style.top = `${bottom - (panel.offsetParent?.getBoundingClientRect().top || 0)}px`;else panel.style.removeProperty('top');}
    });
  }

  const PRESENTATION_WAIT_MS = 16000;
  // Slowest PA Core return since 2026-09-22 was 16.8 s. Slower turns fall back to the reconcile tick.
  const INSPECT_CEILING_MS = 20000;

  function clearPresentationTimer(row) {
    if (row?.presentationTimer) clearTimeout(row.presentationTimer);
    if (row) row.presentationTimer = 0;
  }

  function closePresentation(row, state) {
    clearPresentationTimer(row);
    row.presentation = {state, elapsed: performance.now() - row.start};
  }

  function settle(row) {
    if (!row || row.presentation || !(row.done || row.failed || row.cancelled)) return;
    if (row.cancelled) { closePresentation(row, 'cancelled'); return; }
    const expected = row.expected || new Set(['dialog']);
    if ([...expected].some(kind => !row.settled?.[kind])) { armPresentationDeadline(row); return; }
    clearPresentationTimer(row);
    const states = [...expected].map(kind => row.settled[kind]);
    const state = states.includes('error') ? 'error' : states.includes('unavailable') ? 'unavailable' : states.includes('unmeasured') ? 'unmeasured' : states.includes('not-run') ? 'not-run' : states.includes('empty') ? 'empty' : 'complete';
    row.presentation = {state, elapsed: performance.now() - row.start};
    recordPresentation(row);
  }

  // Persist the closed row next to the render-ack; the tab's state is gone once it moves on.
  function recordPresentation(row) {
    if (row?.chief || !row?.corr || !row.presentation || row.presentationRecorded) return;
    row.presentationRecorded = true;
    const settledMs = Math.round(row.presentation.elapsed);
    const surfaces = {};
    const segments = {presentation_settled_ms: settledMs};
    for (const kind of row.expected || ['dialog']) {
      const outcome = row.settled?.[kind] || 'unavailable';
      const state = outcome === 'ready' ? 'presented' : outcome;
      const elapsed = Math.round(row.settledAt?.[kind] ?? row.presentation.elapsed);
      surfaces[kind] = {state, outcome, elapsed_ms: elapsed};
      segments[`presentation_${kind}_${state.replace(/-/g, '_')}_ms`] = elapsed;
    }
    try {
      fetch('/api/biggy/argus-client-timing', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({
          schema: 'argus.presentation_outcome.v1',
          correlation_id: row.corr,
          presentation: {state: row.presentation.state, elapsed_ms: settledMs, origin: row.origin, approx: !!row.approx, surfaces},
          segments_ms: segments,
          timestamps_utc: {presentation_settled: new Date().toISOString()},
        }),
      }).catch(() => {});
    } catch (_) {}
  }

  function armPresentationDeadline(row) {
    if (!row || row.presentationTimer || row.presentation || row.sealed) return;
    const sid = row.sid, id = row.id;
    row.presentationTimer = setTimeout(() => {
      const current = rows.get(sid);
      if (!current || current.id !== id || current.sealed || current.presentation) return;
      const expected = current.expected || new Set(['dialog']);
      current.settled = current.settled || {};
      const missing = current.corr ? 'unavailable' : 'unmeasured';
      for (const kind of expected) if (!current.settled[kind]) current.settled[kind] = missing;
      closePresentation(current, missing);
      recordPresentation(current);
      paint();
    }, PRESENTATION_WAIT_MS);
  }

  async function inspect(row) {
    if (row.voiceModule || row.chief || !current(row) || row.sealed || !row.corr || row.inspectBusy || row.polls >= 8) return;
    // Until Core returns, the ceiling bounds polling instead of the count.
    const awaitingCore = !row.done && !Number.isFinite(row.core?.round_trip_ms);
    if (awaitingCore && performance.now() - (row.corrAt ?? row.start) > INSPECT_CEILING_MS) return;
    const capturedId = row.id;
    const capturedCorr = row.corr;
    row.inspectBusy = true;
    if (!awaitingCore) row.polls++;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 2000);
    try {
      const response = await fetch(`/api/biggy/core-reflex?session_id=${encodeURIComponent(row.sid)}&correlation_id=${encodeURIComponent(row.corr)}`, {signal: controller.signal, cache: 'no-store'});
      if (!response.ok) return;
      const data = await response.json();
      if (!current(row) || row.sealed || data.session_id !== row.sid || data.correlation_id !== row.corr || data.correlation_id !== capturedCorr) return;
      const coreReturned = !Number.isFinite(row.core?.round_trip_ms) && Number.isFinite(data.core?.round_trip_ms);
      row.core = data.core || row.core;
      if (coreReturned && !row.done) window.__biggyReconcileActiveSessionCompletionEarly?.(row.sid);
      if (data.status !== 'not_observed') row.reflex = data;
    } catch (_) { /* Measurement loss must not affect a conversation. */ }
    finally { clearTimeout(timer); if (current(row) && row.id === capturedId) row.inspectBusy = false; paint(); }
  }

  function responseExpectsMap(data) {
    if (!data || typeof data !== 'object') return false;
    if (data.map_view_model) return true;
    if (data.delivery_presentation === 'gulf_storm_tracking_map') return true;
    const rvm = data.radar_view_model;
    return !!(rvm && typeof rvm === 'object' && rvm.auto_open_in_gui_dialog);
  }

  const monitor = {
    ptt(status, sid, existing = []) {
      if (!status || !sid || (status.ptt_instance && status.ptt_instance !== 'biggy')) return;
      const owner = status.linked_session_id || status.session_id;
      if (owner && owner !== sid) return;
      const phase = String(status.phase || '');
      const row = rows.get(sid);
      if (row?.physicalPress && !row.sealed && !row.done) {
        // A status poll has no exact press identity. It cannot replace or
        // settle the row from the selecting controller's release receipt.
        pedalPhase = phase;
        return;
      }
      const corrOf = message => String(message && (message._correlation_id || message.correlation_id) || '');
      const latestUser = [...(existing || [])].reverse().find(message => message && message.role === 'user');
      const sameRequest = !!(row?.corr && (
        String(status.correlation_id || '') === row.corr
        || corrOf(latestUser) === row.corr
        || (existing || []).some(message => message && message.role === 'assistant'
          && (message.ask_jarvis_pending || message.ask_argus_pending) && corrOf(message) === row.corr)
      ));
      const sameTurn = pedalPhase === 'speaking' && row?.approx && !row.sealed && sameRequest;
      if (phase === 'processing' && pedalPhase !== 'processing' && !sameTurn) {
        monitor.start(sid, 'pedal observed', true);
        rows.get(sid).baseline = new Set(existing.map(m => JSON.stringify([m.timestamp, m.role, m.content])));
      }
      if (phase === 'error' && rows.get(sid)?.approx) monitor.finish(sid, {error: true});
      pedalPhase = phase;
    },
    physicalReleased(receipt) {
      const {session_id: sid, press_id: press, selection_epoch: epoch} = receipt || {};
      if (!sid || !/^press_[a-f0-9]{32}$/.test(press || '') || !/^[a-f0-9]{32}$/.test(epoch || '')) return;
      const row = rows.get(sid);
      if (row?.physicalPress === press && row.physicalEpoch === epoch) return;
      monitor.start(sid, 'pedal observed', true);
      const currentRow = rows.get(sid);
      Object.assign(currentRow, {physicalPress: press, physicalEpoch: epoch});
      // Mirror the physical client's outer decision and output budgets.
      // Missing terminal evidence settles only this display as unconfirmed.
      currentRow.physicalDeadline = setTimeout(() => {
        if (!current(currentRow) || currentRow.sealed || currentRow.done) return;
        currentRow.physicalOutcome = 'unconfirmed';
        monitor.finish(sid, {error: true}, currentRow.id);
      }, (190 + 5500 + 30) * 1000);
    },
    physicalPresented(sid, user, answer) {
      const row = rows.get(sid);
      const input = user?.biggy_realtime, result = answer?.biggy_realtime;
      if (!row?.physicalPress || row.sealed || row.done || user?.role !== 'user' || answer?.role !== 'assistant'
          || !['completed', 'interrupted', 'uncertain', 'transferred'].includes(result?.state)
          || (result.state === 'completed' && result.evidence !== 'physical_playback_process_completed_only')
          || (result.state === 'transferred' && result.evidence !== 'provider_tool_call_only')
          || !/^h_[a-f0-9]{28}$/.test(result.request_id || '') || !/^v_[a-f0-9]{28}$/.test(result.turn_id || '')
          || ![input, result].every(meta => meta?.transport === 'physical_pedal' && meta.physical_press_id === row.physicalPress
              && meta.selection_epoch === row.physicalEpoch && meta.turn_id === result.turn_id && meta.request_id === result.request_id)) return;
      clearTimeout(row.physicalDeadline);
      const uncertain = result.state === 'uncertain';
      if (uncertain) row.physicalOutcome = 'unconfirmed';
      if (result.state === 'transferred') row.physicalOutcome = 'handed off';
      monitor.finish(sid, {...answer, correlation_id: result.request_id, _physical_terminal: true,
        error: uncertain, cancelled: result.state === 'interrupted'}, row.id);
      monitor.presented(sid, result.request_id, 'dialog', {id: row.id, outcome: uncertain ? 'unavailable' : 'ready'});
    },
    start(sid, origin = 'typed', approx = false) {
      if (!sid) return;
      voiceSelected = '';chiefSelected = '';selected = sid;
      const previous = rows.get(sid);
      clearPresentationTimer(previous);
      clearTimeout(previous?.physicalDeadline);
      const row = {sid, origin, approx, id: ++serial, start: performance.now(), wallStart: Date.now() / 1000, polls: 0, done: false, sealed: false, expected: new Set(['dialog'])};
      rows.set(sid, row);
      while (rows.size > 20) {
        const oldest = rows.keys().next().value;
        clearTimeout(rows.get(oldest)?.physicalDeadline);
        rows.delete(oldest);
      }
      paint();
      return row.id;
    },
    response(sid, data = {}, id) {
      const row = rows.get(sid);
      if (!row || row.sealed || (id && id !== row.id)) return;
      const corr = data.correlation_id || data._correlation_id;
      if (row.corr && corr && row.corr !== corr) return;
      if (corr && !row.corr) row.corrAt = performance.now();
      row.corr = corr || row.corr;
      if (data._correlation_only) {
        if (row.corr && !row.sealed) { row.polls = 0; void inspect(row); }
        paint();
        return;
      }
      if (data.document_progress) row.document = data;
      if (data.core) row.core = data.core;
      row.model = data.voice_model || data.model || row.model;
      row.bypass = !!data.biggy_fast_voice_route;
      row.voiceTiming = data.voice_timing || row.voiceTiming;
      row.playback = data.voice_playback || row.playback;
      if (data.error) row.failed = true;
      if (data.cancelled) { row.cancelled = true; row.failed = false; }
      if (row.ackMs === undefined) {
        row.ackMs = performance.now() - row.start;
        row.ackKind = (data._live || data.ask_argus_pending || data.ask_jarvis_pending || data.stream_id) ? 'acknowledgement' : 'first payload';
      }
      const mapPending = !!(data.biggy_fast_voice_route && responseExpectsMap(data));
      const pending = !(row.physicalPress && data._physical_terminal === true)
        && (data._live || data.ask_argus_pending || data.ask_jarvis_pending || data.stream_id || mapPending);
      row.expected = row.expected || new Set(['dialog']);
      if (responseExpectsMap(data)) row.expected.add('map');
      if (data.recommendation_view_model || data.lodging_view_model || data.trip_plan_view_model) row.expected.add('card');
      if (data.document_progress) {
        row.expected.add('viewer');
        row.inflight = row.inflight || {};
        if (!row.settled?.viewer) row.inflight.viewer = row.id;
      }
      if (!pending) { row.done = true; row.elapsed = performance.now() - row.start; }
      settle(row);
      if (row.corr && !row.sealed) { row.polls = 0; void inspect(row); }
      paint();
    },
    finish(sid, data = {}, id) { monitor.response(sid, {...data, stream_id: null, ask_argus_pending: false, ask_jarvis_pending: false}, id); },
    seal(sid) {
      const row = rows.get(sid);
      clearPresentationTimer(row);
      clearTimeout(row?.physicalDeadline);
      if (row) row.sealed = true;
      if (selected === sid) { selected = ''; voiceSelected = ''; }
      paint();
    },
    generation(sid) {
      const row = rows.get(sid);
      if (!row || row.sealed) return null;
      return {id: row.id, correlation: row.corr || ''};
    },
    hold(sid, correlation, id, kind) {
      const row = rows.get(sid);
      if (!row || row.sealed || !id || id !== row.id || !correlation || !row.corr || correlation !== row.corr) return false;
      row.inflight = row.inflight || {};
      row.inflight[kind] = id;
      row.expected = row.expected || new Set(['dialog']);
      row.expected.add(kind);
      return true;
    },
    presented(sid, correlation, kind, detail = {}) {
      const row = rows.get(sid);
      if (!row || row.sealed || row.cancelled) return;
      if (!detail.id || detail.id !== row.id || !correlation || !row.corr || correlation !== row.corr) return;
      const outcome = detail.outcome;
      if (!['ready', 'empty', 'error', 'not-run', 'unavailable'].includes(outcome)) return;
      const elapsed = performance.now() - row.start;
      row.expected = row.expected || new Set(['dialog']);
      row.expected.add(kind);
      row.settled = row.settled || {};
      if (!row.settled[kind]) {
        row.settled[kind] = outcome;
        row.settledAt = row.settledAt || {};
        row.settledAt[kind] = elapsed;
      }
      if (row.inflight) delete row.inflight[kind];
      if (outcome === 'ready' && detail.useful !== false && !row.useful) row.useful = {kind, elapsed};
      if (detail.map) row.map = {state: detail.map};
      if (detail.card) row.card = {state: detail.card};
      settle(row);
      paint();
    },
    visible() { return overlayVisible; },
    hideForCleanHome() {
      overlayVisible = false;
      paint();
    },
    setVisible(on, options = {}) {
      if (options.cleanHome) {
        overlayVisible = false;
        paint();
        return;
      }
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
      if ((sid || '') !== selected) voiceSelected = '';
      selected = sid || '';
      const row = rows.get(sid);
      if (row?.sealed) { paint(); return; }
      if (row?.voiceTiming?.request_id) {
        const measured = [...(messages || [])].reverse().find(m => m.role === 'assistant' && m.voice_timing?.request_id === row.voiceTiming.request_id);
        if (measured?.voice_playback) row.playback = measured.voice_playback;
      }
      if (row?.approx && !row.done && !row.physicalPress) {
        const turn = (messages || []).filter(m => {
          if (row.baseline?.has(JSON.stringify([m.timestamp, m.role, m.content]))) return false;
          if (Number(m.timestamp) >= row.wallStart - 2) return true;
          const messageCorr = m._correlation_id || m.correlation_id;
          return !!(row.corr && messageCorr && messageCorr === row.corr);
        });
        const user = [...turn].reverse().find(m => m.role === 'user');
        if (user) {
          const corr = user._correlation_id || user.correlation_id;
          const after = turn.slice(turn.indexOf(user) + 1);
          const pendingAck = after.find(m => m.role === 'assistant'
            && (m.ask_argus_pending || m.ask_jarvis_pending || m._live)
            && (m._correlation_id || m.correlation_id)
            && (!corr || (m._correlation_id || m.correlation_id) === corr));
          if (pendingAck && row.ackMs === undefined) monitor.response(sid, pendingAck, row.id);
          else if (corr && row.corr !== corr) monitor.response(sid, {_correlation_only: true, correlation_id: corr}, row.id);
          const final = after.find(m => m.role === 'assistant'
            && !m.ask_argus_pending && !m.ask_jarvis_pending && !m._live
            && (corr ? (m._correlation_id || m.correlation_id) === corr : !m._correlation_id));
          if (final) monitor.finish(sid, final, row.id);
        }
      }
      paint();
    },
  };
  monitor.chief = {
    start(target){
      voiceSelected='';const sid='chief:'+target;clearPresentationTimer(rows.get(sid));
      const row={sid,chief:true,target,origin:'Chief',id:++serial,start:performance.now(),polls:0,done:false,sealed:false};
      rows.set(sid,row);chiefSelected=sid;paint();return {sid,id:row.id};
    },
    queued(token,request){
      const row=rows.get(token?.sid);if(!row?.chief||row.id!==token.id||row.sealed||request.target_chief_id!==row.target)return;
      if(row.requestId&&(row.requestId!==request.request_id||row.payloadHash!==request.payload_hash))return;
      row.requestId=request.request_id;row.payloadHash=request.payload_hash;
      if(row.ackMs===undefined){row.ackMs=performance.now()-row.start;row.ackKind='Chief queue receipt';}paint();
    },
    received(token,request){const row=rows.get(token?.sid);if(!row?.chief||row.id!==token.id||row.sealed||row.failed||row.requestId!==request.request_id||row.payloadHash!==request.payload_hash||row.target!==request.target_chief_id)return;if(!row.done){row.done=true;row.elapsed=performance.now()-row.start;}paint();},
    rendered(token,request){
      const row=rows.get(token?.sid);if(!row?.chief||row.id!==token.id||row.sealed||row.presentation||row.failed||row.requestId!==request.request_id||row.payloadHash!==request.payload_hash||row.target!==request.target_chief_id)return;
      row.done=true;row.elapsed=row.elapsed??(performance.now()-row.start);const elapsed=performance.now()-row.start;row.useful={elapsed,kind:'Chief reply'};row.presentation={elapsed,state:'complete'};row.nativeTurn=request.native_turn_id||null;row.nativeFinal=request.response_id||null;paint();
    },
    fail(token,reason){const row=rows.get(token?.sid);if(!row?.chief||row.id!==token.id||row.presentation?.state==='complete')return;row.failed=true;row.sealed=true;row.failureReason=reason;row.presentation={elapsed:performance.now()-row.start,state:'unavailable'};paint();},
    view(){if(rows.has(chiefSelected))paint();},
  };
  // Called only after the existing Voice relay successfully displays a fresh turn.
  // These server spans never become browser clocks or legacy chat correlations.
  const voiceSeen = new Set(), voiceLatest = new Map();
  monitor.voiceTurn = (turn, context = {}) => {
    if (context.profile !== 'biggy' || !context.owner || context.historical || turn?.exercise
        || !/^[a-f0-9]{12}$/.test(turn?.turn_id || '')
        || !['typed', 'pedal', 'ptt', 'biggy_voice', 'watch'].includes(turn.source)
        || !['ok', 'failed', 'stopped', 'timeout'].includes(turn.status)) return false;
    const at = Date.parse(turn.at);
    const chat = rows.get(selected);
    const latest = Math.max(voiceLatest.get(context.owner) || 0, chat?.wallStart ? Math.floor(chat.wallStart) * 1000 : 0);
    if (!Number.isFinite(at) || at < latest) return false;
    const key = `${context.owner}:${turn.turn_id}`;
    if (voiceSeen.has(key)) return false;
    voiceSeen.add(key);
    voiceLatest.set(context.owner, at);
    while (voiceLatest.size > 20) voiceLatest.delete(voiceLatest.keys().next().value);
    // Retain IDs only; payloads and transcript text are never copied to the meter.
    while (voiceSeen.size > 200) voiceSeen.delete(voiceSeen.values().next().value);
    const timings = {};
    for (const [name, seconds] of Object.entries(turn.timings || {})) {
      if (/^[a-z][a-z0-9_]*_s$/.test(name) && typeof seconds === 'number' && Number.isFinite(seconds) && seconds >= 0) timings[name] = seconds * 1000;
    }
    const sid = `voicemodule:${context.owner}`;
    const row = {sid, id: turn.turn_id, corr: turn.turn_id, origin: `VoiceModule ${turn.source.replace(/_/g, ' ')}`,
      done: true, sealed: false, voiceModule: {timings, status: turn.status, at: typeof turn.at === 'string' ? turn.at : ''}};
    rows.set(sid, row);
    while (rows.size > 20) { const oldest = rows.keys().next().value; clearPresentationTimer(rows.get(oldest)); clearTimeout(rows.get(oldest)?.physicalDeadline); rows.delete(oldest); }
    selected = context.session_id || ''; voiceSelected = sid; chiefSelected = ''; paint();
    return true;
  };
  window.__biggyRoundTrip = monitor;
  window.dispatchEvent?.(new Event('biggy:round-trip-ready'));
  monitor.viewer = (owner, state) => {
    if (!owner || typeof owner !== 'object' || !owner.id || !owner.sid || !owner.correlation) return;
    const row = rows.get(owner.sid);
    if (!row || row.sealed || owner.id !== row.id || !row.corr || owner.correlation !== row.corr) return;
    const start = row.viewer?.start ?? performance.now();
    row.viewer = {state, start, elapsed: state === 'loading' ? undefined : performance.now() - start};
    paint();
  };
  setInterval(() => {
    if (document.hidden) return;
    paint();
    const row = rows.get(voiceSelected || chiefSelected || selected);
    if (!row?.voiceModule && row?.corr && (!row.done || !row.core || row.reflex?.status === 'pending')) void inspect(row);
  }, 1000);
  window.addEventListener('resize', paint);
  paint();
})();
