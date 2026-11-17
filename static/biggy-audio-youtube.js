(() => {
  'use strict';

  const VIDEO_ID = /^[A-Za-z0-9_-]{11}$/;
  const HOSTS = new Set(['youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtu.be']);
  const DASHBOARD_URL = '/static/biggy-youtube-dashboard.json?v=dashboard-candidate-1';
  const EXPECTED_REFRESH_MS = 6 * 60 * 60 * 1000;
  const IN_VIEW_REFRESH_MS = 5 * 60 * 1000;
  const FETCH_TIMEOUT_MS = 12 * 1000;
  let refreshDashboard = null;

  function parseYouTubeId(value) {
    const raw = String(value || '').trim();
    if (!raw) throw new Error('Paste a YouTube video link.');
    let url;
    try { url = new URL(raw); } catch (_) { throw new Error('Enter a complete YouTube video link.'); }
    if (url.protocol !== 'https:' || url.username || url.password || url.port || !HOSTS.has(url.hostname.toLowerCase())) {
      throw new Error('Use an HTTPS link from youtube.com or youtu.be.');
    }
    const host = url.hostname.toLowerCase();
    const parts = url.pathname.split('/').filter(Boolean);
    let id = '';
    if (host === 'youtu.be' || host === 'www.youtu.be') id = parts.length === 1 ? parts[0] : '';
    else if (url.pathname === '/watch') id = url.searchParams.get('v') || '';
    else if ((parts[0] === 'embed' || parts[0] === 'shorts' || parts[0] === 'live') && parts.length === 2) id = parts[1];
    if (!VIDEO_ID.test(id)) throw new Error('That link does not contain a valid YouTube video ID.');
    return id;
  }

  function validateDashboard(payload) {
    if (!payload || payload.schema !== 1 || !Array.isArray(payload.channels) || payload.channels.length !== 12) {
      throw new Error('Subscription data is unavailable.');
    }
    const keys = new Set();
    for (const item of payload.channels) {
      if (!item || typeof item.key !== 'string' || keys.has(item.key)) throw new Error('Subscription data is invalid.');
      keys.add(item.key);
      if (item.video_id && !VIDEO_ID.test(item.video_id)) throw new Error('Subscription data is invalid.');
      if (item.thumbnail && !item.thumbnail.startsWith('/static/biggy-youtube-thumbnails/')) throw new Error('Subscription data is invalid.');
    }
    return payload;
  }

  function dashboardAge(payload, at = Date.now()) {
    const generated = Date.parse(payload?.generated_at || '');
    return { generated, stale: !Number.isFinite(generated) || at - generated > EXPECTED_REFRESH_MS };
  }

  globalThis.BiggyYouTube = Object.freeze({
    parseYouTubeId,
    validateDashboard,
    dashboardAge,
    refresh: () => refreshDashboard ? refreshDashboard() : Promise.resolve()
  });
  if (typeof document === 'undefined') return;

  const form = document.getElementById('youtube-form');
  const input = document.getElementById('youtube-url');
  const unload = document.getElementById('youtube-unload');
  const status = document.getElementById('youtube-status');
  const stage = document.getElementById('youtube-stage');
  const dashboard = document.getElementById('youtube-dashboard');
  const subscriptions = document.getElementById('youtube-subscriptions');
  const refreshState = document.getElementById('youtube-refresh-state');
  if (!form || !input || !unload || !status || !stage || !dashboard || !subscriptions || !refreshState) return;
  let lastPayload = null;
  let requestInFlight = false;
  let lastRenderSignature = '';

  function setStatus(message, state = '') {
    status.textContent = message;
    if (state) status.dataset.state = state;
    else delete status.dataset.state;
  }

  function showDashboard() {
    dashboard.hidden = false;
    stage.hidden = true;
  }

  function clearPlayer() {
    stage.replaceChildren();
    unload.disabled = true;
    showDashboard();
    setStatus('Choose a subscription or paste a YouTube link.');
  }

  function loadVideoId(id, title = 'YouTube video', restriction = '') {
    if (!VIDEO_ID.test(id)) return;
    const frame = document.createElement('iframe');
    frame.title = title;
    frame.src = `https://www.youtube-nocookie.com/embed/${encodeURIComponent(id)}?autoplay=0&controls=1`;
    frame.referrerPolicy = 'strict-origin-when-cross-origin';
    frame.allow = 'accelerometer; encrypted-media; gyroscope; picture-in-picture; web-share';
    frame.allowFullscreen = true;
    stage.replaceChildren(frame);
    dashboard.hidden = true;
    stage.hidden = false;
    unload.disabled = false;
    setStatus(restriction || 'Use the YouTube controls to start playback.', restriction ? 'warning' : '');
  }

  function dateText(value) {
    const parsed = new Date(value);
    if (!Number.isFinite(parsed.getTime())) return 'Date unavailable';
    return parsed.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
  }

  function renderCard(item) {
    const article = document.createElement('article');
    article.className = 'subscription-card';
    article.dataset.channel = item.key;
    const needsConfirmation = item.identity_status === 'needs-owner-intent-confirmation';
    const playable = Boolean(item.video_id && item.thumbnail && !needsConfirmation);

    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'subscription-thumbnail';
    button.disabled = !playable;
    button.setAttribute('aria-label', playable ? `Load ${item.title} from ${item.label}` : `${item.label} needs identity confirmation`);
    if (item.thumbnail) {
      const image = document.createElement('img');
      image.src = item.thumbnail;
      image.alt = '';
      image.loading = 'lazy';
      image.decoding = 'async';
      button.append(image);
    }
    if (playable) {
      button.addEventListener('click', () => {
        input.value = item.watch_url || `https://www.youtube.com/watch?v=${item.video_id}`;
        const availability = item.availability || {};
        const restriction = availability.classification === 'public-provider-restricted'
          ? `YouTube reports a provider restriction: ${availability.reason || availability.status}. No bypass was attempted.` : '';
        loadVideoId(item.video_id, `${item.label}: ${item.title}`, restriction);
      });
    }

    const copy = document.createElement('div');
    copy.className = 'subscription-copy';
    const channel = document.createElement('div');
    channel.className = 'subscription-channel';
    channel.textContent = item.label;
    const title = document.createElement('div');
    title.className = 'subscription-title';
    title.textContent = item.title || 'Latest upload unavailable';
    const meta = document.createElement('div');
    meta.className = 'subscription-meta';
    meta.textContent = item.published ? dateText(item.published) : 'Not yet verified';
    copy.append(channel, title, meta);
    if (needsConfirmation || item.displayStale || item.error) {
      const badge = document.createElement('div');
      badge.className = `subscription-state ${needsConfirmation ? 'needs-confirmation' : 'stale'}`;
      badge.textContent = needsConfirmation ? 'Identity needs confirmation' : 'Last known · refresh overdue';
      copy.append(badge);
    }
    article.append(button, copy);
    return article;
  }

  function asOfText(payload) {
    const age = dashboardAge(payload);
    if (!Number.isFinite(age.generated)) return 'As-of time unavailable';
    const value = new Date(age.generated).toLocaleString(undefined, {
      month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit'
    });
    return `${age.stale ? 'Refresh overdue · ' : ''}As of ${value}`;
  }

  function applyDashboard(payload) {
    const scrollTop = subscriptions.scrollTop;
    const age = dashboardAge(payload);
    const displayChannels = payload.channels.map((item) => ({
      ...item,
      displayStale: Boolean(item.stale || age.stale)
    }));
    const signature = JSON.stringify(displayChannels.map((item) => [
      item.key, item.video_id, item.title, item.published, item.thumbnail,
      item.displayStale, item.error, item.identity_status, item.availability
    ]));
    if (signature !== lastRenderSignature) {
      const focusedChannel = document.activeElement?.closest?.('.subscription-card')?.dataset.channel || '';
      subscriptions.replaceChildren(...displayChannels.map(renderCard));
      subscriptions.scrollTop = scrollTop;
      if (focusedChannel) {
        subscriptions.querySelector(`.subscription-card[data-channel="${CSS.escape(focusedChannel)}"] .subscription-thumbnail`)
          ?.focus({ preventScroll: true });
        subscriptions.scrollTop = scrollTop;
      }
      lastRenderSignature = signature;
    }
    dashboard.dataset.stale = String(age.stale || displayChannels.some((item) => item.displayStale));
    const stale = displayChannels.filter((item) => item.displayStale).length;
    refreshState.textContent = `${asOfText(payload)}${stale ? ` · ${stale} last known` : ''}`;
    lastPayload = payload;
    if (stage.hidden) setStatus('Choose a subscription or paste a YouTube link.');
  }

  async function loadDashboard() {
    if (requestInFlight) return;
    requestInFlight = true;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), FETCH_TIMEOUT_MS);
    try {
      const response = await fetch(DASHBOARD_URL, {
        cache: 'no-store', credentials: 'same-origin', signal: controller.signal
      });
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const payload = validateDashboard(await response.json());
      applyDashboard(payload);
    } catch (_) {
      dashboard.dataset.stale = 'true';
      if (lastPayload) {
        refreshState.textContent = `Refresh failed · showing last known · ${asOfText(lastPayload)}`;
        if (stage.hidden) setStatus('Subscription refresh failed. Showing the last known cards; manual links still work.', 'error');
      } else {
        subscriptions.replaceChildren();
        refreshState.textContent = 'Refresh unavailable';
        if (stage.hidden) setStatus('Subscription cards could not be loaded. Manual YouTube links still work.', 'error');
      }
    } finally {
      clearTimeout(timeout);
      requestInFlight = false;
    }
  }
  refreshDashboard = loadDashboard;

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    let id;
    try { id = parseYouTubeId(input.value); }
    catch (error) { clearPlayer(); setStatus(error.message, 'error'); input.focus(); return; }
    loadVideoId(id);
  });
  unload.addEventListener('click', () => { clearPlayer(); input.focus(); });
  loadDashboard();
  setInterval(loadDashboard, IN_VIEW_REFRESH_MS);
})();
