/* Native Audio → Library discovery and explicit selected-track imports. */
(() => {
  'use strict';
  window.BiggyFindMusic = {mount(panel, bar, frame) {
    if (panel.querySelector('.biggy-find-toggle')) return;
    const make = (tag, text, cls) => {
      const el = document.createElement(tag);
      if (text) el.textContent = text;
      if (cls) el.className = cls;
      return el;
    };
    const button = (text, action) => {
      const el = make('button', text, 'biggy-vision-function'); el.type = 'button';
      el.addEventListener('click', action); return el;
    };
    const toggle = button('Find Music', () => setOpen(menu.hidden));
    toggle.classList.add('biggy-find-toggle'); toggle.setAttribute('aria-expanded', 'false');
    toggle.setAttribute('aria-controls', 'biggyFindMusicMenu');
    bar.insertBefore(toggle, bar.lastElementChild);
    const menu = make('section', '', 'biggy-find-music'); menu.id = 'biggyFindMusicMenu'; menu.hidden = true;
    menu.setAttribute('aria-label', 'Find Music');
    const heading = make('div', '', 'biggy-find-heading');
    heading.append(make('strong', 'Find Music'), button('Back to Library', () => setOpen(false)));
    const form = make('form', '', 'biggy-find-form');
    function selector(label, choices) {
      const wrap = make('label', label); const select = make('select');
      select.setAttribute('aria-label', label);
      choices.forEach(([value, text, disabled]) => {
        const option = make('option', text); option.value = value; option.disabled = !!disabled; select.append(option);
      });
      wrap.append(select); form.append(wrap); return select;
    }
    const field = selector('Search by', [['artist', 'Artist'], ['song', 'Song'], ['album', 'Album'], ['genre', 'Genre']]);
    const provider = selector('Source', [['ia', 'Internet Archive'], ['commons', 'Wikimedia Commons'], ['fma', 'Free Music Archive — unavailable', true], ['jamendo', 'Jamendo — disabled', true]]);
    const queryLabel = make('label', 'Search'); const query = make('input');
    query.type = 'search'; query.maxLength = 160; query.required = true; query.placeholder = 'Artist, song, album or genre';
    query.setAttribute('aria-label', 'Music search'); queryLabel.append(query); form.append(queryLabel);
    const submit = make('button', 'Search', 'biggy-vision-function'); submit.type = 'submit';
    const cancel = button('Cancel', () => { stop(); status.textContent = 'Search cancelled.'; }); cancel.hidden = true;
    form.append(submit, cancel);
    const note = make('p', 'Search metadata, review recording rights, then import up to 10 selected tracks at a time. Imports continue if this menu closes; playback is unchanged.', 'biggy-find-note');
    const status = make('p', 'Choose a source and search to discover music.', 'biggy-find-status'); status.setAttribute('role', 'status'); status.setAttribute('aria-live', 'polite');
    const results = make('div', '', 'biggy-find-results'); results.setAttribute('aria-label', 'Music results');
    const footer = make('div', '', 'biggy-find-footer');
    const count = make('span', '0 selected for review');
    const review = button('Review selections', () => renderReview()); review.disabled = true;
    const selectAll = button('Select all loaded (0)', () => {
      loaded.forEach(row => selected.set(row.id, row));
      results.querySelectorAll('.biggy-find-select input').forEach(check => { check.checked = true; });
      syncCount(); reviewPane.hidden = true;
    }); selectAll.disabled = true;
    const stopListening = button('Stop listening', stopPreview); stopListening.hidden = true;
    const next = button('Next page', () => search(nextPage)); next.hidden = true;
    const importButton = button('Download / Import', () => {
      if (!reviewed || !canImport()) { renderReview(); return; }
      importSelected(false);
    }); importButton.disabled = true;
    const retryImport = button('Retry failed imports', () => importSelected(true)); retryImport.hidden = true;
    const checkImport = button('Check import status', () => pollImport()); checkImport.hidden = true;
    const recentImports = button('Recent imports', async () => {
      if (importBusy) return; recentImports.disabled = true;
      try { const {response, data} = await requestJson('/biggy-music/discovery/imports/recent', {credentials:'same-origin',headers:{Accept:'application/json'}}); if (!response.ok) throw new Error(data.error || 'Import history unavailable');
        chooseImport.replaceChildren(make('option', 'Choose a retained import')); (data.jobs || []).forEach(job => { const option = make('option', job.title + ' · ' + job.state); option.value = job.id; chooseImport.append(option); }); chooseImport.hidden = false; status.textContent = data.jobs?.length ? 'Choose an import to check progress or manage its album artwork. No download starts.' : 'No retained imports yet.';
      } catch (error) { status.textContent = error.message; } finally { recentImports.disabled = false; }
    });
    const chooseImport = make('select'); chooseImport.hidden = true; chooseImport.setAttribute('aria-label', 'Retained imports');
    chooseImport.addEventListener('change', () => { if (importBusy || !/^[0-9a-f-]{36}$/.test(chooseImport.value)) return; importGeneration++; clearTimeout(importTimer); importJob = {id:chooseImport.value}; try { localStorage.setItem('biggy-selected-import-job', importJob.id); } catch (_) {} pollImport(); });
    const importStatus = make('div', '', 'biggy-import-status'); importStatus.setAttribute('role', 'status'); importStatus.setAttribute('aria-live', 'polite');
    footer.append(count, review, selectAll, next, stopListening, importButton, retryImport, checkImport, recentImports, chooseImport);
    const reviewPane = make('section', '', 'biggy-find-review'); reviewPane.hidden = true; reviewPane.setAttribute('aria-label', 'Selection review');
    menu.append(heading, form, note, status, results, reviewPane, footer, importStatus);
    panel.insertBefore(menu, frame);
    let active = null; let generation = 0; let nextPage = null; let signature = '';
    const selected = new Map(); const seen = new Set(); const loaded = new Map(); const artworkChoices = new Map(); const artworkSaving = new Set(); const artworkMessages = new Map();
    let previewSlot = null;
    let reviewed = false; let importBusy = false; let importJob = null; let importTimer = null; let visibilityPolls = 0; let importGeneration = 0;
    function stop() {
      generation++; active?.abort(); active = null; submit.disabled = false; cancel.hidden = true;
    }
    const importReady = () => [...selected.values()].filter(row => row.eligible && row.review_fingerprint);
    const canImport = () => reviewed && !importBusy && importReady().length > 0 && importReady().length <= 10;
    function syncCount() { stopPreview(); reviewed = false; count.textContent = `${selected.size} selected for review · ${importReady().length} import-ready`; review.disabled = selected.size === 0; importButton.disabled = selected.size === 0 || importBusy; importButton.textContent = importReady().length ? `Download / Import (${importReady().length})` : (selected.size ? 'Why import is held' : 'Download / Import'); }
    function syncLoaded() { selectAll.textContent = `Select all loaded (${loaded.size})`; selectAll.disabled = loaded.size === 0; }
    function setOpen(open) {
      if (open && panel.dataset.audioView !== 'library') return;
      menu.hidden = !open; frame.hidden = open; toggle.setAttribute('aria-expanded', String(open));
      if (open) query.focus({preventScroll: true});
      else { stop(); stopPreview(); toggle.focus({preventScroll: true}); }
    }
    function link(text, href, allowedHosts) {
      const a = make('a', text);
      try {
        const url = new URL(href);
        if (url.protocol === 'https:' && allowedHosts.includes(url.hostname) && !url.username && !url.password) {
          a.href = url.href; a.target = '_blank'; a.rel = 'noopener noreferrer';
        }
      } catch (_) { /* Missing provider evidence is displayed as text. */ }
      return a;
    }
    function stopPreview() {
      stopListening.hidden = true;
      if (!previewSlot) return;
      const player = previewSlot.querySelector('iframe');
      if (player) { player.src = 'about:blank'; player.remove(); }
      previewSlot.remove(); previewSlot = null;
    }
    function listen(row, content) {
      stopPreview();
      const slot = make('section', '', 'biggy-find-preview');
      slot.setAttribute('aria-label', 'Listening preview');
      slot.append(make('strong', row.title), button('Stop preview', stopPreview),
        make('p', 'Press Play in the source player below. Listening does not authorize import.'));
      const player = make('iframe'); player.title = 'Source player for ' + row.title;
      player.setAttribute('sandbox', 'allow-scripts allow-same-origin');
      player.setAttribute('allow', "autoplay 'none'"); player.referrerPolicy = 'no-referrer';
      const params = new URLSearchParams({provider: row.provider, id: row.provider_item_id, track: row.id});
      const hint = slot.querySelector('p');
      player.addEventListener('load', () => {
        if (!slot.isConnected) return;
        try {
          const doc = player.contentDocument;
          if (doc?.body?.dataset.playerError) hint.textContent = 'Source preview unavailable: ' + doc.body.dataset.playerError;
          else if (doc?.contentType === 'application/json') {
            const failure = JSON.parse(doc.body.textContent);
            hint.textContent = 'Source preview unavailable: ' + (failure.error || 'Try again later.');
          }
        } catch (_) { /* The source player controls its own access/errors. */ }
      });
      player.src = '/biggy-music/discovery/player?' + params;
      slot.append(player); content.append(slot); previewSlot = slot; stopListening.hidden = false;
      slot.scrollIntoView({block: 'nearest'});
    }
    function duration(value) {
      const seconds = Number(value);
      if (!Number.isFinite(seconds) || seconds <= 0) return 'Not supplied';
      const whole = Math.floor(seconds); const minutes = Math.floor(whole / 60);
      return minutes + ':' + String(whole % 60).padStart(2, '0');
    }
    function renderRow(row, reviewOnly = false) {
      const article = make('article', '', 'biggy-find-row');
      if (!reviewOnly) {
        const label = make('label', '', 'biggy-find-select'); const check = make('input'); check.type = 'checkbox';
        check.checked = selected.has(row.id); check.setAttribute('aria-label', `Select ${row.title}`);
        check.addEventListener('change', () => { if (check.checked) selected.set(row.id, row); else selected.delete(row.id); syncCount(); reviewPane.hidden = true; });
        label.append(check, make('span', 'Review')); article.append(label);
      }
      const content = make('div'); content.append(make('strong', row.title || 'Untitled'));
      const meta = make('dl');
      const credit = row.artist ? ['Performer', row.artist] : ['Artist credit', row.creator_credit || 'Not supplied'];
      for (const [key, value] of [credit, ['Album', row.album || 'Not supplied'], ['Duration', duration(row.duration_seconds)],
        ['Format', row.source_format || row.mime || 'Not supplied'], ...(row.quality ? [['Quality', row.quality]] : []),
        ['Source', row.source], ['Listen', row.preview?.available ? row.preview.label : 'No qualified source player'],
        ['Import', row.eligible ? 'Download allowed after review · ' + row.license : 'Held · ' + (row.eligibility_reason || 'Recording download permission not established')]]) {
        meta.append(make('dt', key), make('dd', value));
      }
      content.append(meta);
      if (reviewOnly) {
        const play = button('Listen', () => listen(row, content));
        play.disabled = !row.preview?.available;
        play.setAttribute('aria-label', 'Listen to ' + row.title); content.append(play);
        if (row.eligible && row.review_fingerprint) {
          const download = button('Download / Import this track', () => importSelected(false, [row]));
          download.dataset.importTrack = row.id; download.disabled = importBusy;
          download.setAttribute('aria-label', 'Download and import ' + row.title); content.append(download);
        }
        if (row.source_notes) content.append(make('p', row.source_notes, 'biggy-find-source-notes'));
      }
      const sources = make('div', '', 'biggy-find-evidence');
      sources.append(link('Source record', row.source_url, ['archive.org', 'commons.wikimedia.org']));
      if (row.license_url) sources.append(link('License', row.license_url, ['creativecommons.org', 'www.creativecommons.org', 'archive.org']));
      const details = make('details'); details.append(make('summary', 'Permission evidence'));
      details.append(make('p', row.permission_summary || row.eligibility_reason || 'No recording permission supplied.'));
      if (!row.artist && row.creator_credit) details.append(make('p', 'Artist credit is supplied by the source; its performer role is not stated.'));
      if (row.provenance?.rights_text) details.append(make('p', row.provenance.rights_text));
      for (const policy of row.provenance?.collection_evidence || []) {
        if (policy.unavailable) details.append(make('p', 'Collection evidence temporarily unavailable.'));
        else {
          details.append(link(policy.title || policy.identifier, policy.url, ['archive.org']),
            make('p', policy.rights_text || 'This collection supplies no recording-specific permission statement.'));
          if (policy.description) details.append(make('p', policy.description));
        }
      }
      details.append(make('p', `Source size: ${row.size_bytes ? (row.size_bytes / 1048576).toFixed(1) + ' MB' : 'Not supplied'}. Recording license: ${row.license || 'Unverified'}.`));
      content.append(sources, details); article.append(content); return article;
    }
    function albumKey(row) { return row.provider + ':' + (row.album ? row.provider_item_id : row.id); }
    function importedForAlbum(key) {
      if (importBusy || importJob?.state === 'running') return null;
      return (importJob?.items || []).find(item => { const record = selected.get(item.id) || item.saved_record; return ['imported', 'duplicate'].includes(item.state) && record && albumKey(record) === key; });
    }
    function syncArtworkButtons() {
      for (const root of [reviewPane, importStatus]) {
        root.querySelectorAll('[data-save-artwork]').forEach(button => { const key = button.dataset.saveArtwork; button.disabled = artworkSaving.has(key) || !artworkChoices.has(key) || !importedForAlbum(key); });
        root.querySelectorAll('[data-choose-artwork]').forEach(button => { button.disabled = artworkSaving.has(button.dataset.chooseArtwork); });
        root.querySelectorAll('[data-artwork-hint]').forEach(hint => { if (artworkMessages.has(hint.dataset.artworkHint)) hint.textContent = artworkMessages.get(hint.dataset.artworkHint); });
        root.querySelectorAll('[data-artwork-credit]').forEach(input => { input.disabled = artworkSaving.has(input.dataset.artworkCredit) || !artworkChoices.has(input.dataset.artworkCredit); });
      }
    }
    function artworkControls(row) {
      const key = albumKey(row); const section = make('section', '', 'biggy-album-artwork');
      section.append(make('strong', 'Album image · ' + (row.album || row.title)));
      const hint = make('p', 'Choose a PNG, JPEG or WebP you own or have permission to use (up to 4 MB / 4096 pixels). Save links it to this imported album. Existing artwork is never overwritten.');
      hint.dataset.artworkHint = key; if (artworkMessages.has(key)) hint.textContent = artworkMessages.get(key); else if (row.artwork?.saved) hint.textContent = 'An album image is saved. Existing artwork will not be overwritten. Reopen the album in Library after scanning.';
      const input = make('input'); input.type = 'file'; input.accept = 'image/png,image/jpeg,image/webp'; input.hidden = true;
      input.setAttribute('aria-label', 'Choose image for album ' + (row.album || row.title));
      const image = make('img'); image.alt = 'Selected cover for ' + (row.album || row.title); image.hidden = true;
      const choice = artworkChoices.get(key); if (choice) { image.src = choice.preview; image.hidden = false; }
      const choose = button('Choose album image', () => input.click()); choose.dataset.chooseArtwork = key;
      const creditLabel = make('label', 'Image credit, license and source (optional)');
      const credit = make('textarea'); credit.rows = 2; credit.maxLength = 1500; credit.setAttribute('aria-label', 'Image credit, license and source for ' + (row.album || row.title)); credit.value = choice?.credit || row.artwork?.credit || ''; credit.dataset.artworkCredit = key; credit.disabled = !choice;
      credit.addEventListener('input', () => { const current = artworkChoices.get(key); if (current) current.credit = credit.value; }); creditLabel.append(credit);
      const save = button('Save album image', async () => {
        const imported = importedForAlbum(key), selectedImage = artworkChoices.get(key);
        if (!imported || !selectedImage || artworkSaving.has(key)) return;
        artworkSaving.add(key); artworkMessages.set(key, 'Validating and saving selected album image…'); syncArtworkButtons();
        save.disabled = true; choose.disabled = true; hint.textContent = 'Validating and saving selected album image…';
        try {
          const {response, data:result} = await requestJson('/biggy-music/discovery/artwork', {method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json',Accept:'application/json'},body:JSON.stringify({action:'attach_album_artwork',job_id:importJob.id,track_id:imported.id,image:{mime:selectedImage.mime,data:selectedImage.data,credit:selectedImage.credit || ''}})});
          if (!response.ok) throw new Error(result.error || 'Artwork unavailable');
          artworkMessages.set(key, result.note || 'Album image saved. Reopen Navidrome Albums after scanning to refresh; playback is unchanged.');
        } catch(error) { artworkMessages.set(key, 'Album image save not confirmed: ' + error.message + '. Check status; retrying the same image is safe.'); }
        finally { artworkSaving.delete(key); syncArtworkButtons(); }
      });
      save.dataset.saveArtwork = key; save.disabled = !choice || !importedForAlbum(key);
      input.addEventListener('change', async () => {
        const file = input.files?.[0]; if (!file) return;
        if (!['image/png','image/jpeg','image/webp'].includes(file.type) || file.size > 4 * 1024 * 1024 || !file.size) { hint.textContent = 'Choose a PNG, JPEG or WebP image no larger than 4 MB.'; return; }
        if (!artworkChoices.has(key) && artworkChoices.size >= 10) { hint.textContent = 'Finish these ten album images before selecting more.'; return; }
        try {
          const data = await new Promise((resolve,reject) => { const reader = new FileReader(); reader.onerror = reject; reader.onload = () => resolve(String(reader.result).split(',')[1]); reader.readAsDataURL(file); });
          if (!panel.isConnected) return;
          const old = artworkChoices.get(key); if (old) URL.revokeObjectURL(old.preview);
          const preview = URL.createObjectURL(file); artworkChoices.set(key, {mime:file.type,data,preview,credit:credit.value}); credit.disabled = false; image.src = preview; image.hidden = false;
          artworkMessages.set(key, 'Image selected for ' + (row.album || row.title) + '. It has not been saved. Add credit if needed, then press Save album image after import.');
          syncArtworkButtons();
        } catch(_) { hint.textContent = 'Could not read the selected image; nothing was saved.'; }
      });
      section.append(hint, input, image, choose, creditLabel, save); return section;
    }
    function renderReview() {
      stopPreview(); const ready = importReady(); const held = selected.size - ready.length;
      reviewPane.replaceChildren(make('h3', 'Review selections'),
        make('p', `${selected.size} tracks · ${ready.length} import-ready · ${held} held. Listen before choosing what to import.`));
      if (ready.length > 10) reviewPane.append(make('p', 'More than 10 tracks are selected. Choose up to 10 for a batch, or use Download / Import this track beside a recording below.'));
      selected.forEach(row => reviewPane.append(renderRow(row, true))); reviewPane.hidden = false;
      reviewed = true; importButton.disabled = importBusy;
      importButton.textContent = ready.length > 10 ? 'Batch too large — choose tracks' : (ready.length ? `Download / Import (${ready.length})` : 'Why import is held');
      if (!ready.length) reviewPane.prepend(make('p', 'No selected track can be imported yet. No download started. The source has not supplied qualifying recording-download permission or a supported file. Source-player listening is separate. Choose a track with a recording license or an audited artist download policy; the exact reason is shown per track.', 'biggy-find-held'));
      const albums = new Map(); selected.forEach(row => { if (!albums.has(albumKey(row))) albums.set(albumKey(row), row); });
      albums.forEach(row => reviewPane.append(artworkControls(row)));
      reviewPane.scrollIntoView({block: 'nearest'});
    }
    function renderImport(job) {
      importStatus.replaceChildren(make('strong', 'Selected import: ' + job.state));
      for (const item of job.items || []) {
        const row = make('div', '', 'biggy-import-item');
        const title = selected.get(item.id)?.title || item.title || item.id;
        const state = item.state === 'imported' || item.state === 'duplicate' ? (item.library_visible ? 'Visible in library' : 'Saved safely — waiting for library scan') : item.state;
        row.append(make('span', title + ' • ' + state));
        if (item.total_bytes) {
          const progress = make('progress'); progress.max = item.total_bytes; progress.value = item.received_bytes || 0;
          progress.setAttribute('aria-label', 'Download progress for ' + title); row.append(progress);
        }
        if (item.error) row.append(make('p', item.error));
        if (item.artwork_notice) row.append(make('p', item.artwork_notice));
        if (item.library_visible && /^[A-Za-z0-9_-]{1,128}$/.test(item.library_album_id || '')) row.append(button('Open album in Library', () => {
          try { if (!frame.contentWindow.location.pathname.startsWith('/biggy-music/')) throw new Error('Library still opening'); frame.contentWindow.location.hash = '#/album/' + item.library_album_id + '/show'; setOpen(false); }
          catch (_) { status.textContent = 'Open Library → Albums to view this imported album; playback is unchanged.'; }
        }));
        importStatus.append(row);
      }
      const savedAlbums = new Map();
      for (const item of job.items || []) { if (['imported', 'duplicate'].includes(item.state) && item.saved_record) { const key = albumKey(item.saved_record); if (!savedAlbums.has(key)) savedAlbums.set(key, item.saved_record); } }
      if (savedAlbums.size) { const heading = make('h3', 'Imported albums & artwork'); importStatus.append(heading); savedAlbums.forEach(record => importStatus.append(artworkControls(record))); }
      checkImport.hidden = false;
      retryImport.hidden = !['partial', 'interrupted'].includes(job.state);
      retryImport.disabled = importBusy; syncArtworkButtons();
    }
    async function requestJson(url, options = {}) {
      const controller = new AbortController(); let timer;
      try {
        return await Promise.race([(async () => { const response = await fetch(url, {...options, signal:controller.signal}); return {response, data:await response.json()}; })(),
          new Promise((_, reject) => { timer = setTimeout(() => { controller.abort(); reject(new Error('Request timed out; check retained status before retrying the same action')); }, 45000); })]);
      } finally { clearTimeout(timer); }
    }
    async function pollImport() {
      if (!importJob || !panel.isConnected) return;
      const generation = importGeneration; const jobId = importJob.id;
      try {
        const {response, data:job} = await requestJson('/biggy-music/discovery/imports/' + encodeURIComponent(jobId), {credentials: 'same-origin', headers: {Accept: 'application/json'}});
        if (generation !== importGeneration || !panel.isConnected) return;
        if (!response.ok) throw new Error(job.error || 'Import status unavailable');
        importJob = job; renderImport(job);
        const running = job.state === 'running';
        importBusy = running; recentImports.disabled = running; chooseImport.disabled = running; syncArtworkButtons(); syncTrackImportButtons();
        retryImport.disabled = running;
        importButton.disabled = importBusy || selected.size === 0;
        const pendingLibrary = (job.items || []).some(i => ['imported', 'duplicate'].includes(i.state) && !i.library_visible);
        if (running || (pendingLibrary && visibilityPolls++ < 60)) importTimer = setTimeout(pollImport, 2000);
      } catch (error) {
        if (generation !== importGeneration || !panel.isConnected) return;
        importStatus.replaceChildren(make('p', 'Status temporarily unavailable. Your import job is retained; reopen Find Music to check it. ' + error.message));
        importBusy = false; recentImports.disabled = false; chooseImport.disabled = false; syncTrackImportButtons();
      }
    }
    function newRequestId() {
      if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
      const bytes = crypto.getRandomValues(new Uint8Array(16)); bytes[6] = (bytes[6] & 15) | 64; bytes[8] = (bytes[8] & 63) | 128;
      const hex = [...bytes].map(b => b.toString(16).padStart(2, '0')).join('');
      return `${hex.slice(0,8)}-${hex.slice(8,12)}-${hex.slice(12,16)}-${hex.slice(16,20)}-${hex.slice(20)}`;
    }
    function syncTrackImportButtons() {
      reviewPane.querySelectorAll('[data-import-track]').forEach(button => { button.disabled = importBusy; });
    }
    async function importSelected(retry, explicitRows = null) {
      const rows = explicitRows || importReady();
      if (importBusy || (!retry && (!reviewed || rows.length < 1 || rows.length > 10 ||
          rows.some(row => !row.eligible || !row.review_fingerprint || selected.get(row.id) !== row)))) return;
      importBusy = true; recentImports.disabled = true; chooseImport.disabled = true; importGeneration++; clearTimeout(importTimer); importButton.disabled = true; retryImport.disabled = true; syncTrackImportButtons();
      const selections = retry ? importJob.selections : rows.map(row => ({provider: row.provider, provider_item_id: row.provider_item_id, id: row.id, review_fingerprint: row.review_fingerprint}));
      const previousJob = importJob;
      const requestId = retry ? importJob.id : newRequestId();
      const url = '/biggy-music/discovery/imports' + (retry ? '/' + requestId + '/retry' : '');
      importJob = {id: requestId, selections, items: [], state: 'submitting'}; checkImport.hidden = false;
      try { localStorage.setItem('biggy-selected-import-job', requestId); } catch (_) { /* optional */ }
      try {
        const {response, data:job} = await requestJson(url, {method: 'POST', credentials: 'same-origin', headers: {'Content-Type': 'application/json', Accept: 'application/json'}, body: JSON.stringify({action: 'import_selected', request_id: requestId, selections})});
        if (!response.ok) {
          if (response.status >= 500) throw new Error(job.error || 'Server outcome uncertain; checking retained job');
          importJob = previousJob;
          try { if (previousJob?.id) localStorage.setItem('biggy-selected-import-job', previousJob.id); else localStorage.removeItem('biggy-selected-import-job'); } catch (_) { /* optional */ }
          throw new Error(job.error || 'Selected import could not start');
        }
        importJob = job; visibilityPolls = 0;
        try { localStorage.setItem('biggy-selected-import-job', job.id); } catch (_) { /* in-memory still works */ }
        renderImport(job); importStatus.scrollIntoView({block: 'nearest'}); clearTimeout(importTimer); importTimer = setTimeout(pollImport, 500);
      } catch (error) {
        importBusy = false; recentImports.disabled = false; chooseImport.disabled = false; syncTrackImportButtons(); importButton.disabled = importBusy || selected.size === 0; retryImport.disabled = false;
        importStatus.replaceChildren(make('p', 'Could not confirm import: ' + error.message + '. Checking retained job status.'));
        clearTimeout(importTimer); if (importJob) importTimer = setTimeout(pollImport, 500);
      }
    }
    try {
      const previous = localStorage.getItem('biggy-selected-import-job');
      if (previous && /^[0-9a-f-]{36}$/.test(previous)) { importJob = {id: previous}; checkImport.hidden = false; importTimer = setTimeout(pollImport, 500); }
    } catch (_) { /* storage optional */ }
    async function search(page = 0) {
      stop(); const q = query.value.trim();
      if (!q) { status.textContent = 'Enter an artist, song, album or genre.'; return; }
      const current = `${provider.value}|${field.value}|${q}`;
      if (page === 0 || current !== signature) {
        page = 0; results.replaceChildren(); seen.clear(); loaded.clear(); syncLoaded(); selected.clear(); syncCount(); reviewPane.hidden = true; signature = current;
      }
      next.hidden = true; nextPage = null;
      const controller = new AbortController(); active = controller; const run = generation;
      submit.disabled = true; cancel.hidden = false; status.textContent = 'Searching source metadata…';
      const timeout = setTimeout(() => controller.abort(), 60000);
      try {
        const params = new URLSearchParams({provider: provider.value, field: field.value, q, page: String(page)});
        const response = await fetch(`/biggy-music/discovery/search?${params}`, {signal: controller.signal, credentials: 'same-origin', headers: {'Accept': 'application/json'}});
        const data = await response.json();
        if (run !== generation || !panel.isConnected || menu.hidden) return;
        if (!response.ok) throw new Error(data.error + (data.retry_after ? ` Retry after ${data.retry_after} seconds.` : ''));
        let added = 0;
        for (const row of data.results || []) {
          const key = row.sha1 && /^[a-f0-9]{40}$/i.test(row.sha1) ? row.sha1.toLowerCase() : row.id;
          if (seen.has(key)) continue;
          seen.add(key); loaded.set(row.id, row); results.append(renderRow(row)); added++;
        }
        syncLoaded(); nextPage = data.next_page; next.hidden = nextPage == null;
        status.textContent = (seen.size ? `${seen.size} unique results. ${added} added. ` : 'No results found. ') + (data.note || '');
      } catch (error) {
        if (run === generation && panel.isConnected && !menu.hidden) status.textContent = error.name === 'AbortError' ? 'Search stopped or timed out. Try again.' : `Search failed: ${error.message || 'Source unavailable.'}`;
      } finally {
        clearTimeout(timeout);
        if (run === generation) { active = null; submit.disabled = false; cancel.hidden = true; }
      }
    }
    form.addEventListener('submit', event => { event.preventDefault(); search(0); });
    const reset = () => { stop(); next.hidden = true; nextPage = null; results.replaceChildren(); seen.clear(); loaded.clear(); syncLoaded(); selected.clear(); syncCount(); reviewPane.hidden = true; status.textContent = 'Search options changed. Run a new search.'; };
    provider.addEventListener('change', reset); field.addEventListener('change', reset); query.addEventListener('input', reset);
    const keydown = event => {
      if (event.key === 'Escape' && !menu.hidden) { event.preventDefault(); event.stopImmediatePropagation(); setOpen(false); }
    };
    panel.addEventListener('keydown', keydown, true);
    const observer = new MutationObserver(() => {
      const library = panel.dataset.audioView === 'library'; toggle.hidden = !library;
      if (!library && !menu.hidden) { stop(); stopPreview(); menu.hidden = true; frame.hidden = false; toggle.setAttribute('aria-expanded', 'false'); }
    });
    observer.observe(panel, {attributes: true, attributeFilter: ['data-audio-view']});
    toggle.hidden = panel.dataset.audioView !== 'library';
    window.addEventListener('pagehide', stopPreview);
    const removal = new MutationObserver(() => {
      if (!panel.isConnected) { stop(); stopPreview(); window.removeEventListener('pagehide', stopPreview); clearTimeout(importTimer); observer.disconnect(); removal.disconnect(); selected.clear(); seen.clear(); loaded.clear(); artworkChoices.forEach(choice => URL.revokeObjectURL(choice.preview)); artworkChoices.clear(); artworkSaving.clear(); artworkMessages.clear(); }
    }); removal.observe(document.body, {childList: true});
  }};
})();
