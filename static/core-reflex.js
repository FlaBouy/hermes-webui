/* Advisory details belong to the originating turn, never global selection. */
(() => {
  'use strict';
  const labels = {conversation: 'Conversation', retrieval: 'Document retrieval', map: 'Map / travel',
    fleet_read: 'Fleet observation', action_review: 'Action review', clarify: 'Clarification'};
  window.__coreReflexDecorate = (lane, sessionId) => {
    if (!lane || !sessionId) return;
    lane.dataset.reflexSessionId = sessionId;
    lane.querySelectorAll('article[data-reflex-correlation]').forEach(article => {
      const correlation = article.dataset.reflexCorrelation;
      if (!correlation || article.querySelector('.core-reflex-detail')) return;
      const detail = document.createElement('details');
      detail.className = 'core-reflex-detail';
      detail.style.cssText = 'font-size:11px;opacity:.8;margin-top:8px;overflow-wrap:anywhere';
      const summary = document.createElement('summary');
      summary.textContent = 'Local classification · observe only';
      const text = document.createElement('p');
      text.textContent = 'Open to inspect this request’s local observation.';
      detail.append(summary, text);
      article.appendChild(detail);
      let busy = false, attempts = 0, done = false;
      const current = () => detail.isConnected && lane.dataset.reflexSessionId === sessionId
        && article.dataset.reflexCorrelation === correlation;
      const inspect = async () => {
        if (!current() || !detail.open || busy || done || attempts >= 5) return;
        busy = true;
        attempts += 1;
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), 2500);
        try {
          const response = await fetch(`/api/biggy/core-reflex?session_id=${encodeURIComponent(sessionId)}&correlation_id=${encodeURIComponent(correlation)}`,
            {signal: controller.signal, cache: 'no-store'});
          if (!response.ok) throw new Error('unavailable');
          const result = await response.json();
          if (!current() || result.session_id !== sessionId || result.correlation_id !== correlation) return;
          const value = result.classification;
          if (result.status === 'observed' && value && labels[value.suggested_capability]) {
            text.textContent = `${labels[value.suggested_capability]} · ${value.clarification_needed ? 'clarification suggested' : 'clear request'} · ${result.duration_ms} ms. Advisory only; routing and permissions are unchanged.`;
            done = true;
          } else {
            const states = {pending: 'Observation pending', skipped_busy: 'Skipped: observer busy',
              skipped_model_busy: 'Skipped: model busy or unavailable', skipped_input_limit: 'Skipped: request too long',
              timeout: 'Observation timed out', unavailable: 'Observation unavailable', not_observed: 'No recent observation retained'};
            text.textContent = `${states[result.status] || 'Observation unavailable'}. Routing and permissions are unchanged.`;
            done = result.status !== 'pending';
          }
        } catch (_) {
          if (current()) text.textContent = 'Observation unavailable. Routing and permissions are unchanged.';
        } finally {
          clearTimeout(timeout);
          busy = false;
          if (current() && detail.open && !done && attempts < 5) setTimeout(inspect, 1500);
        }
      };
      detail.addEventListener('toggle', inspect);
    });
  };
})();
