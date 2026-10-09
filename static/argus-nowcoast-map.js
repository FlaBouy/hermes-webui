/**
 * In-GUI Gulf nowCOAST map (Leaflet + NOAA WMS via same-origin proxy).
 * Large dialog below ARGUS top rail; layers in collapsible side panel.
 */
(function initArgusNowcoastMap(global) {
  'use strict';

  const CATALOG_URL = '/api/biggy/pa/nowcoast/catalog';
  const WMS_PROXY = '/api/biggy/pa/nowcoast/wms';
  const GULF_BOUNDS = [[19, -100], [32, -78]];
  const GULF_CENTER = [25.5, -89];
  const GULF_FIT_PADDING = [16, 16];

  const LAYER_DEFS = [
    { id: 'weather_radar:conus_base_reflectivity_mosaic', label: 'Radar (MRMS)', defaultOn: true, opacity: 0.88, timeKey: 'radar' },
    { id: 'satellite:goes_longwave_imagery', label: 'GOES satellite', defaultOn: false, opacity: 0.78, timeKey: 'satellite' },
    { id: 'tropical_cyclones:tropical_cyclone_track_forecast', label: 'TC track', defaultOn: true, opacity: 0.92, timeKey: false },
    { id: 'tropical_cyclones:tropical_cyclone_cone_of_uncertainty_forecast', label: 'TC cone', defaultOn: true, opacity: 0.5, timeKey: false },
    { id: 'tropical_cyclones:tropical_cyclone_watches_warnings', label: 'TC watches/warnings', defaultOn: true, opacity: 0.88, timeKey: false },
    { id: 'tropical_storm_surge:inundation', label: 'Storm surge', defaultOn: false, opacity: 0.72, timeKey: false },
    { id: 'alerts:watches_warnings_advisories', label: 'NWS alerts', defaultOn: false, opacity: 0.82, timeKey: false },
  ];

  let loadPromise = null;
  let dialogEl = null;
  let mapState = null;
  let playTimer = null;
  let playMs = 1200;
  let lastFocusEl = null;
  let sidePanelOpen = false;

  function resolveStatic(rel) {
    const path = String(rel || '').replace(/^static\//, '');
    const base = document.querySelector('base')?.getAttribute('href') || '/';
    try {
      return new URL(`static/${path}`, new URL(base, location.origin).href).href;
    } catch (_err) {
      return `${location.origin}/static/${path}`;
    }
  }

  function leafletCssUrl() {
    return resolveStatic('static/vendor/leaflet/1.9.4/leaflet.css');
  }

  function leafletJsUrl() {
    return resolveStatic('static/vendor/leaflet/1.9.4/leaflet.js');
  }

  function loadScriptOnce(src) {
    return new Promise((resolve, reject) => {
      if (global.L) {
        resolve();
        return;
      }
      const s = document.createElement('script');
      s.src = src;
      s.async = true;
      s.onload = () => resolve();
      s.onerror = reject;
      document.head.appendChild(s);
    });
  }

  function loadCssOnce(href) {
    if (document.querySelector(`link[data-argus-nowcoast="${href}"]`)) return;
    const l = document.createElement('link');
    l.rel = 'stylesheet';
    l.href = href;
    l.dataset.argusNowcoast = href;
    document.head.appendChild(l);
  }

  function ensureLeaflet() {
    if (!loadPromise) {
      loadPromise = Promise.resolve()
        .then(() => loadCssOnce(leafletCssUrl()))
        .then(() => loadScriptOnce(leafletJsUrl()));
    }
    return loadPromise;
  }

  function positionBelowTopRail(panel) {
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
  }

  function ensureDialog() {
    if (dialogEl) return dialogEl;
    const host = document.getElementById('mainChat') || document.body;
    dialogEl = document.createElement('div');
    dialogEl.id = 'biggyNowcoastBackdrop';
    dialogEl.className = 'biggy-nowcoast-backdrop biggy-nowcoast-below-rail';
    dialogEl.hidden = true;
    dialogEl.innerHTML =
      '<section class="biggy-nowcoast-dialog" id="biggyNowcoastDialog" role="dialog" aria-modal="true" aria-label="Gulf nowCOAST radar map">' +
      '<header class="biggy-nowcoast-dialog-head">' +
      '<div class="biggy-nowcoast-dialog-kicker">ARGUS // Gulf nowCOAST (NOAA WMS)</div>' +
      '<h3 class="biggy-nowcoast-dialog-title">Gulf radar &amp; hazards</h3>' +
      '<div class="biggy-nowcoast-head-actions">' +
      '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyNowcoastLayersBtn" data-testid="biggy-nowcoast-layers-toggle">Layers</button>' +
      '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyNowcoastGulfBtn">Gulf view</button>' +
      '<button type="button" class="biggy-nowcoast-tool-btn" id="biggyNowcoastRefreshBtn">Refresh data</button>' +
      '<button type="button" class="biggy-nowcoast-close-btn" id="biggyNowcoastCloseBtn" data-testid="biggy-nowcoast-close">Close</button>' +
      '</div></header>' +
      '<div class="biggy-nowcoast-body">' +
      '<aside class="biggy-nowcoast-sidepanel" id="biggyNowcoastSidepanel" hidden>' +
      '<div class="biggy-nowcoast-sidepanel-title">Layers &amp; legends</div>' +
      '<div class="biggy-nowcoast-layer-list" id="biggyNowcoastLayerList"></div>' +
      '</aside>' +
      '<div class="biggy-nowcoast-map-column">' +
      '<div class="biggy-nowcoast-map-wrap">' +
      '<div id="biggyNowcoastMap" class="biggy-nowcoast-map" data-testid="biggy-nowcoast-map"></div>' +
      '<div class="biggy-nowcoast-map-loading" id="biggyNowcoastMapLoading">Loading overlays…</div>' +
      '</div>' +
      '<div class="biggy-nowcoast-timebar" id="biggyNowcoastTimebar">' +
      '<button type="button" class="biggy-nowcoast-time-btn" id="biggyNowcoastPlayBtn">Play</button>' +
      '<input type="range" id="biggyNowcoastTimeSlider" min="0" max="0" value="0" aria-label="Radar time">' +
      '<select id="biggyNowcoastPlaySpeed" aria-label="Playback speed">' +
      '<option value="2000">0.5×</option><option value="1200" selected>1×</option><option value="600">2×</option>' +
      '</select>' +
      '<span class="biggy-nowcoast-frame-label" id="biggyNowcoastFrameLabel">—</span>' +
      '</div></div></div>' +
      '<p class="biggy-nowcoast-status" id="biggyNowcoastStatus"></p>' +
      '<div class="biggy-gulf-radar-links" id="biggyNowcoastOfficialLinks"></div>' +
      '</section>';
    host.appendChild(dialogEl);
    dialogEl.addEventListener('click', (ev) => {
      if (ev.target === dialogEl) closeDialog();
    });
    dialogEl.querySelector('#biggyNowcoastCloseBtn')?.addEventListener('click', closeDialog);
    document.addEventListener('keydown', (ev) => {
      if (ev.key === 'Escape' && dialogEl && !dialogEl.hidden) closeDialog();
    });
    window.addEventListener('resize', () => {
      if (dialogEl && !dialogEl.hidden) {
        positionBelowTopRail(dialogEl.querySelector('.biggy-nowcoast-dialog'));
        mapState?.map?.invalidateSize();
      }
    });
    return dialogEl;
  }

  function setStatus(text, kind) {
    const node = dialogEl?.querySelector('#biggyNowcoastStatus');
    if (!node) return;
    node.textContent = String(text || '');
    node.className = 'biggy-nowcoast-status' + (kind ? ` is-${kind}` : '');
  }

  function setLoading(active, message) {
    const node = dialogEl?.querySelector('#biggyNowcoastMapLoading');
    if (!node) return;
    if (message) node.textContent = message;
    node.hidden = !active;
  }

  function closeDialog() {
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
    }
    if (dialogEl) dialogEl.hidden = true;
    try {
      const closedEv = new CustomEvent('argus-nowcoast-closed');
      global.dispatchEvent(closedEv);
      if (global.document && global.document !== global) {
        global.document.dispatchEvent(closedEv);
      }
    } catch (_err) {
      /* ignore */
    }
    const focus = lastFocusEl;
    lastFocusEl = null;
    if (focus && typeof focus.focus === 'function') focus.focus();
  }

  function fetchCatalog(force) {
    const url = force ? `${CATALOG_URL}?refresh=1` : CATALOG_URL;
    return fetch(url, { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then((r) => (r.ok ? r.json() : null));
  }

  function catalogLayer(catalog, id) {
    const layers = catalog && Array.isArray(catalog.layers) ? catalog.layers : [];
    return layers.find((row) => row && row.id === id) || null;
  }

  function pickNearestTime(values, targetIso) {
    if (!values || !values.length) return '';
    if (!targetIso) return values[values.length - 1];
    const target = Date.parse(targetIso);
    if (Number.isNaN(target)) return values[values.length - 1];
    let best = values[values.length - 1];
    let bestDiff = Infinity;
    values.forEach((v) => {
      const d = Math.abs(Date.parse(v) - target);
      if (d < bestDiff) {
        bestDiff = d;
        best = v;
      }
    });
    return best;
  }

  function fitGulfBounds(map, padding) {
    if (!map) return;
    map.fitBounds(GULF_BOUNDS, { padding: padding || GULF_FIT_PADDING });
  }

  function layerTimes(catalog, timeKey) {
    if (!timeKey) return [];
    const id = timeKey === 'satellite'
      ? 'satellite:goes_longwave_imagery'
      : 'weather_radar:conus_base_reflectivity_mosaic';
    const meta = catalogLayer(catalog, id);
    const values = meta && meta.time && Array.isArray(meta.time.values) ? meta.time.values : [];
    return values;
  }

  const WMS_PANE = 'nowcoastWms';

  function validTimeParam(value) {
    const t = String(value || '').trim();
    if (!t || t.toLowerCase() === 'undefined' || t.toLowerCase() === 'null') return '';
    return t;
  }

  function formatCentral(iso) {
    const t = validTimeParam(iso);
    if (!t) return '';
    try {
      return new Date(t).toLocaleString('en-US', {
        timeZone: 'America/Chicago',
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        hour: 'numeric',
        minute: '2-digit',
        timeZoneName: 'short',
      });
    } catch (_err) {
      return t;
    }
  }

  function sanitizeWmsTileUrl(url) {
    return String(url || '')
      .replace(/([?&])(TIME|time)=undefined(&|$)/gi, '$1')
      .replace(/[?&]$/, '');
  }

  function buildWmsLayer(layerId, opts) {
    const wmsOptions = {
      layers: layerId,
      format: 'image/png',
      transparent: true,
      version: '1.1.1',
      srs: 'EPSG:3857',
      opacity: opts.opacity,
      pane: WMS_PANE,
      updateWhenIdle: true,
      updateWhenZooming: false,
    };
    const selectedTime = validTimeParam(opts.time);
    if (selectedTime) wmsOptions.time = selectedTime;
    const layer = global.L.tileLayer.wms(WMS_PROXY, wmsOptions);
    if (layer.wmsParams) {
      if (!selectedTime) {
        delete layer.wmsParams.time;
        delete layer.wmsParams.TIME;
      }
    }
    const baseGetTileUrl = layer.getTileUrl.bind(layer);
    layer.getTileUrl = function tileUrl(coords) {
      return sanitizeWmsTileUrl(baseGetTileUrl(coords));
    };
    layer.on('tileload', (ev) => {
      if (!mapState) return;
      const img = ev.tile;
      const ok = !!(img && img.complete && img.naturalWidth > 0);
      if (ok) {
        mapState.layerTileOk[layerId] = (mapState.layerTileOk[layerId] || 0) + 1;
      } else {
        mapState.layerErrors[layerId] = (mapState.layerErrors[layerId] || 0) + 1;
      }
      updateOverlayStatus();
    });
    layer.on('tileerror', () => {
      if (!mapState) return;
      mapState.layerErrors[layerId] = (mapState.layerErrors[layerId] || 0) + 1;
      updateOverlayStatus();
    });
    return layer;
  }

  function countWmsTiles() {
    const pane = mapState?.map?.getPane(WMS_PANE)
      || dialogEl?.querySelector('.leaflet-nowcoastWms-pane');
    if (!pane) return { total: 0, valid: 0 };
    const imgs = pane.querySelectorAll('img.leaflet-tile');
    let valid = 0;
    imgs.forEach((img) => {
      if (img.complete && img.naturalWidth > 0) valid += 1;
    });
    return { total: imgs.length, valid };
  }

  function updateOverlayStatus() {
    if (!mapState) return;
    const radarTime = mapState.frameTimes.radar || '';
    const satTime = mapState.frameTimes.satellite || '';
    const parts = [];
    if (radarTime) parts.push(`Radar ${formatCentral(radarTime)}`);
    if (satTime) parts.push(`Satellite ${formatCentral(satTime)}`);
    const failing = [];
    LAYER_DEFS.forEach((def) => {
      if (!mapState.enabled[def.id]) return;
      const ok = mapState.layerTileOk[def.id] || 0;
      const err = mapState.layerErrors[def.id] || 0;
      if (err > 0 && ok === 0) failing.push(def.label);
    });
    if (failing.length) parts.push(`Not loading: ${failing.join(', ')}`);
    else if ((mapState.layerTileOk['weather_radar:conus_base_reflectivity_mosaic'] || 0) > 0) {
      parts.push('NOAA overlays active');
    }
    let kind = '';
    if (failing.length) kind = 'warn';
    if (failing.includes('Radar (MRMS)') && failing.length === LAYER_DEFS.filter((d) => mapState.enabled[d.id]).length) {
      kind = 'error';
    }
    setStatus(parts.join(' · ') || 'Waiting for NOAA map tiles…', kind);
    const { valid } = countWmsTiles();
    if (valid > 0) setLoading(false);
  }

  function replaceTimeLayer(state, def, timeIso) {
    const layer = state.wmsLayers[def.id];
    if (!layer) return;
    state.map.removeLayer(layer);
    const replOpts = { opacity: layer.options.opacity };
    const t = validTimeParam(timeIso);
    if (t) replOpts.time = t;
    const repl = buildWmsLayer(def.id, replOpts);
    state.wmsLayers[def.id] = repl;
    state.layerErrors[def.id] = 0;
    if (state.enabled[def.id]) repl.addTo(state.map);
  }

  function applyFrame(state, index) {
    const radarTimes = layerTimes(state.catalog, 'radar');
    if (!radarTimes.length) return;
    const idx = Math.max(0, Math.min(radarTimes.length - 1, index));
    state.timeIndex = idx;
    const radarT = radarTimes[idx];
    const satTimes = layerTimes(state.catalog, 'satellite');
    const satT = pickNearestTime(satTimes, radarT);
    state.frameTimes = { radar: radarT, satellite: satT };
    const slider = dialogEl.querySelector('#biggyNowcoastTimeSlider');
    const label = dialogEl.querySelector('#biggyNowcoastFrameLabel');
    if (slider) slider.value = String(idx);
    if (label) label.textContent = `Radar ${radarT}${satT ? ` · Sat ${satT}` : ''}`;
    LAYER_DEFS.forEach((def) => {
      if (def.timeKey === 'radar') replaceTimeLayer(state, def, radarT);
      if (def.timeKey === 'satellite') replaceTimeLayer(state, def, satT);
    });
    updateLayerTimeLabels(state);
    updateOverlayStatus();
  }

  function toggleSidePanel(force) {
    const panel = dialogEl?.querySelector('#biggyNowcoastSidepanel');
    const body = dialogEl?.querySelector('.biggy-nowcoast-body');
    if (!panel || !body) return;
    sidePanelOpen = typeof force === 'boolean' ? force : !sidePanelOpen;
    panel.hidden = !sidePanelOpen;
    body.classList.toggle('is-sidepanel-open', sidePanelOpen);
    mapState?.map?.invalidateSize();
  }

  function layerFrameTimeLabel(def, state) {
    if (!def.timeKey) return '';
    const iso = state.frameTimes[def.timeKey];
    const local = formatCentral(iso);
    return local ? `Frame: ${local}` : '';
  }

  function updateLayerTimeLabels(state) {
    const list = dialogEl?.querySelector('#biggyNowcoastLayerList');
    if (!list) return;
    LAYER_DEFS.forEach((def) => {
      if (!def.timeKey) return;
      const row = list.querySelector(`[data-layer-id="${def.id}"]`);
      const ts = row?.querySelector('.biggy-nowcoast-layer-time');
      if (ts) ts.textContent = layerFrameTimeLabel(def, state);
    });
  }

  function buildLayerPanel(state) {
    const list = dialogEl.querySelector('#biggyNowcoastLayerList');
    if (!list) return;
    list.innerHTML = '';
    LAYER_DEFS.forEach((def) => {
      const meta = catalogLayer(state.catalog, def.id);
      const row = document.createElement('div');
      row.className = 'biggy-nowcoast-layer-row';
      row.dataset.layerId = def.id;
      const cb = document.createElement('input');
      cb.type = 'checkbox';
      cb.disabled = !!(meta && meta.available === false);
      cb.checked = !!state.enabled[def.id] && !cb.disabled;
      cb.addEventListener('change', () => {
        if (cb.disabled) return;
        state.enabled[def.id] = cb.checked;
        const layer = state.wmsLayers[def.id];
        if (!layer) return;
        if (cb.checked) layer.addTo(state.map);
        else state.map.removeLayer(layer);
      });
      const label = document.createElement('label');
      label.textContent = def.label + (meta && meta.available === false ? ' (unavailable)' : '');
      label.prepend(cb);
      const op = document.createElement('input');
      op.type = 'range';
      op.min = '15';
      op.max = '100';
      op.value = String(Math.round((def.opacity || 0.8) * 100));
      op.className = 'biggy-nowcoast-opacity';
      op.addEventListener('input', () => {
        const layer = state.wmsLayers[def.id];
        if (layer) layer.setOpacity(Number(op.value) / 100);
      });
      row.appendChild(label);
      row.appendChild(op);
      if (meta && meta.legend_url) {
        const leg = document.createElement('img');
        leg.className = 'biggy-nowcoast-legend-full';
        leg.src = meta.legend_url;
        leg.alt = `${def.label} legend`;
        row.appendChild(leg);
      }
      if (def.timeKey) {
        const ts = document.createElement('div');
        ts.className = 'biggy-nowcoast-layer-time';
        ts.textContent = layerFrameTimeLabel(def, state);
        row.appendChild(ts);
      }
      list.appendChild(row);
    });
  }

  function startPlayback(state) {
    const radarTimes = layerTimes(state.catalog, 'radar');
    const playBtn = dialogEl.querySelector('#biggyNowcoastPlayBtn');
    if (playTimer) {
      clearInterval(playTimer);
      playTimer = null;
      if (playBtn) playBtn.textContent = 'Play';
      return;
    }
    if (radarTimes.length < 2) return;
    if (playBtn) playBtn.textContent = 'Pause';
    playTimer = setInterval(() => {
      const next = (state.timeIndex + 1) % radarTimes.length;
      applyFrame(state, next);
    }, playMs);
  }

  function wireTimeControls(state) {
    const radarTimes = layerTimes(state.catalog, 'radar');
    const slider = dialogEl.querySelector('#biggyNowcoastTimeSlider');
    const playBtn = dialogEl.querySelector('#biggyNowcoastPlayBtn');
    const speedSel = dialogEl.querySelector('#biggyNowcoastPlaySpeed');
    if (slider) {
      slider.max = String(Math.max(0, radarTimes.length - 1));
      slider.disabled = radarTimes.length < 2;
      slider.oninput = () => applyFrame(state, Number(slider.value));
    }
    if (playBtn) playBtn.onclick = () => startPlayback(state);
    if (speedSel) {
      speedSel.onchange = () => {
        playMs = Number(speedSel.value || 1200);
        if (playTimer) {
          startPlayback(state);
          startPlayback(state);
        }
      };
    }
    if (radarTimes.length) applyFrame(state, radarTimes.length - 1);
    else setStatus('No radar TIME dimension in catalog.', 'error');
  }

  function wireOfficialLinks(vm) {
    const links = dialogEl.querySelector('#biggyNowcoastOfficialLinks');
    if (!links) return;
    links.innerHTML = '';
    (vm && Array.isArray(vm.official_links) ? vm.official_links : []).forEach((item) => {
      if (!item || !item.url) return;
      const a = document.createElement('a');
      a.className = 'biggy-gulf-radar-official-link';
      a.href = String(item.url);
      a.target = '_blank';
      a.rel = 'noopener noreferrer';
      a.textContent = String(item.label || 'NOAA nowCOAST (external)');
      links.appendChild(a);
    });
  }

  function wireChrome(state, vm) {
    dialogEl.querySelector('#biggyNowcoastLayersBtn')?.addEventListener('click', () => toggleSidePanel());
    dialogEl.querySelector('#biggyNowcoastGulfBtn')?.addEventListener('click', () => {
      fitGulfBounds(state.map);
    });
    dialogEl.querySelector('#biggyNowcoastRefreshBtn')?.addEventListener('click', () => {
      setLoading(true, 'Refreshing NOAA catalog…');
      open({ radarVm: vm, forceCatalog: true, restoreFocus: false });
    });
  }

  function initMap(vm, catalog) {
    const mapNode = dialogEl.querySelector('#biggyNowcoastMap');
    if (!mapNode) return null;
    if (mapState?.map) {
      mapState.map.remove();
      mapState = null;
    }
    setLoading(true, 'Loading map and NOAA overlays…');
    if (global.L.Icon && global.L.Icon.Default) {
      global.L.Icon.Default.mergeOptions({
        iconUrl: resolveStatic('static/vendor/leaflet/1.9.4/images/marker-icon.png'),
        iconRetinaUrl: resolveStatic('static/vendor/leaflet/1.9.4/images/marker-icon-2x.png'),
        shadowUrl: resolveStatic('static/vendor/leaflet/1.9.4/images/marker-shadow.png'),
      });
    }
    const map = global.L.map(mapNode, {
      center: GULF_CENTER,
      zoom: 6,
      minZoom: 4,
      maxZoom: 12,
      zoomSnap: 0.25,
      zoomDelta: 0.25,
    });
    if (!map.getPane(WMS_PANE)) {
      map.createPane(WMS_PANE);
    }
    const wmsPane = map.getPane(WMS_PANE);
    if (wmsPane) wmsPane.style.zIndex = '450';
    global.L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png', {
      maxZoom: 19,
      attribution: '&copy; OpenStreetMap',
    }).addTo(map);
    fitGulfBounds(map);

    const enabled = {};
    const wmsLayers = {};
    const layerTileOk = {};
    const layerErrors = {};
    const radarTimes = layerTimes(catalog, 'radar');
    const radarT = radarTimes.length ? radarTimes[radarTimes.length - 1] : '';
    const satT = pickNearestTime(layerTimes(catalog, 'satellite'), radarT);
    const frameTimes = { radar: radarT, satellite: satT };

    LAYER_DEFS.forEach((def) => {
      const meta = catalogLayer(catalog, def.id);
      enabled[def.id] = def.defaultOn && !(meta && meta.available === false);
      if (meta && meta.available === false) return;
      const buildOpts = { opacity: def.opacity };
      if (def.timeKey === 'radar' && radarT) buildOpts.time = radarT;
      if (def.timeKey === 'satellite' && satT) buildOpts.time = satT;
      const layer = buildWmsLayer(def.id, buildOpts);
      wmsLayers[def.id] = layer;
      layerTileOk[def.id] = 0;
      layerErrors[def.id] = 0;
      if (enabled[def.id]) layer.addTo(map);
    });

    const state = {
      map,
      catalog,
      vm,
      enabled,
      wmsLayers,
      layerTileOk,
      layerErrors,
      frameTimes,
      timeIndex: 0,
    };
    mapState = state;
    buildLayerPanel(state);
    wireTimeControls(state);
    wireOfficialLinks(vm);
    wireChrome(state, vm);
    map.invalidateSize();
    global.setTimeout(() => {
      updateOverlayStatus();
      const { valid } = countWmsTiles();
      if (valid === 0) {
        setStatus('NOAA overlays did not load. Try Refresh data or toggle layers.', 'error');
        setLoading(false);
      }
    }, 6000);
    return state;
  }

  function open(options) {
    const opts = options && typeof options === 'object' ? options : {};
    const vm = opts.radarVm || opts;
    const shouldOpen = () => {
      if (typeof opts.shouldOpen !== 'function') return true;
      return !!opts.shouldOpen();
    };
    if (opts.restoreFocus !== false) {
      lastFocusEl = document.activeElement;
    }
    return ensureLeaflet()
      .then(() => {
        if (!shouldOpen()) return false;
        const backdrop = ensureDialog();
        const panel = backdrop.querySelector('.biggy-nowcoast-dialog');
        positionBelowTopRail(panel);
        backdrop.hidden = false;
        toggleSidePanel(false);
        setStatus('Loading NOAA layer catalog…', 'loading');
        setLoading(true, 'Loading NOAA layer catalog…');
        return fetchCatalog(!!opts.forceCatalog);
      })
      .then((catalog) => {
        if (catalog === false) return false;
        if (!shouldOpen()) return false;
        if (!catalog || catalog.ok === false) {
          setStatus('Catalog unavailable from NOAA GetCapabilities.', 'error');
          setLoading(false);
          return false;
        }
        initMap(vm, catalog);
        return true;
      })
      .catch((err) => {
        setStatus(`Map failed: ${err && err.message || err}`, 'error');
        setLoading(false);
        return false;
      });
  }

  global.ArgusNowcoastMap = {
    open,
    close: closeDialog,
    CATALOG_URL,
    WMS_PROXY,
  };
}(typeof window !== 'undefined' ? window : globalThis));
