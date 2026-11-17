/* Biggy Photometrics: original direct-light workspace; no remote services. */
(function () {
  'use strict';
  const memories = new Map();
  const el = (tag, text, cls) => { const n = document.createElement(tag); if (text !== undefined) n.textContent = text; if (cls) n.className = cls; return n; };
  const clone = value => JSON.parse(JSON.stringify(value));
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
    let restoredOutputUnits = 'fc';
    let quick = { count: 6, length: 30, width: 20, mountingHeight: 10, workplaneHeight: 2.5, rows: 2, columns: 3, lumens: 1000, beamAngle: 60, gridSpacing: 2.5, targetMin: 10, targetMax: 50 };
    let view = { zoom: 1, panX: 0, panY: 0, values: false, heatmap: false, grid: false };
    let probe = null;
    function restore(raw) {
      const envelope = typeof raw === 'string' ? JSON.parse(raw) : raw;
      const p = E.validateProject(envelope.project);
      const candidate = envelope.view || {};
      project = p;
      if (envelope.quick && typeof envelope.quick === 'object') {
        for (const name of Object.keys(quick)) if (Number.isFinite(envelope.quick[name])) quick[name] = envelope.quick[name];
      }
      view = { zoom: Number.isFinite(candidate.zoom) ? Math.max(0.25, Math.min(8, candidate.zoom)) : 1, panX: Number.isFinite(candidate.panX) ? Math.max(-2000, Math.min(2000, candidate.panX)) : 0, panY: Number.isFinite(candidate.panY) ? Math.max(-2000, Math.min(2000, candidate.panY)) : 0, values: !!candidate.values, heatmap: candidate.heatmap === true, grid: candidate.grid === true };
      restoredOutputUnits = envelope.outputUnits === 'lux' ? 'lux' : 'fc';
      zoneId = project.zones.some(z => z.id === envelope.zoneId) ? envelope.zoneId : project.zones[0]?.id || '';
      selection = project.fixtures.some(f => f.id === envelope.selection) ? envelope.selection : project.fixtures[0]?.id || '';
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
      const envelope = { project: E.validateProject(project), quick: clone(quick), view: clone(view), outputUnits: outputUnits.value, zoneId, selection };
      memories.set(key, clone(envelope));
      if (memories.size > 24) memories.delete(memories.keys().next().value);
      if (storageOK) {
        try { options.storage.setItem(key, JSON.stringify(envelope)); }
        catch (_) { storageOK = false; storageMessage = 'Browser storage is unavailable. Working changes are kept only in this tab; export a project file to keep them.'; }
      }
      storageNote.textContent = storageMessage || (storageOK ? 'Autosaved in this browser · current owner and conversation' : 'Transient project · export to keep');
      if (message) say(message);
    }
    function commit(next, message) { guard(); const checked = E.validateProject(next); const calculated = E.calculate(checked); project = checked; result = calculated; probe = null; if(project.zones[0]){quick.gridSpacing=round(display(project.zones[0].spacing));if(quickFields.gridSpacing)quickFields.gridSpacing.value=quick.gridSpacing;} persist(); render(); if (message) say(message); }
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
        for (const key of Object.keys(fixtureFields)) { const n = numeric(fixtureFields, key); f[key] = ['x', 'y', 'z'].includes(key) ? meters(n) : n; }
        commit({ ...project, fixtures: project.fixtures.map(item => item.id === f.id ? f : item) }, 'Fixture updated.');
      } catch (error) { say(error.message, true); } });
      const row = el('div', undefined, 'bp-button-row'); side.append(row);
      button('Add fixture', () => {
        const z = project.zones.find(z => z.id === zoneId) || project.zones[0], id = uniqueId('f', project.fixtures);
        const next = { id, photometryId: library.value, x: z.x + z.width / 2, y: z.y + z.length / 2, z: Math.max(...project.zones.map(z => z.z)) + meters(10), yaw: 0, tilt: 0, multiplier: 1 };
        selection = id; commit({ ...project, fixtures: [...project.fixtures, next] }, 'Fixture added at the zone center. Set position and aim, or use Move selected.');
      }, row);
      button('Delete selected', () => { if (!selection) throw Error('Select a fixture first.'); const remaining = project.fixtures.filter(f => f.id !== selection); selection = ''; commit({ ...project, fixtures: remaining }, 'Fixture deleted.'); }, row);
      const help = el('p', 'Yaw 0° aims toward +X; positive yaw turns toward +Y. Tilt 0° points straight down. Heights use a common floor datum.', 'bp-muted'); side.append(help);
      heading('Calculation zones'); side.append(zoneList); zoneList.addEventListener('change', () => { zoneId = zoneList.value; probe = null; renderZone(); renderGridControls(); renderStats(); paint(); persist(); });
      const zoneForm = el('form', undefined, 'bp-form');
      zoneFields.name = field(zoneForm, 'Zone name', '', 'zoneName', { type: 'text' });
      for (const [label, key, min] of [['Zone X', 'x', -10000], ['Zone Y', 'y', -10000], ['Zone width', 'width', 0.1], ['Zone length', 'length', 0.1], ['Work-plane height', 'z', 0], ['Zone grid spacing', 'spacing', 0.05]]) zoneFields[key] = field(zoneForm, label, 1, key, { min });
      const za = el('button', 'Apply zone'); za.type = 'submit'; zoneForm.append(za); side.append(zoneForm);
      zoneForm.addEventListener('submit', event => { event.preventDefault(); try {
        const original = project.zones.find(z => z.id === zoneId); if (!original) throw Error('Select a zone.'); const z = { ...original, name: zoneFields.name.value.trim() || 'Zone' };
        for (const key of Object.keys(zoneFields).filter(k => k !== 'name')) z[key] = meters(numeric(zoneFields, key));
        commit({ ...project, zones: project.zones.map(item => item.id === z.id ? z : item) }, 'Zone updated.');
      } catch (error) { say(error.message, true); } });
      const zr = el('div', undefined, 'bp-button-row'); side.append(zr);
      button('Add zone', () => { const id = uniqueId('z', project.zones), base = project.zones[0]; zoneId = id; commit({ ...project, zones: [...project.zones, { ...base, id, name: 'Zone ' + (project.zones.length + 1) }] }, 'Calculation zone added.'); }, zr);
      button('Delete zone', () => { if (project.zones.length <= 1) throw Error('Keep at least one calculation zone.'); const zs = project.zones.filter(z => z.id !== zoneId); zoneId = zs[0].id; commit({ ...project, zones: zs }, 'Zone deleted.'); }, zr);
    }
    function uniqueId(prefix, items) { let n = 1; while (items.some(i => i.id === prefix + n)) n++; return prefix + n; }
    function optionsFor(select, items, value, label) { select.replaceChildren(); for (const item of items) { const option = el('option', label(item)); option.value = item.id; select.append(option); } if (items.some(i => i.id === value)) select.value = value; }
    function renderFixture() {
      const f = project.fixtures.find(f => f.id === selection);
      if (!f) { for (const input of Object.values(fixtureFields)) { input.disabled = true; input.value = ''; } return; }
      for (const [key, input] of Object.entries(fixtureFields)) { input.disabled = false; input.value = round(['x', 'y', 'z'].includes(key) ? display(f[key]) : f[key]); }
      library.value = f.photometryId; fixtureList.value = f.id;
    }
    function renderZone() {
      const z = project.zones.find(z => z.id === zoneId) || project.zones[0]; if (!z) return; zoneId = z.id;
      for (const [key, input] of Object.entries(zoneFields)) input.value = key === 'name' ? z.name : round(display(z[key]));
      zoneList.value = zoneId;
    }
    button('Fit', () => { view.zoom = 1; view.panX = 0; view.panY = 0; paint(); persist(); }, drawTools);
    button('Zoom +', () => { view.zoom = Math.min(8, view.zoom * 1.3); paint(); persist(); }, drawTools);
    button('Zoom −', () => { view.zoom = Math.max(0.25, view.zoom / 1.3); paint(); persist(); }, drawTools);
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
      for (const [label, dx, dy] of [['Pan left', -40, 0], ['Pan right', 40, 0], ['Pan up', 0, -40], ['Pan down', 0, 40]]) button(label, () => { view.panX += dx; view.panY += dy; paint(); persist(); }, drawTools);
    }
    let transform = null;
    function renderStats() {
      stats.replaceChildren(); const r = result?.zones.find(z => z.id === zoneId) || result?.zones[0]; if (!r) return;
      const s = r.stats, lux = outputUnits.value === 'lux', unit = lux ? 'lux' : 'fc';
      const entries = [['Minimum', lux ? s.minLux : s.minFc], ['Average', lux ? s.avgLux : s.avgFc], ['Maximum', lux ? s.maxLux : s.maxFc], ['Min / Avg', s.uniformity, true], ['Max / Min', s.maxMinRatio, true]];
      for (const [name, value, ratio] of entries) { const cell = el('div'); cell.append(el('span', name), el('strong', value === null ? '—' : Number(value.toFixed(2)) + (ratio ? '' : ' ' + unit))); stats.append(cell); }
      const average = lux ? s.avgLux : s.avgFc;
      legend.textContent = `${project.fixtures.length} fixtures · ${r.points.length} sample points · ${r.name} · ${unit}. ${view.heatmap ? 'Heatmap low → high.' : 'White plan view.'} Target ${quick.targetMin}–${quick.targetMax} ${unit}; average ${average < quick.targetMin ? 'below' : average > quick.targetMax ? 'above' : 'within'} target.`;
    }
    function paint() {
      if (disposed) return;
      const box = canvasWrap.getBoundingClientRect(), w = Math.max(100, Math.round(box.width)), h = Math.max(280, Math.round(box.height));
      const dpr = Math.min(window.devicePixelRatio || 1, 2); canvas.width = w * dpr; canvas.height = h * dpr; canvas.style.width = w + 'px'; canvas.style.height = h + 'px';
      const ctx = canvas.getContext('2d'); ctx.scale(dpr, dpr); ctx.fillStyle = '#ffffff'; ctx.fillRect(0, 0, w, h);
      const zs = project.zones; if (!zs.length) return;
      const minX = Math.min(...zs.map(z => z.x), ...project.fixtures.map(f => f.x), ...(project.room?[0]:[])), minY = Math.min(...zs.map(z => z.y), ...project.fixtures.map(f => f.y), ...(project.room?[0]:[]));
      const maxX = Math.max(...zs.map(z => z.x + z.width), ...project.fixtures.map(f => f.x), ...(project.room?[project.room.width]:[])), maxY = Math.max(...zs.map(z => z.y + z.length), ...project.fixtures.map(f => f.y), ...(project.room?[project.room.length]:[]));
      const scale = Math.min((w - 60) / Math.max(1, maxX - minX), (h - 60) / Math.max(1, maxY - minY)) * view.zoom;
      const cx = (minX + maxX) / 2, cy = (minY + maxY) / 2;
      const xy = (x, y) => [w / 2 + (x - cx) * scale + view.panX, h / 2 - (y - cy) * scale + view.panY];
      transform = { scale, cx, cy, w, h };
      const active = result?.zones.find(z => z.id === zoneId) || result?.zones[0];
      const maximum = Math.max(1e-12, active?.stats.maxLux || 0);
      for (const zr of result?.zones || []) {
        const z = zs.find(z => z.id === zr.id); if (!z) continue;
        if (zr.id === active?.id) {
          const dx = z.width / (zr.nx - 1), dy = z.length / (zr.ny - 1);
          if (view.heatmap) for (const p of zr.points) { const left = Math.max(z.x, p.x - dx / 2), right = Math.min(z.x + z.width, p.x + dx / 2), bottom = Math.max(z.y, p.y - dy / 2), top = Math.min(z.y + z.length, p.y + dy / 2), [px, py] = xy(left, top); ctx.fillStyle = `hsl(${230 - Math.min(1, p.lux / maximum) * 230} 65% 44%)`; ctx.fillRect(px, py, Math.max(1, (right - left) * scale + 0.5), Math.max(1, (top - bottom) * scale + 0.5)); }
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
      if(project.room){const [rx,ry]=xy(0,project.room.length);ctx.strokeStyle='#000';ctx.lineWidth=2;ctx.strokeRect(rx,ry,project.room.width*scale,project.room.length*scale); }
      project.fixtures.forEach(f => { const [x, y] = xy(f.x, f.y), selected = f.id === selection; ctx.strokeStyle = selected ? '#a63600' : '#004d8c'; ctx.fillStyle = selected ? '#ff8a24' : '#0085d4'; ctx.lineWidth = selected ? 3 : 1; ctx.beginPath(); ctx.arc(x, y, selected ? 7 : 5, 0, Math.PI * 2); ctx.fill(); ctx.stroke(); const yaw = f.yaw * Math.PI / 180, length = 10 + f.tilt / 4; ctx.beginPath(); ctx.moveTo(x, y); ctx.lineTo(x + Math.cos(yaw) * length, y - Math.sin(yaw) * length); ctx.stroke(); ctx.font = '11px system-ui'; ctx.fillStyle = '#004d8c'; ctx.fillText(f.id, x + 9, y - 7); });
      if (probe && active?.id === probe.zoneId) { const [px,py]=xy(probe.point.x,probe.point.y);ctx.strokeStyle='#bd2800';ctx.lineWidth=2;ctx.beginPath();ctx.arc(px,py,8,0,Math.PI*2);ctx.stroke(); }
      canvas.dataset.heatmap=String(view.heatmap);canvas.dataset.grid=String(view.grid);
      ctx.fillStyle = '#111'; ctx.font = '11px system-ui'; ctx.textAlign = 'left'; ctx.fillText('+X →   +Y ↑  · ' + project.displayUnits + ' · zoom ' + view.zoom.toFixed(1) + '×', 12, h - 12);
      const activeZone=zs.find(z=>z.id===active?.id);const valuesHidden=view.grid&&view.values&&active&&activeZone&&(active.points.length>600||scale*Math.min(activeZone.width/(active.nx-1),activeZone.length/(active.ny-1))<28);valuesNote.textContent=valuesHidden?'Zoom in or increase spacing to show values.':'';
    }
    canvas.addEventListener('click', event => {
      if (!transform || (mode !== 'studio' && action !== 'probe')) return;
      try { guard(); const box = canvas.getBoundingClientRect(), x = event.clientX - box.left, y = event.clientY - box.top, t = transform;
        const world = { x: t.cx + (x - t.w / 2 - view.panX) / t.scale, y: t.cy - (y - t.h / 2 - view.panY) / t.scale };
        if (action === 'probe' && view.grid) {
          const r=result.zones.find(z=>z.id===zoneId)||result.zones[0]; const point=r.points.reduce((best,p)=>Math.hypot(p.x-world.x,p.y-world.y)<Math.hypot(best.x-world.x,best.y-world.y)?p:best,r.points[0]);
          probe={zoneId:r.id,point}; renderProbe(); paint();
        }
        else if (action === 'move' && selection) { const next = { ...project, fixtures: project.fixtures.map(f => f.id === selection ? { ...f, x: world.x, y: world.y } : f) }; commit(next, 'Fixture moved.'); }
        else { const nearest = project.fixtures.map(f => ({ f, distance: Math.hypot(f.x - world.x, f.y - world.y) * t.scale })).sort((a, b) => a.distance - b.distance)[0]; selection = nearest && nearest.distance <= 20 ? nearest.f.id : ''; renderFixture(); paint(); }
      } catch (error) { say(error.message, true); }
    });
    function render() {
      if (disposed) return; nameInput.value = project.name; units.value = project.displayUnits;
      if (!zoneId || !project.zones.some(z => z.id === zoneId)) zoneId = project.zones[0]?.id || '';
      if (mode === 'studio') { const selectedLibrary = library.value; optionsFor(library, project.photometries, selectedLibrary, p => p.name + (p.kind === 'ies' ? ' · IES' : ' · generic estimate')); optionsFor(fixtureList, project.fixtures, selection, f => `${f.id} · ${project.photometries.find(p => p.id === f.photometryId)?.name || f.photometryId}`); if (!selection) fixtureList.selectedIndex = -1; optionsFor(zoneList, project.zones, zoneId, z => z.name); renderFixture(); renderZone(); }
      renderGridControls(); renderProbe(); renderStats(); paint();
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
    function dispose() { if (disposed) return; if (current()) { try { persist(); } catch (_) {} } disposed = true; observer?.disconnect(); unsubscribe?.(); shell.remove(); }
    action = view.grid ? 'probe' : 'select'; result = E.calculate(project); zoneId ||= project.zones[0]?.id || ''; selection ||= project.fixtures[0]?.id || ''; persist(); render(); if (storageMessage) say(storageMessage);
    return { dispose, exportProject: () => { guard(); return E.serializeProject(project); } };
  }
  window.BiggyPhotometrics = Object.freeze({ mount });
})();
