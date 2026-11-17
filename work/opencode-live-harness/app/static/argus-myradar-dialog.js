/**
 * MyRadar Gulf dialog below ARGUS top rail (embed iframe when configured, else honest fallback).
 */
(function initArgusMyradarDialog(global) {
  'use strict';

  const EMBED_URL = '/api/biggy/pa/myradar-embed';
  const NATIVE_LAUNCH_URL = '/api/biggy/pa/myradar-native-launch';

  function clientAllowsNativeMyradarLaunch(serverSaysAvailable) {
    if (!serverSaysAvailable) return false;
    const ua = String(global.navigator && global.navigator.userAgent || '');
    const touchPoints = Number(global.navigator && global.navigator.maxTouchPoints || 0);
    const iosLike = /iPad|iPhone|iPod/i.test(ua)
      || (String(global.navigator && global.navigator.platform || '') === 'MacIntel' && touchPoints > 1);
    if (iosLike) return false;
    return /Macintosh|Mac OS X/i.test(ua) && touchPoints <= 1;
  }
  const GULF_CENTER = [25.5, -89.0];
  /** Provider timebar chrome (~12 time cells; may wrap on tablet). */
  const EMBED_TIMEBAR_CHROME_PX = 32;
  const EMBED_MIN_PROVIDER_HEIGHT_PX = 200;
  const AUTO_REFRESH_MS = 2 * 60 * 1000;

  /** MapBuilder treats validTime as local wall clock YYYYMMDD.HHMM (not UTC). */
  function formatValidTimeLocal(epochSeconds) {
    const d = new Date(Number(epochSeconds) * 1000);
    const pad = (n) => String(n).padStart(2, '0');
    return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}.${pad(d.getHours())}${pad(d.getMinutes())}`;
  }

  function iframeUrlWithLocalValidTime(iframeUrl, timeControl) {
    if (!iframeUrl || !timeControl || timeControl.start_epoch == null) return iframeUrl;
    try {
      const url = new URL(iframeUrl, global.location.href);
      url.searchParams.set('validTime', formatValidTimeLocal(timeControl.start_epoch));
      return url.toString();
    } catch (_err) {
      return iframeUrl;
    }
  }

  function measuredEmbedWrapHeightPx(embedWrap) {
    if (!embedWrap) return 0;
    const h = embedWrap.clientHeight || Math.round(embedWrap.getBoundingClientRect().height) || 0;
    return h;
  }

  function providerHeightFromEmbedWrap(embedWrap) {
    const viewportH = measuredEmbedWrapHeightPx(embedWrap);
    return Math.max(EMBED_MIN_PROVIDER_HEIGHT_PX, Math.round(viewportH - EMBED_TIMEBAR_CHROME_PX));
  }

  function iframeUrlWithProviderHeight(iframeUrl, embedWrap) {
    if (!iframeUrl || !embedWrap) return iframeUrl;
    try {
      const url = new URL(iframeUrl, global.location.href);
      url.searchParams.set('height', String(providerHeightFromEmbedWrap(embedWrap)));
      return url.toString();
    } catch (_err) {
      return iframeUrl;
    }
  }

  function buildMyradarIframeSrc(baseIframeUrl, timeControl, embedWrap) {
    if (!baseIframeUrl) return '';
    return iframeUrlWithProviderHeight(
      iframeUrlWithLocalValidTime(baseIframeUrl, timeControl),
      embedWrap,
    );
  }

  function syncIframeSrcHeight(iframe, baseIframeUrl, timeControl, embedWrap) {
    if (!iframe || !baseIframeUrl || !embedWrap || embedWrap.hidden) return;
    const src = String(iframe.src || '');
    if (!src || src === 'about:blank') return;
    const next = buildMyradarIframeSrc(baseIframeUrl, timeControl, embedWrap);
    if (!next || next === src) return;
    let heightChanged = true;
    try {
      const cur = new URL(src);
      const nxt = new URL(next);
      heightChanged = cur.searchParams.get('height') !== nxt.searchParams.get('height');
    } catch (_err) {
      heightChanged = true;
    }
    if (heightChanged) iframe.src = next;
  }

  let dialogEl = null;
  let lastFocusEl = null;
  let resizeLayoutHandler = null;
  let lastEmbedIframeUrl = null;
  let lastEmbedTimeControl = null;
  let autoRefreshTimerId = null;
  let refreshInFlight = false;
  let dialogSessionId = 0;

  function isDialogOpen() {
    return !!(dialogEl && !dialogEl.hidden);
  }

  function stopAutoRefreshTimer() {
    if (autoRefreshTimerId != null) {
      global.clearInterval(autoRefreshTimerId);
      autoRefreshTimerId = null;
    }
  }

  function invalidateDialogSession() {
    dialogSessionId += 1;
    refreshInFlight = false;
    stopAutoRefreshTimer();
  }

  function startAutoRefreshTimer() {
    stopAutoRefreshTimer();
    autoRefreshTimerId = global.setInterval(() => {
      if (!isDialogOpen()) return;
      const embedWrap = dialogEl?.querySelector('#biggyMyradarEmbedWrap');
      if (!embedWrap || embedWrap.hidden) return;
      refreshEmbedData({ manual: false });
    }, AUTO_REFRESH_MS);
  }

  function timelinessStatusText(timeControl) {
    if (!timeControl || timeControl.end_epoch == null) {
      return 'MyRadar Gulf precipitation radar — timestamps are shown on the map.';
    }
    const endLocal = new Date(Number(timeControl.end_epoch) * 1000).toLocaleString(undefined, {
      month: 'short',
      day: 'numeric',
      hour: 'numeric',
      minute: '2-digit',
    });
    const lagSec = Number(timeControl.processing_lag_seconds);
    let lagPart = '';
    if (Number.isFinite(lagSec) && lagSec > 0) {
      const lagMin = Math.max(1, Math.round(lagSec / 60));
      lagPart = ` Products are typically about ${lagMin} min behind real time.`;
    }
    return `Latest Gulf frame about ${endLocal} (local).${lagPart}`;
  }

  function layoutMyradarPanel(panel) {
    const rail = document.querySelector('.biggy-top-rail-group');
    const top = Math.max(76, Math.round((rail?.getBoundingClientRect().bottom || 64) + 10));
    const gutter = window.innerWidth <= 760 ? 10 : 32;
    const width = Math.max(320, Math.min(1180, window.innerWidth - gutter * 2));
    const maxHeight = Math.max(300, window.innerHeight - top - 24);
    panel.style.top = `${top}px`;
    panel.style.left = '50%';
    panel.style.transform = 'translateX(-50%)';
    panel.style.width = `${width}px`;
    panel.style.maxHeight = `${maxHeight}px`;
    const embedWrap = panel.querySelector('#biggyMyradarEmbedWrap');
    const iframe = panel.querySelector('#biggyMyradarIframe');
    if (!embedWrap || embedWrap.hidden) return;
    const head = panel.querySelector('.biggy-nowcoast-dialog-head');
    const status = panel.querySelector('#biggyMyradarStatus');
    const chrome = (head?.offsetHeight || 0) + (status?.offsetHeight || 0) + 28;
    const embedH = Math.max(260, Math.min(380, maxHeight - chrome));
    embedWrap.style.height = `${embedH}px`;
    if (iframe) iframe.style.height = '100%';
    syncIframeSrcHeight(iframe, lastEmbedIframeUrl, lastEmbedTimeControl, embedWrap);
  }

  function bindResizeLayout(panel) {
    if (resizeLayoutHandler) return;
    resizeLayoutHandler = () => {
      if (dialogEl && !dialogEl.hidden) layoutMyradarPanel(panel);
    };
    global.addEventListener('resize', resizeLayoutHandler);
  }

  function ensureDialog() {
    if (dialogEl) return dialogEl;
    const host = document.getElementById('mainChat') || document.body;
    dialogEl = document.createElement('div');
    dialogEl.id = 'biggyMyradarBackdrop';
    dialogEl.className = 'biggy-nowcoast-backdrop biggy-nowcoast-below-rail biggy-myradar-backdrop';
    dialogEl.hidden = true;
    dialogEl.innerHTML =
      '<section class="biggy-nowcoast-dialog biggy-myradar-dialog" role="dialog" aria-modal="true" aria-label="MyRadar Gulf map">' +
      '<header class="biggy-nowcoast-dialog-head">' +
      '<div class="biggy-nowcoast-dialog-kicker">ARGUS // MyRadar</div>' +
      '<h3 class="biggy-nowcoast-dialog-title">Gulf radar (MyRadar)</h3>' +
      '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyMyradarRefreshBtn">Refresh</button>' +
      '<button type="button" class="biggy-nowcoast-close-btn" id="biggyMyradarCloseBtn">Close</button>' +
      '</header>' +
      '<p class="biggy-nowcoast-status" id="biggyMyradarStatus"></p>' +
      '<div class="biggy-myradar-embed-wrap" id="biggyMyradarEmbedWrap" hidden>' +
      '<iframe class="biggy-myradar-iframe" id="biggyMyradarIframe" title="MyRadar Gulf embed" loading="lazy"></iframe>' +
      '</div>' +
      '<div class="biggy-myradar-fallback" id="biggyMyradarFallback" hidden></div>' +
      '</section>';
    host.appendChild(dialogEl);
    dialogEl.querySelector('#biggyMyradarCloseBtn')?.addEventListener('click', close);
    dialogEl.querySelector('#biggyMyradarRefreshBtn')?.addEventListener('click', () => {
      refreshEmbedData({ manual: true });
    });
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && dialogEl && !dialogEl.hidden) close();
    });
    return dialogEl;
  }

  function setStatus(text, kind) {
    const node = dialogEl?.querySelector('#biggyMyradarStatus');
    if (!node) return;
    node.textContent = String(text || '');
    node.className = 'biggy-nowcoast-status' + (kind ? ` is-${kind}` : '');
  }

  function wireNowcoastFallback(fallback, nativeOk) {
    fallback.innerHTML =
      '<p id="biggyMyradarFallbackLead"></p>'
      + '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyMyradarOpenNowcoast">Open NOAA NowCast in ARGUS</button>'
      + (nativeOk
        ? '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyMyradarLaunchInstalled">Launch installed MyRadar (this Mac)</button>'
        : '')
      + '<p class="biggy-nowcoast-layer-time">NowCast uses the same in-GUI NOAA map on every device. '
      + (nativeOk
        ? 'Installed MyRadar opens only on localhost at the machine running this WebUI.'
        : 'Installed-app launch is not available from this browser session.') + '</p>';
    fallback.querySelector('#biggyMyradarOpenNowcoast')?.addEventListener('click', () => {
      if (global.ArgusMyradarDialog && typeof global.ArgusMyradarDialog.close === 'function') {
        global.ArgusMyradarDialog.close();
      }
      if (typeof global.__biggyOpenArgusNowcoastInGui === 'function') {
        global.__biggyOpenArgusNowcoastInGui();
      } else {
        setStatus('NowCast map is loading — try the weather card NowCast button.', 'warn');
      }
    });
    if (nativeOk) {
      fallback.querySelector('#biggyMyradarLaunchInstalled')?.addEventListener('click', () => {
        launchInstalledApp();
      });
    }
  }

  function launchInstalledApp() {
    setStatus('Requesting installed MyRadar…', 'loading');
    return fetch(NATIVE_LAUNCH_URL, {
      method: 'POST',
      credentials: 'same-origin',
      headers: { Accept: 'application/json', 'Content-Type': 'application/json' },
      body: '{}',
    })
      .then((r) => r.json().catch(() => ({})).then((payload) => ({ ok: r.ok, payload })))
      .then(({ ok, payload }) => {
        const status = String(payload && payload.status || '');
        if (ok && payload && payload.ok && status === 'launch_requested') {
          setStatus(
            'Launch requested — MyRadar should open in its saved window (not verified here).',
            '',
          );
          return true;
        }
        if (status === 'forbidden' || status === 'localhost_gui_only') {
          setStatus('Installed MyRadar launch is only available from localhost on this Mac.', 'warn');
          return false;
        }
        if (status === 'app_not_found') {
          setStatus('MyRadar.app was not found at /Applications/MyRadar.app.', 'error');
          return false;
        }
        setStatus(
          `Could not request MyRadar launch (${status || 'unknown'}).`,
          'error',
        );
        return false;
      })
      .catch((err) => {
        setStatus(`MyRadar launch failed: ${err && err.message || err}`, 'error');
        return false;
      });
  }

  function close() {
    invalidateDialogSession();
    if (dialogEl) dialogEl.hidden = true;
    const iframe = dialogEl?.querySelector('#biggyMyradarIframe');
    if (iframe) iframe.src = 'about:blank';
    lastEmbedIframeUrl = null;
    lastEmbedTimeControl = null;
    const focus = lastFocusEl;
    lastFocusEl = null;
    if (focus && typeof focus.focus === 'function') focus.focus();
  }

  function showFallback(payload, leadText) {
    stopAutoRefreshTimer();
    const embedWrap = dialogEl.querySelector('#biggyMyradarEmbedWrap');
    const fallback = dialogEl.querySelector('#biggyMyradarFallback');
    if (embedWrap) embedWrap.hidden = true;
    if (fallback) {
      fallback.hidden = false;
      const nativeOk = clientAllowsNativeMyradarLaunch(!!(payload && payload.native_launch_available));
      wireNowcoastFallback(fallback, nativeOk);
      const lead = fallback.querySelector('#biggyMyradarFallbackLead');
      if (lead) lead.textContent = String(leadText || '');
    }
  }

  function applyEmbedPayload(payload, panel, session) {
    if (session !== dialogSessionId || !isDialogOpen()) return false;
    const embedWrap = dialogEl.querySelector('#biggyMyradarEmbedWrap');
    const fallback = dialogEl.querySelector('#biggyMyradarFallback');
    const iframe = dialogEl.querySelector('#biggyMyradarIframe');
    const keyConfigured = !!(payload && payload.embed_key_configured);
    const probeRejected = !!(payload && payload.embed_rejected);
    if (payload && payload.iframe_url && iframe && !probeRejected) {
      if (fallback) fallback.hidden = true;
      embedWrap.hidden = false;
      lastEmbedIframeUrl = String(payload.iframe_url);
      lastEmbedTimeControl = payload.time_control || null;
      layoutMyradarPanel(panel);
      iframe.setAttribute(
        'sandbox',
        'allow-scripts allow-same-origin allow-forms',
      );
      const nextSrc = buildMyradarIframeSrc(
        lastEmbedIframeUrl,
        lastEmbedTimeControl,
        embedWrap,
      );
      if (iframe.src !== nextSrc) iframe.src = nextSrc;
      setStatus(timelinessStatusText(lastEmbedTimeControl), '');
      startAutoRefreshTimer();
      return true;
    }
    let lead;
    if (!payload) {
      lead = 'Could not reach the MyRadar embed service.';
    } else if (!keyConfigured) {
      lead = 'MyRadar MapBuilder embed is not configured on this server.';
    } else if (probeRejected) {
      lead = 'MyRadar could not load Gulf MRMS precipitation for this embed key.';
    } else if (!payload.iframe_url) {
      lead = 'Gulf MRMS precipitation is not available for this embed key.';
    } else {
      lead = 'MyRadar is temporarily unavailable.';
    }
    showFallback(payload, lead);
    setStatus('MyRadar is unavailable — use NOAA NowCast in ARGUS below.', 'warn');
    return false;
  }

  function fetchEmbedPayload() {
    return fetch(`${EMBED_URL}?probe=1`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((r) => (r.ok ? r.json() : null));
  }

  function refreshEmbedData({ manual }) {
    if (!isDialogOpen()) return Promise.resolve(false);
    const embedWrap = dialogEl?.querySelector('#biggyMyradarEmbedWrap');
    if (!embedWrap || embedWrap.hidden) return Promise.resolve(false);
    if (refreshInFlight) return Promise.resolve(false);
    const session = dialogSessionId;
    const panel = dialogEl.querySelector('.biggy-nowcoast-dialog');
    refreshInFlight = true;
    if (manual) setStatus('Refreshing Gulf radar…', 'loading');
    return fetchEmbedPayload()
      .then((payload) => {
        if (session !== dialogSessionId || !isDialogOpen()) return false;
        if (!payload || !payload.iframe_url || payload.embed_rejected) {
          if (manual) {
            setStatus(
              lastEmbedTimeControl
                ? `${timelinessStatusText(lastEmbedTimeControl)} (refresh failed — showing last load.)`
                : 'Could not refresh MyRadar — try again.',
              'warn',
            );
          }
          return false;
        }
        return applyEmbedPayload(payload, panel, session);
      })
      .catch((err) => {
        if (session !== dialogSessionId || !isDialogOpen()) return false;
        if (manual) {
          setStatus(
            `Refresh failed (${err && err.message || 'network error'}).`,
            'warn',
          );
        }
        return false;
      })
      .finally(() => {
        if (session === dialogSessionId) refreshInFlight = false;
      });
  }

  function open() {
    lastFocusEl = document.activeElement;
    invalidateDialogSession();
    const session = dialogSessionId;
    const backdrop = ensureDialog();
    const panel = backdrop.querySelector('.biggy-nowcoast-dialog');
    bindResizeLayout(panel);
    layoutMyradarPanel(panel);
    backdrop.hidden = false;
    setStatus('Loading MyRadar Gulf radar…', 'loading');
    return fetchEmbedPayload()
      .then((payload) => {
        if (session !== dialogSessionId || !isDialogOpen()) return false;
        return applyEmbedPayload(payload, panel, session);
      })
      .catch((err) => {
        if (session !== dialogSessionId || !isDialogOpen()) return false;
        setStatus(`MyRadar is unavailable (${err && err.message || 'network error'}).`, 'error');
        showFallback(null, 'Could not reach the MyRadar embed service.');
        return false;
      });
  }

  global.ArgusMyradarDialog = { open, close, GULF_CENTER };
}(typeof window !== 'undefined' ? window : globalThis));
