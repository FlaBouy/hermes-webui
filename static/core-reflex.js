/* Routing observations stay in the diagnostics monitor, outside conversation. */
(() => {
  'use strict';
  window.__coreReflexDecorate = lane => {
    if (!lane) return;
    lane.querySelectorAll('.core-reflex-detail').forEach(detail => detail.remove());
  };
})();
