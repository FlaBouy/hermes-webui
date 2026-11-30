/* Biggy Photometrics: original direct-light workspace. Calculations run in the browser; a CAD background (Visual IES)
   is line work read from a project drawing by the local GUI server (/api/biggy/projects/cad/*). No remote services. */
(function () {
  'use strict';
  const memories = new Map();
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const clone = value => JSON.parse(JSON.stringify(value));
  const CAD_API = '/api/biggy/projects', CAD_UNITS = { in: 0.0254, ft: 0.3048, mm: 0.001, cm: 0.01, m: 1 };
  // A CAD background is kept as a reference to the project drawing plus how it is placed; the line work is fetched, never stored.
  function cleanCad(c) {
    if (!c || typeof c !== 'object') return null;
    const text = (v, max) => typeof v === 'string' && v.length > 0 && v.length <= max;
    if (!text(c.rel, 600) || !text(c.name, 600) || !text(c.space, 255)) return null;
    if (![c.toM, c.ox, c.oy].every(Number.isFinite) || !(c.toM > 0)) return null;
    const win = Array.isArray(c.window) && c.window.length === 4 && c.window.every(Number.isFinite) && c.window[2] > c.window[0] && c.window[3] > c.window[1] ? c.window.slice() : null;
    return { rel: c.rel, name: c.name, space: c.space, key: typeof c.key === 'string' ? c.key.slice(0, 64) : '', unit: Object.prototype.hasOwnProperty.call(CAD_UNITS, c.unit) ? c.unit : '', toM: c.toM, ox: c.ox, oy: c.oy, hidden: Array.isArray(c.hidden) ? c.hidden.filter(n => typeof n === 'string' && n.length <= 300).slice(0, 2000) : [], window: win };
  }
  async function cadRequest(url, body) {
    const r = await fetch(CAD_API + url, body === undefined ? { credentials: 'same-origin', cache: 'no-store' } : { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw Error(d.error || 'The GUI server refused the request (' + r.status + ').');
    return d;
  }
  function mount(root, options = {}) {
    const E = window.BiggyPhotometricsEngine;
    if (!root || !E) throw Error('Photometrics could not load. Close and try again.');
    const mode = options.mode === 'studio' ? 'studio' : 'quick';
    const scope = () => JSON.stringify([String(options.ownerId?.() || ''), String(options.profileId?.() || 'biggy'), String(options.sessionId?.() || '')]);
    const initialScope = scope(), owner = String(options.ownerId?.() || ''), sid = String(options.sessionId?.() || '');
    const key = 'biggy-photometrics:v1:' + initialScope;
    let disposed = false, unsubscribe, observer, result, selection = '', zoneId = '', action = 'select';
    let storageOK = !!(owner && sid && options.storage), storageMessage = '';
    let project = E.createQuickProject({ name: 'Untitled lighting study', length: 30, width: 20, mountingHeight: 10, workplaneHeight: 2.5, rows: 2, columns: 3, lumens: 1000, beamAngle: 60, units: 'ft', gridSpacing: 2.5 });
    const layoutOf = p => JSON.stringify([p.fixtures, p.zones, p.room || null, p.photometries]), defaultLayout = layoutOf(project);
    let restoredOutputUnits = 'fc';
    let quick = { count: 6, length: 30, width: 20, mountingHeight: 10, workplaneHeight: 2.5, rows: 2, columns: 3, lumens: 1000, beamAngle: 60, gridSpacing: 2.5, targetMin: 10, targetMax: 50 };
    let view = { zoom: 1, panX: 0, panY: 0, values: false, heatmap: false, grid: false, iso: false, yaw: -35, pitch: 30 };
    let probe = null;
    let cad = null, cadData = null, cadCache = null, cadBusy = 0, cadCorner = null;
    let drag = null, dragged = false, viewTimer = 0, isoHit = [];
    const undoStack = [], redoStack = [];
    const cadUI = {};
    function restore(raw) {
      const envelope = typeof raw === 'string' ? JSON.parse(raw) : raw;
      const p = E.validateProject(envelope.project);
      const candidate = envelope.view || {};
      project = p;
      if (envelope.quick && typeof envelope.quick === 'object') {
        for (const name of Object.keys(quick)) if (Number.isFinite(envelope.quick[name])) quick[name] = envelope.quick[name];
      }
      view = { zoom: Number.isFinite(candidate.zoom) ? Math.max(0.05, Math.min(400, candidate.zoom)) : 1, panX: Number.isFinite(candidate.panX) ? Math.max(-1e7, Math.min(1e7, candidate.panX)) : 0, panY: Number.isFinite(candidate.panY) ? Math.max(-1e7, Math.min(1e7, candidate.panY)) : 0, values: !!candidate.values, heatmap: candidate.heatmap === true, grid: candidate.grid === true, iso: candidate.iso === true, yaw: Number.isFinite(candidate.yaw) ? candidate.yaw % 360 : -35, pitch: Number.isFinite(candidate.pitch) ? Math.max(5, Math.min(89, candidate.pitch)) : 30 };
      restoredOutputUnits = envelope.outputUnits === 'lux' ? 'lux' : 'fc';
      zoneId = project.zones.some(z => z.id === envelope.zoneId) ? envelope.zoneId : project.zones[0]?.id || '';
      selection = project.fixtures.some(f => f.id === envelope.selection) ? envelope.selection : project.fixtures[0]?.id || '';
      cad = cleanCad(envelope.cad);
    }
    try {
      if (memories.has(key)) restore(memories.get(key));
      else { const raw = storageOK && options.storage.getItem(key); if (raw) restore(raw); }
    } catch (_) { storageMessage = 'Saved project could not be read. The working project is available in this tab.'; storageOK = false; }
    const shell = el('section', undefined, 'biggy-photometrics ' + (mode === 'studio' ? 'is-studio' : 'is-quick'));
    shell.setAttribute('aria-label', mode === 'studio' ? 'Visual IES workspace' : 'Luminous workspace');
    const toolbar = el('div', undefined, 'bp-toolbar');
    const nameInput = el('input'); nameInput.value = project.name; nameInput.maxLength = 160; nameInput.setAttribute('aria-label', 'Project name');
    const units = el('select'); units.setAttribute('aria-label', 'Length units');
    for (const [value, text] of [['ft', 'Feet'], ['m', 'Meters']]) { const o = el('option', text); o.value = value; units.append(o); }
    units.value = project.displayUnits;
    const outputUnits = el('select'); outputUnits.setAttribute('aria-label', 'Illuminance units');
    for (const [value, text] of [['fc', 'Foot-candles'], ['lux', 'Lux']]) { const o = el('option', text); o.value = value; outputUnits.append(o); }
    outputUnits.value = restoredOutputUnits;
    const storageNote = el('span', undefined, 'bp-muted');
    const status = el('p', '', 'bp-status'); status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    const assumption = el('p', 'Direct light only · Generic beams are estimates. IES results use supplied file intensities. Reflections, obstructions, daylight and glare are excluded.', 'bp-assumptions');
    const workspace = el('div', undefined, 'bp-layout'), side = el('aside', undefined, 'bp-sidebar'), drawing = el('section', undefined, 'bp-drawing');
    const stats = el('div', undefined, 'bp-stats'); stats.setAttribute('aria-label', 'Calculation results');
    const canvasWrap = el('div', undefined, 'bp-canvas-wrap'), canvas = el('canvas'); canvas.setAttribute('aria-label', 'Lighting plan and illuminance heat map. Select fixtures with the drawing or fixture list.'); canvas.tabIndex = 0;
    const legend = el('p', '', 'bp-legend'), drawTools = el('div', undefined, 'bp-toolbar');
    const probeReadout = el('p', 'Select Photometric grid to inspect calculated sample points.', 'bp-probe'); probeReadout.setAttribute('role', 'status');
    canvasWrap.append(canvas); drawing.append(stats, drawTools, canvasWrap, probeReadout, legend);
    workspace.append(side, drawing);
    function current() { return !disposed && scope() === initialScope; }
    function say(message, error = false) { if (disposed) return; status.textContent = message; status.classList.toggle('is-error', error); }
    function guard() { if (!current()) throw Error('Conversation or owner changed. Close and reopen Photometrics.'); }
    function button(text, fn, parent = toolbar) {
      const b = el('button', text); b.type = 'button';
      b.addEventListener('click', () => { try { guard(); fn(); } catch (error) { say(error.message, true); } });
      parent.append(b); return b;
    }
    function persist(message) {
      guard();
      const envelope = { project: E.validateProject(project), quick: clone(quick), view: clone(view), outputUnits: outputUnits.value, zoneId, selection, cad: cad ? clone(cad) : null };
      memories.set(key, clone(envelope));
      if (memories.size > 24) memories.delete(memories.keys().next().value);
      if (storageOK) {
        try { options.storage.setItem(key, JSON.stringify(envelope)); }
        catch (_) { storageOK = false; storageMessage = 'Browser storage is unavailable. Working changes are kept only in this tab; export a project file to keep them.'; }
      }
      storageNote.textContent = storageMessage || (storageOK ? 'Autosaved in this browser · current owner and conversation' : 'Transient project · export to keep');
      if (message) say(message);
    }
    function commit(next, message) { guard(); const checked = E.validateProject(next); const calculated = E.calculate(checked); remember(); project = checked; result = calculated; probe = null; if(project.zones[0]){quick.gridSpacing=round(display(project.zones[0].spacing));if(quickFields.gridSpacing)quickFields.gridSpacing.value=quick.gridSpacing;} persist(); render(); if (message) say(message); }
    button('Save project', () => { persist(); say(storageOK ? 'Project saved in this browser for this owner and conversation.' : 'Working project retained in this tab. Export a project file for a durable copy.'); });
    button('Export JSON', () => {
      const data = E.serializeProject(project), blob = new Blob([data], { type: 'application/json' }), url = URL.createObjectURL(blob), a = el('a');
      a.href = url; a.download = (project.name.replace(/[^a-z0-9_-]/gi, '_').slice(0, 80) || 'photometrics') + '.json'; document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(url), 0); say('Project JSON exported.');
    });
    const projectFile = el('input'); projectFile.type = 'file'; projectFile.accept = '.json,application/json'; projectFile.hidden = true;
    button('Import project', () => projectFile.click()); toolbar.append(projectFile);
    projectFile.addEventListener('change', async () => {
      const file = projectFile.files?.[0]; if (!file) return;
      try { guard(); if (file.size > 4 * 1024 * 1024) throw Error('Project exceeds the 4 MiB limit.'); const text = await file.text(); guard(); const next = E.deserializeProject(text); commit(next, 'Imported project.'); units.value = project.displayUnits; nameInput.value = project.name; selection = project.fixtures[0]?.id || ''; zoneId = project.zones[0]?.id || ''; deriveQuick(); render(); }
      catch (error) { say('Import failed: ' + error.message + ' Existing project retained.', true); }
      finally { projectFile.value = ''; }
    });
    if (mode === 'quick') button('Open in Visual IES', () => { persist(); options.openStudio?.(); });
    toolbar.prepend(nameInput, units, outputUnits); toolbar.append(storageNote);
    shell.append(toolbar, assumption, status, workspace); root.append(shell);
    const quickFields = {}, fixtureFields = {}, zoneFields = {};
    function field(parent, label, value, name, { min, max, step = 'any', type = 'number' } = {}) {
      const wrap = el('label', label); const input = el('input'); input.type = type; input.value = value ?? ''; input.name = name; input.setAttribute('aria-label', label); if (type === 'number') { input.step = step; if (min !== undefined) input.min = min; if (max !== undefined) input.max = max; } wrap.append(input); parent.append(wrap); return input;
    }
    function numeric(fields, key) { const n = Number(fields[key].value); if (fields[key].value.trim() === '' || !Number.isFinite(n)) throw Error('Enter a valid ' + fields[key].getAttribute('aria-label') + '.'); return n; }
    const meters = value => project.displayUnits === 'ft' ? E.feetToMeters(value) : value;
    const display = value => project.displayUnits === 'ft' ? E.metersToFeet(value) : value;
    const round = value => Number(value.toFixed(3));
    // Zonal cavities: a zone has a floor elevation and a work plane above it; a fixture assigned to a zone lights only that zone.
    const floorOf = z => (z && z.floor) || 0;
    const zoneOf = f => f.zoneId === undefined ? null : project.zones.find(z => z.id === f.zoneId) || null;
    const activeZone = () => project.zones.find(z => z.id === zoneId) || project.zones[0];
    const inActive = f => f.zoneId === undefined || f.zoneId === zoneId;
    const leveled = () => project.zones.length > 1 || project.zones.some(z => z.floor !== undefined) || project.fixtures.some(f => f.zoneId !== undefined);
    const zoneBrief = z => { const r = result?.zones.find(r => r.id === z.id), lux = outputUnits.value === 'lux'; return z.name + (r && project.zones.length > 1 ? ' · avg ' + (lux ? r.stats.avgLux : r.stats.avgFc).toFixed(1) + (lux ? ' lux' : ' fc') : ''); };
    function setZone(id) { zoneId = id; probe = null; if (!project.fixtures.some(f => f.id === selection && inActive(f))) selection = ''; persist(); render(); }
    function deriveQuick() {
      if (project.room) { quick.length = round(display(project.room.length)); quick.width = round(display(project.room.width)); quick.mountingHeight = round(display(project.fixtures[0]?.z || project.room.height)); }
      const z = project.zones[0]; if (z) { quick.workplaneHeight = round(display(z.z)); quick.gridSpacing = round(display(z.spacing)); }
      const p = project.photometries.find(p => p.kind === 'generic'); if (p) { quick.lumens = p.lumens; quick.beamAngle = p.beamAngle; }
    }
    function heading(text) { side.append(el('h3', text)); }
    function makeQuick() {
      heading('Room layout');
      const form = el('form', undefined, 'bp-form');
      const defs = [['Room length', 'length', 0.1, 10000], ['Room width', 'width', 0.1, 10000], ['Fixture height above floor', 'mountingHeight', 0.1, 1000], ['Work-plane height above floor', 'workplaneHeight', 0, 999], ['Fixture rows', 'rows', 1, 128, 1], ['Total fixtures', 'count', 1, 128, 1], ['Lumens per fixture', 'lumens', 1, 10000000], ['Beam angle (degrees)', 'beamAngle', 1, 179], ['Grid spacing', 'gridSpacing', 0.05, 1000], ['Target minimum', 'targetMin', 0, 1000000], ['Target maximum', 'targetMax', 0, 1000000]];
      for (const [label, key, min, max, step] of defs) quickFields[key] = field(form, label, quick[key], key, { min, max, step: step || 'any' });
      const count = el('output', '', 'bp-muted'); count.setAttribute('aria-label', 'Quick fixture count');
      function updateCount() { count.textContent = Number(quickFields.count.value) + ' fixtures · ' + units.value + ' dimensions · ' + outputUnits.value + ' targets'; }
      form.addEventListener('input', updateCount); updateCount();
      form.append(count);
      const apply = el('button', 'Calculate room layout'); apply.type = 'submit'; form.append(apply);
      form.addEventListener('submit', event => {
        event.preventDefault(); try {
          guard(); const values = {}; for (const key of Object.keys(quickFields)) values[key] = numeric(quickFields, key);
          if (values.targetMin < 0 || values.targetMax < values.targetMin) throw Error('Target maximum must be at least target minimum.');
          const next = E.createQuickProject({ ...values, units: units.value, name: nameInput.value.trim() || 'Untitled lighting study' });
          quick = values; selection = ''; zoneId = next.zones[0]?.id || ''; view = { ...view, zoom: 1, panX: 0, panY: 0 }; commit(next, 'Room layout calculated.');
        } catch (error) { say(error.message, true); }
      });
      side.append(form, el('p', 'Calculate room layout replaces the working layout with evenly spaced generic fixtures. Open Visual IES to keep and edit individual placements.', 'bp-muted'));
    }
    const library = el('select'); library.setAttribute('aria-label', 'Fixture photometry');
    const fixtureList = el('select'); fixtureList.setAttribute('aria-label', 'Fixture selection');
    const zoneList = el('select'); zoneList.setAttribute('aria-label', 'Calculation zone');
    function makeStudio() {
      makeCad();
      heading('Fixture library'); side.append(library);
      const ies = el('input'); ies.type = 'file'; ies.accept = '.ies,text/plain'; ies.hidden = true; side.append(ies);
      button('Import IES', () => ies.click(), side);
      ies.addEventListener('change', async () => {
        const file = ies.files?.[0]; if (!file) return;
        try { guard(); if (file.size > 1024 * 1024) throw Error('IES exceeds the 1 MiB limit.'); const text = await file.text(); guard(); const parsed = E.parseIES(text, { name: file.name }); const id = uniqueId('p', project.photometries); commit({ ...project, photometries: [...project.photometries, { ...parsed, id }] }, 'IES imported. Select it, then add a fixture.'); library.value = id; }
        catch (error) { say('IES import failed: ' + error.message + ' Existing project retained.', true); }
        finally { ies.value = ''; }
      });
      const generic = el('details'); generic.append(el('summary', 'Add generic photometry'));
      const genericForm = el('form', undefined, 'bp-form');
      const gn = field(genericForm, 'Generic name', 'Generic beam', 'genericName', { type: 'text' });
      const gl = field(genericForm, 'Generic lumens', 1000, 'genericLumens', { min: 1 });
      const gb = field(genericForm, 'Generic beam angle', 60, 'genericBeam', { min: 1, max: 179 });
      const ga = el('button', 'Add generic'); ga.type = 'submit'; genericForm.append(ga); generic.append(genericForm); side.append(generic);
      genericForm.addEventListener('submit', event => { event.preventDefault(); try { guard(); const id = uniqueId('p', project.photometries); commit({ ...project, photometries: [...project.photometries, { id, kind: 'generic', name: gn.value.trim() || 'Generic beam', lumens: Number(gl.value), beamAngle: Number(gb.value) }] }, 'Generic photometry added.'); library.value = id; } catch (e) { say(e.message, true); } });
      heading('Fixture placement and aiming'); side.append(fixtureList);
      fixtureList.addEventListener('change', () => { selection = fixtureList.value; renderFixture(); paint(); });
      const form = el('form', undefined, 'bp-form');
      for (const [label, key, min, max] of [['X position', 'x', -10000, 10000], ['Y position', 'y', -10000, 10000], ['Fixture height above floor', 'z', 0.01, 10000], ['Yaw (degrees)', 'yaw', -360, 360], ['Tilt from down (degrees)', 'tilt', 0, 180], ['Light multiplier', 'multiplier', 0, 100]]) fixtureFields[key] = field(form, label, 0, key, { min, max });
      const apply = el('button', 'Apply fixture'); apply.type = 'submit'; form.append(apply); side.append(form);
      form.addEventListener('submit', event => { event.preventDefault(); try {
        guard(); const original = project.fixtures.find(f => f.id === selection); if (!original) throw Error('Select a fixture first.'); const f = { ...original, photometryId: library.value };
        for (const key of Object.keys(fixtureFields)) { const n = numeric(fixtureFields, key); f[key] = ['x', 'y', 'z'].includes(key) ? meters(n) : n; } f.z += floorOf(zoneOf(f));
        commit({ ...project, fixtures: project.fixtures.map(item => item.id === f.id ? f : item) }, 'Fixture updated.');
      } catch (error) { say(error.message, true); } });
      const row = el('div', undefined, 'bp-button-row'); side.append(row);
      button('Add fixture', () => {
        const z = project.zones.find(z => z.id === zoneId) || project.zones[0], id = uniqueId('f', project.fixtures);
        const assign = leveled(), next = { id, photometryId: library.value, x: z.x + z.width / 2, y: z.y + z.length / 2, z: assign ? Math.max(floorOf(z) + 3.048, z.z + 0.3048) : Math.max(...project.zones.map(z => z.z)) + meters(10), yaw: 0, tilt: 0, multiplier: 1 }; if (assign) next.zoneId = z.id;
        selection = id; commit({ ...project, fixtures: [...project.fixtures, next] }, 'Fixture added at the zone center. Set position and aim, or use Move selected.');
      }, row);
      button('Delete selected', () => { if (!selection) throw Error('Select a fixture first.'); const remaining = project.fixtures.filter(f => f.id !== selection); selection = ''; commit({ ...project, fixtures: remaining }, 'Fixture deleted.'); }, row);
      const help = el('p', 'Yaw 0° aims toward +X; positive yaw turns toward +Y. Tilt 0° points straight down. Fixture height is above its zone floor.', 'bp-muted'); side.append(help);
      heading('Calculation zones'); side.append(zoneList); zoneList.addEventListener('change', () => { try { guard(); setZone(zoneList.value); } catch (e) { say(e.message, true); } });
      const zoneForm = el('form', undefined, 'bp-form');
      zoneFields.name = field(zoneForm, 'Zone name', '', 'zoneName', { type: 'text' });
      for (const [label, key, min] of [['Zone X', 'x', -10000], ['Zone Y', 'y', -10000], ['Zone width', 'width', 0.1], ['Zone length', 'length', 0.1], ['Floor elevation', 'floor', -10000], ['Work plane above floor', 'z', 0], ['Zone grid spacing', 'spacing', 0.05]]) zoneFields[key] = field(zoneForm, label, 1, key, { min });
      const za = el('button', 'Apply zone'); za.type = 'submit'; zoneForm.append(za); side.append(zoneForm);
      zoneForm.addEventListener('submit', event => { event.preventDefault(); try {
        const original = project.zones.find(z => z.id === zoneId); if (!original) throw Error('Select a zone.'); const z = { ...original, name: zoneFields.name.value.trim() || 'Zone' };
        for (const key of Object.keys(zoneFields).filter(k => k !== 'name')) z[key] = meters(numeric(zoneFields, key));
        z.z += z.floor; const lift = z.floor - floorOf(original), moved = lift ? project.fixtures.map(f => f.zoneId === z.id ? { ...f, z: f.z + lift } : f) : project.fixtures; if (original.floor === undefined && z.floor === 0) delete z.floor;
        commit({ ...project, fixtures: moved, zones: project.zones.map(item => item.id === z.id ? z : item) }, 'Zone updated.');
      } catch (error) { say(error.message, true); } });
      const zr = el('div', undefined, 'bp-button-row'); side.append(zr);
      button('Add zone', () => {
        const id = uniqueId('z', project.zones), base = activeZone(), was = zoneId, first = project.zones[0].id;
        const zones = project.zones.map(z => z.floor === undefined ? { ...z, floor: Math.min(0, z.z) } : z), fixtures = project.fixtures.map(f => f.zoneId === undefined ? { ...f, zoneId: first } : f);
        try { zoneId = id; selection = ''; commit({ ...project, fixtures, zones: [...zones, { ...base, floor: floorOf(base), id, name: 'Zone ' + (project.zones.length + 1) }] }, 'Zone added. Set its floor elevation and work plane, then Apply zone.'); }
        catch (error) { zoneId = was; throw error; }
      }, zr);
      button('Delete zone', () => { if (project.zones.length <= 1) throw Error('Keep at least one calculation zone.'); const gone = zoneId, zs = project.zones.filter(z => z.id !== gone), kept = project.fixtures.filter(f => f.zoneId !== gone), n = project.fixtures.length - kept.length; try { zoneId = zs[0].id; selection = ''; commit({ ...project, zones: zs, fixtures: kept }, n ? 'Zone deleted with its ' + n + ' fixtures.' : 'Zone deleted.'); } catch (error) { zoneId = gone; throw error; } }, zr);
    }
    // ---------- CAD background (Visual IES) ----------
    function cadBox() {                                   // what the plan fits to: the windowed area, else where the line work is
      if (!cad || !cadData) return null; const b = cad.window || cadData.focus;
      return [(b[0] - cad.ox) * cad.toM, (b[1] - cad.oy) * cad.toM, (b[2] - cad.ox) * cad.toM, (b[3] - cad.oy) * cad.toM];
    }
    function cadNote() {
      if (!cadUI.note) return;
      if (!cad) { cadUI.note.textContent = 'No drawing imported.'; return; }
      if (!cadData) { cadUI.note.textContent = cad.name.split('/').pop() + ' · not loaded'; return; }
      const parts = [cad.name.split('/').pop(), cad.space, cadData.prims.length + ' lines', 'units ' + (cad.unit || cadData.units.name || 'in')];
      if (!cad.unit && !cadData.units.to_m) parts.push('drawing has no units set: inches assumed');
      if (cadData.truncated) parts.push('too heavy: part of the line work was left out');
      else if (cadData.text !== 'full' || cadData.hatch !== 'full') parts.push('heavy drawing: ' + (cadData.text === 'full' ? '' : cadData.text === 'boxes' ? 'text as boxes, ' : 'no text, ') + (cadData.hatch === 'outline' ? 'hatching as outlines' : cadData.hatch === 'none' ? 'no hatching' : 'full hatching'));
      cadUI.note.textContent = parts.join(' · ');
    }
    function renderCad() {
      cadNote(); if (!cadUI.layers) return;
      for (const b of [cadUI.windowButton, cadUI.wholeButton, cadUI.originButton, cadUI.zoneButton, cadUI.removeButton]) b.disabled = !(cad && cadData);
      cadUI.wholeButton.disabled = !(cad && cadData && cad.window); cadUI.removeButton.disabled = !cad;
      cadUI.unit.value = cad?.unit || ''; cadUI.unitWrap.hidden = !(cad && cadData); cadUI.spaceWrap.hidden = !(cad && cadData && cadData.spaces.length > 1);
      cadUI.layers.hidden = !(cad && cadData); cadUI.layerList.replaceChildren();
      if (!cad || !cadData) return;
      const hidden = new Set(cad.hidden);
      cadUI.layerSummary.textContent = 'Layers · ' + (cadData.layers.length - cadData.layers.filter(n => hidden.has(n)).length) + ' of ' + cadData.layers.length + ' shown';
      for (const name of cadData.layers.slice().sort((a, b) => a.localeCompare(b))) {
        const row = el('label', undefined, 'bp-cad-layer'), box = el('input'); box.type = 'checkbox'; box.checked = !hidden.has(name);
        box.addEventListener('change', () => { try { guard(); const h = new Set(cad.hidden); if (box.checked) h.delete(name); else h.add(name); cad = { ...cad, hidden: [...h] }; persist(); renderCad(); paint(); } catch (e) { say(e.message, true); } });
        row.append(box, el('span', name)); cadUI.layerList.append(row);
      }
    }
    function setCadData(d) {
      if (!d || !Array.isArray(d.prims) || !Array.isArray(d.layers) || !Array.isArray(d.focus) || d.focus.length !== 4) throw Error('The drawing line work could not be used.');
      const n = d.prims.length, bb = new Float64Array(n * 4);
      for (let i = 0; i < n; i++) { const pts = d.prims[i][2]; let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity; for (let j = 0; j < pts.length; j += 2) { const x = pts[j], y = pts[j + 1]; if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; } bb[i * 4] = x0; bb[i * 4 + 1] = y0; bb[i * 4 + 2] = x1; bb[i * 4 + 3] = y1; }
      cadData = { prims: d.prims, bb, layers: d.layers.map(l => String(l.name)), focus: d.focus.map(Number), spaces: Array.isArray(d.spaces) ? d.spaces.map(String) : ['Model'], units: d.units || {}, text: d.text || 'full', hatch: d.hatch || 'full', truncated: !!d.truncated };
      cadCache = null;
    }
    // Read (or reuse) a project drawing and show it. fresh = a new import; otherwise the saved placement is kept.
    async function loadCad(ref, fresh) {
      const token = ++cadBusy, short = ref.name.split('/').pop();
      try {
        say('Reading ' + short + '…'); let cleared = false;
        let r = await cadRequest('/cad/start', { rel: ref.rel, name: ref.name, space: ref.space }); const began = Date.now();
        while (r.state === 'running') {
          if (Date.now() - began > 20 * 60 * 1000) throw Error('reading the drawing took more than 20 minutes.');
          await new Promise(done => setTimeout(done, 1000));
          if (disposed || token !== cadBusy) return;
          r = await cadRequest('/cad/status?job=' + encodeURIComponent(r.job));
          if (disposed || token !== cadBusy) return;
          if (r.state === 'running') say('Reading ' + short + '… ' + (r.elapsed || 0) + ' s');
        }
        if (r.state !== 'done') throw Error(r.error || 'the drawing could not be read.');
        const d = await cadRequest('/cad/linework?rel=' + encodeURIComponent(ref.rel) + '&key=' + encodeURIComponent(r.key));
        if (disposed || token !== cadBusy) return; guard();
        setCadData(d);
        const natural = Number.isFinite(d.units?.to_m) && d.units.to_m > 0 ? d.units.to_m : CAD_UNITS.in;
        if (fresh) { remember(); cad = { rel: ref.rel, name: ref.name, space: d.space || ref.space, key: r.key, unit: '', toM: natural, ox: cadData.focus[0], oy: cadData.focus[1], hidden: [], window: null }; view = { ...view, zoom: 1, panX: 0, panY: 0 }; cleared = clearDefaultLayout(); }
        else cad = { ...cad, key: r.key, toM: cad.unit ? CAD_UNITS[cad.unit] : natural, hidden: cad.hidden.filter(n => cadData.layers.includes(n)) };
        if (cadUI.space) { cadUI.space.replaceChildren(); for (const name of cadData.spaces) { const o = el('option', name === 'Model' ? 'Model space' : 'Sheet: ' + name); o.value = name; cadUI.space.append(o); } cadUI.space.value = cad.space; }
        persist(); render(); say(fresh ? 'Imported ' + short + '. Lower-left is X 0, Y 0.' + (cleared ? ' Default layout cleared; the zone covers the drawing.' : '') + ' Window area works on one part of it.' : 'CAD background loaded.');
      } catch (error) { if (!disposed && token === cadBusy) { say('CAD import failed: ' + error.message + (fresh ? ' Nothing was changed.' : ''), true); cadNote(); } }
    }
    // A drawing import replaces the starting sample layout (never one that has been changed) with an empty plan and one zone over the drawing.
    function clearDefaultLayout() {
      if (layoutOf(project) !== defaultLayout) return false;
      try {
        const b = cadBox(), z = project.zones[0], width = b[2] - b[0], length = b[3] - b[1];
        const next = { ...project, fixtures: [], zones: [{ ...z, name: 'Drawing area', floor: 0, x: b[0], y: b[1], width, length, spacing: Math.max(z.spacing, Math.sqrt(width * length / 4000)) }] }; delete next.room;
        const checked = E.validateProject(next), calculated = E.calculate(checked);
        project = checked; result = calculated; selection = ''; zoneId = checked.zones[0].id; probe = null; return true;
      } catch (_) { return false; }
    }
    function cadClick(world) {
      const dx = world.x / cad.toM + cad.ox, dy = world.y / cad.toM + cad.oy;
      if (action === 'cadorigin') { remember(); cad = { ...cad, ox: dx, oy: dy }; action = 'select'; persist(); render(); say('Origin set. That point is now X 0, Y 0.'); return; }
      if (!cadCorner) { cadCorner = [dx, dy]; say('Now click the opposite corner of the area.'); return; }
      const x0 = Math.min(cadCorner[0], dx), y0 = Math.min(cadCorner[1], dy), x1 = Math.max(cadCorner[0], dx), y1 = Math.max(cadCorner[1], dy); cadCorner = null;
      if (!(x1 > x0) || !(y1 > y0)) { say('Pick two different corners.', true); return; }
      remember(); cad = { ...cad, window: [x0, y0, x1, y1], ox: x0, oy: y0 }; action = 'select'; view = { ...view, zoom: 1, panX: 0, panY: 0 }; persist(); render(); say('Area set. Its lower-left corner is now X 0, Y 0.');
    }
    function paintCad(ctx, w, h, dpr, scale, cx, cy) {
      if (!cad || !cadData) return;
      const key = [w, h, dpr, scale, cx, cy, cad.ox, cad.oy, cad.toM, cad.key, (cad.window || []).join(','), cad.hidden.join('\u0001')].join('|');
      if (drag && drag.moved && cadCache && cadCache.key === key) { ctx.drawImage(cadCache.canvas, view.panX - cadCache.panX, view.panY - cadCache.panY, w, h); return; }
      if (!cadCache || cadCache.key !== key || cadCache.panX !== view.panX || cadCache.panY !== view.panY) {
        const off = document.createElement('canvas'); off.width = Math.max(1, Math.round(w * dpr)); off.height = Math.max(1, Math.round(h * dpr));
        const c = off.getContext('2d'); c.scale(dpr, dpr); c.lineWidth = 0.7; c.strokeStyle = '#2d363b'; c.lineJoin = 'round';
        const k = cad.toM * scale, bx = w / 2 + view.panX - (cad.ox * cad.toM + cx) * scale, by = h / 2 + view.panY + (cad.oy * cad.toM + cy) * scale;
        let vx0 = -bx / k, vx1 = (w - bx) / k, vy0 = (by - h) / k, vy1 = by / k;      // the part of the drawing on screen, in drawing units
        if (cad.window) { const q = cad.window; vx0 = Math.max(vx0, q[0]); vy0 = Math.max(vy0, q[1]); vx1 = Math.min(vx1, q[2]); vy1 = Math.min(vy1, q[3]); c.beginPath(); c.rect(q[0] * k + bx, by - q[3] * k, (q[2] - q[0]) * k, (q[3] - q[1]) * k); c.clip(); }
        const off_layers = new Set(cad.hidden.map(n => cadData.layers.indexOf(n))), prims = cadData.prims, bb = cadData.bb, small = 0.35 / k;
        c.beginPath();
        for (let i = 0; i < prims.length; i++) {
          const o = i * 4; if (bb[o] > vx1 || bb[o + 2] < vx0 || bb[o + 1] > vy1 || bb[o + 3] < vy0) continue;
          const p = prims[i]; if (off_layers.has(p[0])) continue;
          if (bb[o + 2] - bb[o] < small && bb[o + 3] - bb[o + 1] < small) continue;   // smaller than a third of a pixel
          const pts = p[2]; c.moveTo(pts[0] * k + bx, by - pts[1] * k);
          for (let j = 2; j < pts.length; j += 2) c.lineTo(pts[j] * k + bx, by - pts[j + 1] * k);
          if (p[1]) c.closePath();
        }
        c.stroke(); cadCache = { key, panX: view.panX, panY: view.panY, canvas: off };
      }
      ctx.drawImage(cadCache.canvas, 0, 0, w, h);
    }
    function makeCad() {
      heading('CAD background');
      const labeled = (label, node) => { const wrap = el('label', label, 'bp-cad-field'); node.setAttribute('aria-label', label); wrap.append(node); side.append(wrap); return wrap; };
      const option = (select, value, text) => { const o = el('option', text); o.value = value; o.title = text; select.append(o); return o; };
      const folderOf = name => name.includes('/') ? name.slice(0, name.lastIndexOf('/')) : '';
      const projectSelect = el('select'), folderSelect = el('select'), filter = el('input'), drawingList = el('select');
      filter.type = 'search'; filter.placeholder = 'Part of the drawing name'; drawingList.size = 8; drawingList.className = 'bp-cad-list';
      labeled('Project', projectSelect); labeled('Folder', folderSelect); labeled('Find', filter); labeled('Drawing', drawingList);
      const row = el('div', undefined, 'bp-button-row'); side.append(row);
      const doImport = () => { if (!projectSelect.value || !drawingList.value) throw Error('Pick a project and a drawing first.'); loadCad({ rel: projectSelect.value, name: drawingList.value, space: 'Model' }, true); };
      const importButton = button('Import CAD', doImport, row);
      let drawings = [], listNote = 'Pick a project';
      function showDrawings() {
        const folder = folderSelect.value, words = filter.value.trim().toLowerCase().split(/\s+/).filter(Boolean), keep = drawingList.value;
        drawingList.replaceChildren();
        for (const d of drawings) {
          const where = folderOf(d.name); if (folder !== '*' && where !== folder) continue;
          const hay = d.name.toLowerCase(); if (!words.every(word => hay.includes(word))) continue;
          option(drawingList, d.name, d.name.split('/').pop() + (folder === '*' && where ? '  \u00b7  ' + where : ''));
        }
        if (!drawingList.options.length) option(drawingList, '', drawings.length ? 'No drawing matches' : listNote).disabled = true;
        if (keep && [...drawingList.options].some(o => o.value === keep)) drawingList.value = keep; else drawingList.selectedIndex = -1;
        importButton.disabled = !drawingList.value;
      }
      function showFolders() {
        const counts = new Map(); for (const d of drawings) counts.set(folderOf(d.name), (counts.get(folderOf(d.name)) || 0) + 1);
        folderSelect.replaceChildren(); option(folderSelect, '*', 'All folders (' + drawings.length + ')');
        for (const [name, n] of [...counts].sort((a, b) => a[0].localeCompare(b[0]))) option(folderSelect, name, (name || 'Top of project folder') + ' (' + n + ')');
        const mine = cad && cad.rel === projectSelect.value ? folderOf(cad.name) : null; folderSelect.value = mine !== null && counts.has(mine) ? mine : '*';
      }
      async function loadDrawings() {
        const rel = projectSelect.value; drawings = []; listNote = rel ? 'Loading drawings\u2026' : 'Pick a project'; filter.value = ''; showFolders(); showDrawings(); if (!rel) return;
        try { const d = await cadRequest('/cad/drawings?rel=' + encodeURIComponent(rel)); if (disposed || projectSelect.value !== rel) return;
          drawings = d.drawings; listNote = 'No drawings in this project'; showFolders(); showDrawings();
          if (cad && cad.rel === rel && drawings.some(x => x.name === cad.name)) { drawingList.value = cad.name; importButton.disabled = false; }
        } catch (error) { if (!disposed) { listNote = 'Drawings could not be listed'; showDrawings(); say('Drawings could not be listed: ' + error.message, true); } }
      }
      projectSelect.addEventListener('change', loadDrawings); folderSelect.addEventListener('change', showDrawings); filter.addEventListener('input', showDrawings);
      drawingList.addEventListener('change', () => { importButton.disabled = !drawingList.value; });
      drawingList.addEventListener('dblclick', () => { try { guard(); if (drawingList.value) doImport(); } catch (error) { say(error.message, true); } });
      option(projectSelect, '', 'Loading projects\u2026'); showFolders(); showDrawings();
      (async () => {
        try { const d = await cadRequest('/list'); if (disposed) return;
          projectSelect.replaceChildren(); option(projectSelect, '', d.projects.length ? 'Select a project' : 'No projects found');
          for (const p of d.projects) option(projectSelect, p.rel, (p.number || p.folder) + (p.description ? ' \u00b7 ' + p.description : p.title && p.title !== p.folder && p.title !== p.number ? ' \u00b7 ' + p.title : ''));
          if (cad && d.projects.some(p => p.rel === cad.rel)) projectSelect.value = cad.rel;
          await loadDrawings();
        } catch (error) { if (!disposed) { projectSelect.replaceChildren(); option(projectSelect, '', 'Projects could not be listed'); say('Projects could not be listed: ' + error.message, true); } }
      })();
      cadUI.windowButton = button('Window area', () => { action = 'cadwindow'; cadCorner = null; renderGridControls(); say('Click one corner of the area to work on.'); }, row); cadUI.windowButton.dataset.bpAction = 'cadwindow';
      cadUI.wholeButton = button('Whole drawing', () => { remember(); cad = { ...cad, window: null }; view = { ...view, zoom: 1, panX: 0, panY: 0 }; persist(); render(); say('Showing the whole drawing.'); }, row);
      cadUI.originButton = button('Set origin', () => { action = 'cadorigin'; renderGridControls(); say('Click the point on the drawing that should be X 0, Y 0.'); }, row); cadUI.originButton.dataset.bpAction = 'cadorigin';
      cadUI.zoneButton = button('Zone to drawing', () => {
        const b = cadBox(), z = project.zones.find(z => z.id === zoneId) || project.zones[0]; if (!b || !z) throw Error('Import a drawing first.');
        const width = b[2] - b[0], length = b[3] - b[1], spacing = Math.max(z.spacing, Math.sqrt(width * length / 4000));
        commit({ ...project, zones: project.zones.map(item => item.id === z.id ? { ...z, x: b[0], y: b[1], width, length, spacing } : item) }, 'Zone set to the drawing area.');
      }, row);
      cadUI.removeButton = button('Remove CAD', () => { remember(); cadBusy++; cad = null; cadData = null; cadCache = null; cadCorner = null; if (action === 'cadwindow' || action === 'cadorigin') action = 'select'; persist(); render(); say('CAD background removed. Fixtures and zones are unchanged.'); }, row);
      cadUI.space = el('select'); cadUI.spaceWrap = labeled('Model or sheet', cadUI.space); option(cadUI.space, 'Model', 'Model space');
      cadUI.space.addEventListener('change', () => { try { guard(); if (cad && cadUI.space.value !== cad.space) loadCad({ rel: cad.rel, name: cad.name, space: cadUI.space.value }, true); } catch (e) { say(e.message, true); } });
      cadUI.unit = el('select'); cadUI.unitWrap = labeled('Drawing units', cadUI.unit); for (const [value, text] of [['', 'As the drawing says'], ['in', 'Inches'], ['ft', 'Feet'], ['mm', 'Millimeters'], ['cm', 'Centimeters'], ['m', 'Meters']]) option(cadUI.unit, value, text);
      cadUI.unit.addEventListener('change', () => { try { guard(); if (!cad || !cadData) return; const unit = cadUI.unit.value, natural = Number.isFinite(cadData.units.to_m) && cadData.units.to_m > 0 ? cadData.units.to_m : CAD_UNITS.in; remember(); cad = { ...cad, unit, toM: unit ? CAD_UNITS[unit] : natural }; view = { ...view, zoom: 1, panX: 0, panY: 0 }; persist(); render(); say('Drawing units changed. Check the size against a known dimension.'); } catch (e) { say(e.message, true); } });
      cadUI.layers = el('details', undefined, 'bp-cad-layers'); cadUI.layerSummary = el('summary', 'Layers'); const tools = el('div', undefined, 'bp-button-row');
      button('All', () => { cad = { ...cad, hidden: [] }; persist(); renderCad(); paint(); }, tools); button('None', () => { cad = { ...cad, hidden: cadData.layers.slice() }; persist(); renderCad(); paint(); }, tools);
      cadUI.layerList = el('div', undefined, 'bp-cad-layer-list'); cadUI.layers.append(cadUI.layerSummary, tools, cadUI.layerList); side.append(cadUI.layers);
      cadUI.note = el('p', '', 'bp-muted'); side.append(cadUI.note);
    }
    // ---------- Undo / redo: project, CAD placement and selection ----------
    const snapshot = () => ({ project: clone(project), cad: cad ? clone(cad) : null, zoneId, selection });
    function remember() { undoStack.push(snapshot()); if (undoStack.length > 40) undoStack.shift(); redoStack.length = 0; renderUndo(); }
    function renderUndo() { if (cadUI.undoButton) { cadUI.undoButton.disabled = !undoStack.length; cadUI.redoButton.disabled = !redoStack.length; } }
    function applySnapshot(s) {
      const checked = E.validateProject(s.project), calculated = E.calculate(checked), before = cad;
      project = checked; result = calculated; probe = null; zoneId = s.zoneId; selection = s.selection; cadCorner = null; cadCache = null;
      if (action === 'cadwindow' || action === 'cadorigin') action = 'select';
      cad = s.cad ? clone(s.cad) : null;
      const sameDrawing = !!(cad && before && cadData && before.key === cad.key);
      if (!cad || !sameDrawing) { cadBusy++; cadData = null; }
      if (JSON.stringify(before) !== JSON.stringify(cad)) view = { ...view, zoom: 1, panX: 0, panY: 0 };
      persist(); render(); renderUndo();
      if (cad && !sameDrawing) loadCad(cad, false);
    }
    function undo() { if (!undoStack.length) throw Error('Nothing to undo.'); const now = snapshot(), back = undoStack.pop(); redoStack.push(now); applySnapshot(back); say('Undone.'); }
    function redo() { if (!redoStack.length) throw Error('Nothing to redo.'); const now = snapshot(), next = redoStack.pop(); undoStack.push(now); applySnapshot(next); say('Redone.'); }
    function uniqueId(prefix, items) { let n = 1; while (items.some(i => i.id === prefix + n)) n++; return prefix + n; }
    function optionsFor(select, items, value, label) { select.replaceChildren(); for (const item of items) { const option = el('option', label(item)); option.value = item.id; select.append(option); } if (items.some(i => i.id === value)) select.value = value; }
    function renderFixture() {
      const f = project.fixtures.find(f => f.id === selection);
      if (!f) { for (const input of Object.values(fixtureFields)) { input.disabled = true; input.value = ''; } return; }
      for (const [key, input] of Object.entries(fixtureFields)) { input.disabled = false; input.value = round(key === 'z' ? display(f.z - floorOf(zoneOf(f))) : ['x', 'y'].includes(key) ? display(f[key]) : f[key]); }
      library.value = f.photometryId; fixtureList.value = f.id;
    }
    function renderZone() {
      const z = project.zones.find(z => z.id === zoneId) || project.zones[0]; if (!z) return; zoneId = z.id;
      for (const [key, input] of Object.entries(zoneFields)) input.value = key === 'name' ? z.name : round(display(key === 'floor' ? floorOf(z) : key === 'z' ? z.z - floorOf(z) : z[key]));
      zoneList.value = zoneId;
    }
    button('Fit', () => { view.zoom = 1; view.panX = 0; view.panY = 0; paint(); persist(); }, drawTools);
    button('Zoom +', () => { if (transform) zoomAt(transform.w / 2, transform.h / 2, 1.3); persist(); }, drawTools);
    button('Zoom −', () => { if (transform) zoomAt(transform.w / 2, transform.h / 2, 1 / 1.3); persist(); }, drawTools);
    const heatButton = button('Heatmap', () => { view.heatmap = !view.heatmap; heatButton.setAttribute('aria-pressed', String(view.heatmap)); renderStats(); paint(); persist(); }, drawTools); heatButton.setAttribute('aria-pressed', String(view.heatmap));
    const gridControls = el('div', undefined, 'bp-grid-controls');
    const gridButton = button('Photometric grid', () => { view.grid = !view.grid; action = view.grid ? 'probe' : 'select'; renderGridControls(); renderProbe(); paint(); persist(); say(view.grid ? 'Click the plan to inspect the nearest calculated sample point. Fixture placement is unchanged.' : 'Photometric grid hidden.'); }, drawTools);
    const gridSpacing = field(gridControls, 'Maximum sample spacing', 1, 'gridSpacing', {min:0.001});
    button('Apply spacing', () => { const z = project.zones.find(z => z.id === zoneId) || project.zones[0]; const n = Number(gridSpacing.value); if (!Number.isFinite(n) || gridSpacing.value.trim() === '' || n <= 0) throw Error('Enter a positive sample spacing.'); const next = {...z, spacing:meters(n)}; const checked = E.validateProject({...project,zones:project.zones.map(item=>item.id===z.id?next:item)}); E.calculate(checked); if (z.id === project.zones[0]?.id) {quick.gridSpacing=n;if(quickFields.gridSpacing)quickFields.gridSpacing.value=n;} commit(checked,'Photometric grid recalculated.'); }, gridControls);
    const valuesButton = button('Point values', () => { view.values = !view.values; renderGridControls(); paint(); persist(); }, gridControls);
    const inspectButton = button('Inspect grid point', () => { action = 'probe'; renderGridControls(); say('Click the plan to inspect the nearest calculated sample point.'); }, gridControls);
    inspectButton.dataset.bpAction='probe'; const spacingNote = el('span', '', 'bp-muted'), valuesNote=el('span','','bp-muted'); gridControls.append(spacingNote,valuesNote); drawTools.after(gridControls);
    function renderGridControls() {
      for(const b of shell.querySelectorAll('[data-bp-action]'))b.setAttribute('aria-pressed',String(b.dataset.bpAction===action)); gridControls.hidden = !view.grid; gridButton.setAttribute('aria-pressed',String(view.grid)); valuesButton.setAttribute('aria-pressed',String(view.values));
      const z = project.zones.find(z=>z.id===zoneId)||project.zones[0], r = result?.zones.find(z=>z.id===zoneId)||result?.zones[0];
      if(z){gridSpacing.value=round(display(z.spacing));if(r)spacingNote.textContent=`${project.displayUnits} maximum · actual X ${round(display(z.width/(r.nx-1)))} / Y ${round(display(z.length/(r.ny-1)))} ${project.displayUnits} · ${r.points.length} points`;}
    }

    if (mode === 'studio') {
      const selectButton = button('Select fixture', () => { action = 'select'; selectButton.setAttribute('aria-pressed', 'true'); moveButton.setAttribute('aria-pressed', 'false'); renderGridControls();say('Click a fixture to select it.'); }, drawTools);
      const moveButton = button('Move selected', () => { if (!selection) throw Error('Select a fixture first.'); action = 'move'; selectButton.setAttribute('aria-pressed', 'false'); moveButton.setAttribute('aria-pressed', 'true'); renderGridControls();say('Click the drawing to move the selected fixture.'); }, drawTools);
      selectButton.dataset.bpAction='select';moveButton.dataset.bpAction='move';selectButton.setAttribute('aria-pressed',String(action==='select'));moveButton.setAttribute('aria-pressed',String(action==='move'));
      const isoButton = button('Isometric', () => { view = { ...view, iso: !view.iso, zoom: 1, panX: 0, panY: 0 }; isoButton.setAttribute('aria-pressed', String(view.iso)); if (view.iso && action !== 'select') { action = 'select'; renderGridControls(); } paint(); persist(); say(view.iso ? 'Isometric view of every zone. Click a zone to make it active. Fixtures are placed in plan.' : 'Plan view of the active zone.'); }, drawTools); isoButton.setAttribute('aria-pressed', String(view.iso));
      cadUI.undoButton = button('Undo', undo, drawTools); cadUI.redoButton = button('Redo', redo, drawTools); renderUndo();
      for (const [label, dx, dy] of [['Pan left', -40, 0], ['Pan right', 40, 0], ['Pan up', 0, -40], ['Pan down', 0, 40]]) button(label, () => { view.panX += dx; view.panY += dy; paint(); persist(); }, drawTools);
    }
    let transform = null;
    function renderStats() {
      stats.replaceChildren(); const r = result?.zones.find(z => z.id === zoneId) || result?.zones[0]; if (!r) return;
      const s = r.stats, lux = outputUnits.value === 'lux', unit = lux ? 'lux' : 'fc';
      const entries = [['Minimum', lux ? s.minLux : s.minFc], ['Average', lux ? s.avgLux : s.avgFc], ['Maximum', lux ? s.maxLux : s.maxFc], ['Min / Avg', s.uniformity, true], ['Max / Min', s.maxMinRatio, true]];
      for (const [name, value, ratio] of entries) { const cell = el('div'); cell.append(el('span', name), el('strong', value === null ? '—' : Number(value.toFixed(2)) + (ratio ? '' : ' ' + unit))); stats.append(cell); }
      const average = lux ? s.avgLux : s.avgFc;
      legend.textContent = `${r.fixtureCount ?? project.fixtures.length} fixtures · ${r.points.length} sample points · ${r.name} · ${unit}. ${view.heatmap ? 'Heatmap low → high.' : 'White plan view.'} Target ${quick.targetMin}–${quick.targetMax} ${unit}; average ${average < quick.targetMin ? 'below' : average > quick.targetMax ? 'above' : 'within'} target.`;
    }
    // ---------- Isometric view: every zone stacked at its elevation (deck, work plane, fixtures, cavity) ----------
    function cavityTop(z) { const tops = project.fixtures.filter(f => f.zoneId === z.id).map(f => f.z); return Math.max(z.z + 0.3, tops.length ? Math.max(...tops) : floorOf(z) + 3.048); }
    function paintIso(ctx, w, h) {
      const a = view.yaw * Math.PI / 180, e = view.pitch * Math.PI / 180, ca = Math.cos(a), sa = Math.sin(a), se = Math.sin(e), ce = Math.cos(e);
      const P = (x, y, z) => [x * ca - y * sa, (x * sa + y * ca) * se + z * ce];                 // right, up
      const zones = project.zones.slice().sort((p, q) => floorOf(p) - floorOf(q) || p.z - q.z), loose = project.fixtures.filter(f => f.zoneId === undefined);
      const cornersOf = z => [[z.x, z.y], [z.x + z.width, z.y], [z.x + z.width, z.y + z.length], [z.x, z.y + z.length]];
      let u0 = Infinity, u1 = -Infinity, v0 = Infinity, v1 = -Infinity;
      const grow = (x, y, z) => { const [u, v] = P(x, y, z); if (u < u0) u0 = u; if (u > u1) u1 = u; if (v < v0) v0 = v; if (v > v1) v1 = v; };
      for (const z of zones) for (const level of [floorOf(z), cavityTop(z)]) for (const [x, y] of cornersOf(z)) grow(x, y, level);
      for (const f of loose) grow(f.x, f.y, f.z);
      const scale = Math.min((w - 110) / Math.max(1e-6, u1 - u0), (h - 90) / Math.max(1e-6, v1 - v0)) * view.zoom, cu = (u0 + u1) / 2, cv = (v0 + v1) / 2;
      const SXY = (x, y, z) => { const [u, v] = P(x, y, z); return [w / 2 + (u - cu) * scale + view.panX, h / 2 - (v - cv) * scale + view.panY]; };
      transform = { scale, cx: cu, cy: cv, w, h, iso: true }; isoHit = [];
      const lux = outputUnits.value === 'lux', unit = lux ? 'lux' : 'fc', maximum = Math.max(1e-12, ...(result?.zones || []).map(r => r.stats.maxLux));
      const quad = (corners, level) => { ctx.beginPath(); corners.forEach(([x, y], i) => { const [sx, sy] = SXY(x, y, level); if (i) ctx.lineTo(sx, sy); else ctx.moveTo(sx, sy); }); ctx.closePath(); };
      const lamp = (f, plane) => { const [x, y] = SXY(f.x, f.y, f.z), [bx, by] = SXY(f.x, f.y, plane), selected = f.id === selection; ctx.strokeStyle = '#7d8990'; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(bx, by); ctx.stroke(); ctx.strokeStyle = selected ? '#a63600' : '#004d8c'; ctx.fillStyle = selected ? '#ff8a24' : '#0085d4'; ctx.beginPath(); ctx.arc(x, y, selected ? 5 : 3.5, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); };
      for (const z of zones) {
        const r = result?.zones.find(r => r.id === z.id), active = z.id === zoneId, floor = floorOf(z), top = cavityTop(z), corners = cornersOf(z);
        ctx.lineWidth = 1; ctx.strokeStyle = '#9aa3a8'; quad(corners, floor); ctx.fillStyle = 'rgba(120,130,136,0.12)'; ctx.fill(); ctx.stroke();
        ctx.setLineDash([4, 4]); for (const [x, y] of corners) { const p = SXY(x, y, floor), q = SXY(x, y, top); ctx.beginPath(); ctx.moveTo(p[0], p[1]); ctx.lineTo(q[0], q[1]); ctx.stroke(); } quad(corners, top); ctx.stroke(); ctx.setLineDash([]);
        if (r && view.heatmap) {
          const dx = z.width / (r.nx - 1), dy = z.length / (r.ny - 1);
          for (const p of r.points) { const x0 = Math.max(z.x, p.x - dx / 2), x1 = Math.min(z.x + z.width, p.x + dx / 2), y0 = Math.max(z.y, p.y - dy / 2), y1 = Math.min(z.y + z.length, p.y + dy / 2); ctx.fillStyle = `hsl(${230 - Math.min(1, p.lux / maximum) * 230} 65% 44%)`; quad([[x0, y0], [x1, y0], [x1, y1], [x0, y1]], z.z); ctx.fill(); }
        } else { quad(corners, z.z); ctx.fillStyle = active ? 'rgba(0,133,212,0.18)' : 'rgba(0,133,212,0.07)'; ctx.fill(); }
        if (r && view.grid && r.points.length <= 8000) { ctx.fillStyle = '#404a50'; for (const p of r.points) { const [sx, sy] = SXY(p.x, p.y, z.z); ctx.fillRect(sx - 1, sy - 1, 2, 2); } }
        quad(corners, z.z); ctx.strokeStyle = active ? '#a63600' : '#004d8c'; ctx.lineWidth = active ? 2.5 : 1.2; ctx.stroke();
        const poly = corners.map(([x, y]) => SXY(x, y, z.z)); isoHit.push({ id: z.id, poly });
        for (const f of project.fixtures) if (f.zoneId === z.id) lamp(f, z.z);
        const right = poly.reduce((best, p) => p[0] > best[0] ? p : best, poly[0]), s = r?.stats;
        ctx.fillStyle = '#111'; ctx.textAlign = 'left'; ctx.font = (active ? '600 ' : '') + '12px system-ui';
        ctx.fillText(z.name + (active ? '  (active)' : ''), right[0] + 8, right[1] - 3);
        ctx.font = '11px system-ui'; ctx.fillStyle = '#39434a';
        ctx.fillText('floor ' + round(display(floor)) + ' · plane +' + round(display(z.z - floor)) + ' ' + project.displayUnits + (s ? ' · avg ' + (lux ? s.avgLux : s.avgFc).toFixed(1) + ' / min ' + (lux ? s.minLux : s.minFc).toFixed(1) + ' ' + unit + ' · ' + r.fixtureCount + ' fixtures' : ''), right[0] + 8, right[1] + 11);
      }
      for (const f of loose) lamp(f, zones[0].z);
      canvas.dataset.heatmap = String(view.heatmap); canvas.dataset.grid = String(view.grid); canvas.dataset.iso = 'true'; valuesNote.textContent = '';
      ctx.fillStyle = '#111'; ctx.font = '11px system-ui'; ctx.textAlign = 'left';
      ctx.fillText('Isometric · ' + zones.length + ' zones · drag orbits · Shift-drag or middle-drag pans · wheel zooms · click a zone to make it active', 12, h - 12);
    }
    function isoPick(x, y) {
      for (let k = isoHit.length - 1; k >= 0; k--) {
        const poly = isoHit[k].poly; let inside = false;
        for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) if ((poly[i][1] > y) !== (poly[j][1] > y) && x < (poly[j][0] - poly[i][0]) * (y - poly[i][1]) / (poly[j][1] - poly[i][1]) + poly[i][0]) inside = !inside;
        if (inside) { setZone(isoHit[k].id); say((activeZone()?.name || 'Zone') + ' is the active zone.'); return; }
      }
    }
    function paint() {
      if (disposed) return;
      const box = canvasWrap.getBoundingClientRect(), w = Math.max(100, Math.round(box.width)), h = Math.max(280, Math.round(box.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 2); canvas.width = w * dpr; canvas.height = h * dpr; canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
      const ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr); ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, w, h);
      const zs = project.zones; if (!zs.length) return;
      if (view.iso && mode === 'studio') { paintIso(ctx, w, h); return; }
      canvas.dataset.iso = 'false'; const az = activeZone(), pz = zs.filter(z => z.id === az.id || floorOf(z) === floorOf(az)), pf = project.fixtures.filter(inActive);
      const cb = cadBox(); let cadPainted = false;
      const minX = Math.min(...pz.map(z => z.x), ...pf.map(f => f.x), ...(project.room?[0]:[]), ...(cb?[cb[0]]:[])), minY = Math.min(...pz.map(z => z.y), ...pf.map(f => f.y), ...(project.room?[0]:[]), ...(cb?[cb[1]]:[]));
      const maxX = Math.max(...pz.map(z => z.x + z.width), ...pf.map(f => f.x), ...(project.room?[project.room.width]:[]), ...(cb?[cb[2]]:[])), maxY = Math.max(...pz.map(z => z.y + z.length), ...pf.map(f => f.y), ...(project.room?[project.room.length]:[]), ...(cb?[cb[3]]:[]));
      const scale = Math.min((w - 60) / Math.max(1, maxX - minX), (h - 60) / Math.max(1, maxY - minY)) * view.zoom;
      const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
      const xy = (x, y) => [w / 2 + (x - cx) * scale + view.panX, h / 2 - (y - cy) * scale + view.panY];
      transform = { scale, cx, cy, w, h };
      const active = result?.zones.find(z => z.id === zoneId) || result?.zones[0];
      const maximum = Math.max(1e-12, active?.stats.maxLux || 0);
      for (const zr of result?.zones || []) {
        const z = pz.find(z => z.id === zr.id); if (!z) continue;
        if (zr.id === active?.id) {
          const dx = z.width / (zr.nx - 1), dy = z.length / (zr.ny - 1);
          if (view.heatmap) for (const p of zr.points) { const left = Math.max(z.x, p.x - dx / 2), right = Math.min(z.x + z.width, p.x + dx / 2), bottom = Math.max(z.y, p.y - dy / 2), top = Math.min(z.y + z.length, p.y + dy / 2), [px, py] = xy(left, top); ctx.fillStyle = `hsl(${230 - Math.min(1, p.lux / maximum) * 230} 65% 44%)`; ctx.fillRect(px, py, Math.max(1, (right - left) * scale + 0.5), Math.max(1, (top - bottom) * scale + 0.5)); }
          paintCad(ctx, w, h, dpr, scale, cx, cy); cadPainted = true;      // over the heat map, under the grid values and outlines
          if (view.grid) {
            ctx.fillStyle = '#616a70';
            for (const p of zr.points) {const [x,y]=xy(p.x,p.y);ctx.beginPath();ctx.arc(x,y,1.5,0,Math.PI*2);ctx.fill();}
            if (view.values && zr.points.length <= 600 && scale * Math.min(dx,dy) >= 28) {
              ctx.font='10px system-ui';ctx.textAlign='center';
              for (const p of zr.points) { const [x,y]=xy(p.x,p.y),text=(outputUnits.value==='lux'?p.lux:p.fc).toFixed(1);ctx.lineWidth=3;ctx.strokeStyle='#fff';ctx.strokeText(text,x,y-4);ctx.fillStyle='#111';ctx.fillText(text,x,y-4); }
            }
          }
        }
        const [x, y] = xy(z.x, z.y + z.length); ctx.strokeStyle = '#000000'; ctx.lineWidth = zr.id === active?.id ? 2 : 1; ctx.strokeRect(x, y, z.width * scale, z.length * scale); ctx.fillStyle = '#000'; ctx.font = '12px system-ui'; ctx.textAlign = 'left'; ctx.fillText(z.name, x + 4, y - 6);
      }
      if (!cadPainted) paintCad(ctx, w, h, dpr, scale, cx, cy);
      if(project.room){const [rx,ry]=xy(0,project.room.length);ctx.strokeStyle='#000';ctx.lineWidth=2;ctx.strokeRect(rx,ry,project.room.width*scale,project.room.length*scale); }
      pf.forEach(f => { const [x, y] = xy(f.x, f.y), selected = f.id === selection; ctx.strokeStyle = selected ? '#a63600' : '#004d8c'; ctx.fillStyle = selected ? '#ff8a24' : '#0085d4'; ctx.lineWidth = selected ? 3 : 1; ctx.beginPath(); ctx.arc(x, y, selected ? 7 : 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); const yaw = f.yaw * Math.PI / 180, length = 10 + f.tilt / 4; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + Math.cos(yaw) * length, y - Math.sin(yaw) * length); ctx.stroke(); ctx.font = '11px system-ui'; ctx.fillStyle = '#004d8c'; ctx.fillText(f.id, x + 9, y - 7); });
      if (probe && active?.id === probe.zoneId) { const [px,py]=xy(probe.point.x,probe.point.y);ctx.strokeStyle='#bd2800';ctx.lineWidth=2;ctx.beginPath();ctx.arc(px,py,8,0,Math.PI*2);ctx.stroke(); }
      canvas.dataset.heatmap=String(view.heatmap);canvas.dataset.grid=String(view.grid);
      ctx.fillStyle = '#111'; ctx.font = '11px system-ui'; ctx.textAlign = 'left'; ctx.fillText('+X →   +Y ↑  · ' + project.displayUnits + ' · zoom ' + view.zoom.toFixed(view.zoom < 10 ? 1 : 0) + '× · wheel zooms · drag pans', 12, h - 12);
      const shownZone=zs.find(z=>z.id===active?.id);const valuesHidden=view.grid&&view.values&&active&&shownZone&&(active.points.length>600||scale*Math.min(shownZone.width/(active.nx-1),shownZone.length/(active.ny-1))<28);valuesNote.textContent=valuesHidden?'Zoom in or increase spacing to show values.':'';
    }
    canvas.addEventListener('click', event => {
      if (dragged || !transform || (mode !== 'studio' && action !== 'probe')) return;
      try { guard(); const box = canvas.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top, t = transform;
        if (t.iso) { isoPick(x, y); return; }
        const world = { x: t.cx + (x - t.w / 2 - view.panX) / t.scale, y: t.cy - (y - t.h / 2 - view.panY) / t.scale };
        if ((action === 'cadwindow' || action === 'cadorigin') && cad && cadData) cadClick(world);
        else if (action === 'probe' && view.grid) {
          const r=result.zones.find(z=>z.id===zoneId)||result.zones[0]; const point=r.points.reduce((best,p)=>Math.hypot(p.x-world.x,p.y-world.y)<Math.hypot(best.x-world.x,best.y-world.y)?p:best,r.points[0]);
          probe={zoneId:r.id,point}; renderProbe(); paint();
        }
        else if (action === 'move' && selection) { const next = { ...project, fixtures: project.fixtures.map(f => f.id === selection ? { ...f, x: world.x, y: world.y } : f) }; commit(next, 'Fixture moved.'); }
        else { const nearest = project.fixtures.filter(inActive).map(f => ({ f, distance: Math.hypot(f.x - world.x, f.y - world.y) * t.scale })).sort((a, b) => a.distance - b.distance)[0]; selection = nearest && nearest.distance <= 20 ? nearest.f.id : ''; renderFixture(); paint(); }
      } catch (error) { say(error.message, true); }
    });
    // ---------- Mouse: wheel zooms about the pointer, drag (left or middle button) pans ----------
    function zoomAt(x, y, factor) {
      if (!transform) return; const z = Math.max(0.05, Math.min(400, view.zoom * factor)), f = z / view.zoom; if (f === 1) return;
      view.panX = x - transform.w / 2 - (x - transform.w / 2 - view.panX) * f; view.panY = y - transform.h / 2 - (y - transform.h / 2 - view.panY) * f; view.zoom = z; paint();
    }
    function settleView() { clearTimeout(viewTimer); viewTimer = setTimeout(() => { if (current()) { try { persist(); } catch (_) {} } }, 350); }
    canvas.addEventListener('wheel', event => {
      if (!current()) return; event.preventDefault();
      const box = canvas.getBoundingClientRect(), delta = Math.max(-240, Math.min(240, event.deltaMode === 1 ? event.deltaY * 16 : event.deltaY));
      zoomAt(event.clientX - box.left, event.clientY - box.top, Math.exp(-delta * (event.ctrlKey ? 0.012 : 0.0025))); settleView();
    }, { passive: false });
    canvas.addEventListener('pointerdown', event => { if (!current() || (event.button !== 0 && event.button !== 1)) return; if (event.button === 1) event.preventDefault(); drag = { id: event.pointerId, x: event.clientX, y: event.clientY, panX: view.panX, panY: view.panY, yaw: view.yaw, pitch: view.pitch, orbit: view.iso && mode === 'studio' && event.button === 0 && !event.shiftKey, moved: false, frame: 0 }; });
    canvas.addEventListener('pointermove', event => {
      if (!drag || event.pointerId !== drag.id) return; const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (!drag.moved) { if (Math.hypot(dx, dy) < 4) return; drag.moved = true; try { canvas.setPointerCapture(drag.id); } catch (_) {} canvas.classList.add('is-panning'); }
      if (drag.orbit) { view.yaw = (drag.yaw - dx * 0.4) % 360; view.pitch = Math.max(5, Math.min(89, drag.pitch + dy * 0.3)); } else { view.panX = drag.panX + dx; view.panY = drag.panY + dy; }
      if (!drag.frame) drag.frame = requestAnimationFrame(() => { if (drag) drag.frame = 0; paint(); });
    });
    const endDrag = event => {
      if (!drag || event.pointerId !== drag.id) return; const moved = drag.moved; if (drag.frame) cancelAnimationFrame(drag.frame); drag = null; canvas.classList.remove('is-panning');
      if (moved) { dragged = true; setTimeout(() => { dragged = false; }, 0); paint(); settleView(); }
    };
    canvas.addEventListener('pointerup', endDrag); canvas.addEventListener('pointercancel', endDrag);
    shell.addEventListener('keydown', event => {
      if (mode !== 'studio' || !(event.metaKey || event.ctrlKey) || event.altKey || event.key.toLowerCase() !== 'z' || /^(INPUT|TEXTAREA|SELECT)$/.test(event.target.tagName)) return;
      event.preventDefault(); try { guard(); if (event.shiftKey) redo(); else undo(); } catch (error) { say(error.message, true); }
    });
    function render() {
      if (disposed) return; nameInput.value = project.name; units.value = project.displayUnits;
      if (!zoneId || !project.zones.some(z => z.id === zoneId)) zoneId = project.zones[0]?.id || '';
      if (mode === 'studio') { const selectedLibrary = library.value; optionsFor(library, project.photometries, selectedLibrary, p => p.name + (p.kind === 'ies' ? ' · IES' : ' · generic estimate')); optionsFor(fixtureList, project.fixtures.filter(inActive), selection, f => `${f.id} · ${project.photometries.find(p => p.id === f.photometryId)?.name || f.photometryId}`); if (!selection) fixtureList.selectedIndex = -1; optionsFor(zoneList, project.zones, zoneId, zoneBrief); renderFixture(); renderZone(); }
      renderCad(); renderGridControls(); renderProbe(); renderStats(); paint();
    }
    function renderProbe() {
      if (!probe) {probeReadout.textContent=view.grid?'Click the plan to inspect a calculated sample point.':'Select Photometric grid to inspect calculated sample points.';return;}
      const p=probe.point,unit=outputUnits.value;probeReadout.textContent=`Sample point: X ${round(display(p.x))}, Y ${round(display(p.y))}, height ${round(display(p.z))} ${project.displayUnits} · ${(unit==='lux'?p.lux:p.fc).toFixed(2)} ${unit}`;
    }
    nameInput.addEventListener('change', () => { try { commit({ ...project, name: nameInput.value.trim() || 'Untitled lighting study' }); } catch (e) { say(e.message, true); } });
    units.addEventListener('change', () => { try { guard(); const old = project.displayUnits, next = units.value; if (old === next) return; const factor = old === 'ft' ? 0.3048 : 1 / 0.3048; for (const key of ['length', 'width', 'mountingHeight', 'workplaneHeight', 'gridSpacing']) { const value = quickFields[key] ? Number(quickFields[key].value) : quick[key]; quick[key] = round(value * factor); if (quickFields[key]) quickFields[key].value = quick[key]; } commit({ ...project, displayUnits: next }); } catch (e) { say(e.message, true); } });
    outputUnits.addEventListener('change', () => { try { guard(); const factor = outputUnits.value === 'lux' ? E.fcToLux(1) : E.luxToFc(1); for (const key of ['targetMin', 'targetMax']) { const value = quickFields[key] ? Number(quickFields[key].value) : quick[key]; quick[key] = round(value * factor); if (quickFields[key]) quickFields[key].value = quick[key]; } renderProbe(); renderGridControls(); renderStats(); paint(); persist(); } catch (e) { say(e.message, true); } });
    if (mode === 'quick') makeQuick(); else makeStudio();
    function invalidate() { if (current()) return; dispose(); root.replaceChildren(el('p', 'Conversation or owner changed. Close and reopen Photometrics.', 'bp-status is-error')); }
    if (typeof options.subscribeSessionChange === 'function') unsubscribe = options.subscribeSessionChange(invalidate);
    observer = typeof ResizeObserver === 'function' ? new ResizeObserver(() => { if (current()) paint(); else invalidate(); }) : null; observer?.observe(canvasWrap);
    function dispose() { if (disposed) return; if (current()) { try { persist(); } catch (_) {} } disposed = true; cadBusy++; cadCache = null; clearTimeout(viewTimer); observer?.disconnect(); unsubscribe?.(); shell.remove(); }
    action = view.grid ? 'probe' : 'select'; result = E.calculate(project); zoneId ||= project.zones[0]?.id || ''; selection ||= project.fixtures[0]?.id || ''; persist(); render(); if (storageMessage) say(storageMessage);
    if (cad) loadCad(cad, false);
    return { dispose, exportProject: () => { guard(); return E.serializeProject(project); } };
  }
  window.BiggyPhotometrics = Object.freeze({ mount });
})();
