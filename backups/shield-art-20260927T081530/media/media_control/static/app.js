'use strict';
// Standalone service is loopback-only; embedded panel uses Biggy's current origin.
if (!location.pathname.startsWith('/biggy-media/')) {
  document.getElementById('music-library-link').href = 'http://127.0.0.1:8790/biggy-music/';
}
const panel = document.getElementById('players');
const statusLine = document.getElementById('status');
const refreshButton = document.getElementById('refresh');
const token = document.querySelector('meta[name="media-token"]').content;
let busy = false;
function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}
async function request(path, options) {
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Request failed');
  return data;
}
function disableAll() {
  document.querySelectorAll('button:not([data-view]),input,select:not([data-presentation])').forEach(node => { if (!node.closest("#shield-remotes")) node.disabled = true; });
}
async function command(player, action, value) {
  if (busy) return;
  busy = true; disableAll();
  statusLine.textContent = `Updating ${player.name}…`;
  let message;
  try {
    const result = await request('api/control', {method: 'POST', headers: {'Content-Type': 'application/json', 'X-Media-Token': token}, body: JSON.stringify({pid: player.pid, action, value})});
    message = result.outcome === 'accepted'
      ? `${player.name}: Pandora request accepted. Confirm sound at the speaker.`
      : `${player.name}: change verified by device readback.`;
  } catch (error) {
    message = `${error.message} Check current state before trying again.`;
  }
  busy = false;
  await refresh(message);
}
function render(data) {
  const duck = data.ducking || {};
  document.getElementById('duck-status').textContent = duck.error || '';
  panel.replaceChildren();
  for (const player of data.players) {
    const card = element('article', undefined, 'speaker');
    card.append(element('h2', player.name), element('p', player.model, 'detail'));
    const state = player.state || {};
    const grouped = data.groups.some(group => (group.players || []).some(p => String(p.pid) === String(player.pid)));
    card.append(element('p', player.error || `${player.model?.includes('AVR') ? 'HEOS music · ' : ''}${state.state || 'Unknown'} · Volume ${state.level ?? 'unknown'} · ${state.mute === 'on' ? 'Muted' : state.mute === 'off' ? 'Unmuted' : 'Mute unknown'}${grouped ? ' · Grouped' : ''}`, 'state'));
    const disabled = !data.controls_enabled || !!player.error || grouped;
    const controls = element('div', undefined, 'controls');
    for (const [label, action, value] of [['Play','play'],['Pause','pause'],['Stop','stop'],[state.mute === 'on' ? 'Unmute' : 'Mute','mute',state.mute !== 'on']]) {
      const button = element('button', label);
      button.disabled = disabled;
      button.addEventListener('click', () => command(player, action, value));
      controls.append(button);
    }
    const volume = element('div', undefined, 'volume');
    const label = element('label', 'Volume');
    const input = element('input');
    input.id = `volume-${player.pid}`; label.htmlFor = input.id;
    input.type = 'number'; input.min = '0'; input.max = '100'; input.step = '1'; input.value = state.level ?? ''; input.disabled = disabled;
    const set = element('button', 'Set volume'); set.disabled = disabled;
    set.addEventListener('click', () => {
      const value = Number(input.value);
      if (!input.value || !Number.isInteger(value) || value < 0 || value > 100) {statusLine.textContent = 'Enter a whole number from 0 to 100.'; return;}
      command(player, 'volume', value);
    });
    volume.append(label, input, set); card.append(controls, volume); panel.append(card);
  }
}
async function refresh(message) {
  if (busy) return;
  busy = true; disableAll();
  try {
    const data = await request('api/snapshot');
    render(data);
    renderPandoraRooms(data);
    await refreshAvr();
    try {
      const catalog = await request('api/pandora');
      pandoraStations = catalog.stations;
      pandoraStatus.textContent = catalog.truncated ? 'First 500 stations' : '';
      pandoraFilter.disabled = false;
      renderPandoraStations();
    } catch (error) {
      pandoraStations = []; renderPandoraStations();
      pandoraStatus.textContent = error.message;
    }
    statusLine.textContent = message || '';
  } catch (error) {
    statusLine.textContent = `${message ? message + ' ' : ''}${error.message} Displayed values may be stale; controls disabled.`;
  } finally { busy = false; refreshButton.disabled = false; }
}
const pandoraRoom = document.getElementById('pandora-room');
const pandoraStation = document.getElementById('pandora-station');
const pandoraFilter = document.getElementById('pandora-filter');
const pandoraPlay = document.getElementById('pandora-play');
const pandoraStatus = document.getElementById('pandora-status');
let pandoraStations = [];
let pandoraPlayers = [];
function updatePandoraPlay() {
  pandoraPlay.disabled = !pandoraRoom.value || !pandoraStation.value || pandoraRoom.disabled;
}
function renderPandoraRooms(data) {
  const previous = pandoraRoom.value;
  pandoraPlayers = data.players.filter(p => !p.error && !data.groups.some(g => (g.players || []).some(x => String(x.pid) === String(p.pid))));
  pandoraRoom.replaceChildren(new Option('Choose a room', ''));
  for (const player of pandoraPlayers) pandoraRoom.add(new Option(player.name, String(player.pid)));
  pandoraRoom.value = previous;
  pandoraRoom.disabled = !data.controls_enabled || !pandoraPlayers.length;
}
function renderPandoraStations() {
  const previous = pandoraStation.value;
  const query = pandoraFilter.value.toLocaleLowerCase();
  pandoraStation.replaceChildren(new Option('Choose a station', ''));
  for (const station of pandoraStations.filter(s => s.name.toLocaleLowerCase().includes(query))) {
    pandoraStation.add(new Option(station.name, station.id));
  }
  pandoraStation.value = previous;
  pandoraStation.disabled = !pandoraStations.length;
  updatePandoraPlay();
}
pandoraRoom.addEventListener('change', updatePandoraPlay);
pandoraStation.addEventListener('change', updatePandoraPlay);
pandoraFilter.addEventListener('input', renderPandoraStations);
pandoraPlay.addEventListener('click', () => {
  const player = pandoraPlayers.find(p => String(p.pid) === pandoraRoom.value);
  if (player && pandoraStation.value) command(player, 'pandora', pandoraStation.value);
});
async function refreshAvr() {
  const section = document.getElementById('avr');
  section.replaceChildren(element('h2', 'Living Room · Denon AVR-S970H'));
  try {
    const receiver = await request('api/avr');
    const state = receiver.state;
    const controlsEnabled = receiver.controls_enabled;
    const powered = state.power === 'ON';
    const source = receiver.inputs.find(i => i.value === state.input);
    const mode = receiver.sound_modes.find(m => m.value === state.sound_mode);
    section.append(element('p', `${powered ? 'On' : 'Off'} · ${source?.label || state.input} · Volume ${state.volume} · ${state.mute ? 'Muted' : 'Unmuted'} · ${mode?.label || state.sound_mode}`, 'state'));
    const send = (field, value) => command(receiver, 'avr', {field, value, expected: state});
    const visual = element('div', undefined, 'avr-visual');
    const graphic = element('div', undefined, 'avr-graphic');
    const primary = element('div', undefined, 'avr-primary');
    const photo = element('img', undefined, 'avr-photo');
    photo.src = 'denon-avr-s970h.webp'; photo.alt = 'Denon AVR-S970H front panel'; photo.draggable = false;
    graphic.append(photo);
    const display = element('div', undefined, 'avr-display');
    const sourceLine = element('div', undefined, 'avr-display-top');
    sourceLine.append(element('span', powered ? (source?.label || state.input) : 'MAIN ZONE OFF'), element('strong', String(state.volume)));
    const modeLine = element('div', undefined, 'avr-display-bottom');
    modeLine.append(element('span', mode?.label || state.sound_mode), element('span', state.mute ? 'MUTED' : 'UNMUTED'));
    display.append(sourceLine, modeLine); graphic.append(display);
    const overlayButton = (text, label, className, disabled, click) => {
      const button = element('button', text, `avr-overlay ${className}`);
      button.type = 'button'; button.title = label; button.setAttribute('aria-label', label);
      button.disabled = disabled; button.addEventListener('click', click); return button;
    };
    primary.append(overlayButton('⏻', powered ? 'Turn main zone off' : 'Turn main zone on', `avr-power ${powered ? 'is-on' : ''}`, !controlsEnabled, () => send('power', powered ? 'OFF' : 'ON')));
    const focusControl = id => { const control = document.getElementById(id); control.focus(); control.scrollIntoView({block:'nearest',behavior:'smooth'}); };
    primary.append(overlayButton('INPUT', 'Choose receiver input below', 'avr-source-knob', !controlsEnabled || !powered, () => focusControl('avr-input')));
    const volumeKeys = element('div', undefined, 'avr-volume-keys');
    for (const [label, offset] of [['−', -0.5], ['+', 0.5]]) {
      const value = state.volume + offset;
      volumeKeys.append(overlayButton(label, offset < 0 ? 'Lower receiver volume by 0.5' : 'Raise receiver volume by 0.5', 'avr-volume-key', !controlsEnabled || !powered || state.volume_max === undefined || value < 0 || value > state.volume_max, () => send('volume', value)));
    }
    primary.append(volumeKeys);
    primary.append(overlayButton(state.mute ? 'UNMUTE' : 'MUTE', state.mute ? 'Unmute receiver' : 'Mute receiver', 'avr-mute', !controlsEnabled || !powered, () => send('mute', !state.mute)));
    primary.append(overlayButton('SOUND MODE', 'Choose sound mode below', 'avr-mode', !controlsEnabled || !powered, () => focusControl('avr-sound_mode')));
    visual.append(graphic, primary);
    const layout = element('div', undefined, 'avr-layout');
    layout.append(visual); section.append(layout);
    const fields = element('div', undefined, 'avr-fields');
    for (const [title, field, options] of [['Input','input',receiver.inputs], ['Sound mode','sound_mode',receiver.sound_modes]]) {
      const group = element('div', undefined, 'avr-choice');
      const label = element('label', title); const select = element('select');
      select.id = `avr-${field}`; label.htmlFor = select.id;
      select.add(new Option(`Choose ${title.toLowerCase()}`, ''));
      for (const option of options) select.add(new Option(option.label, option.value));
      select.value = options.some(o => o.value === state[field]) ? state[field] : '';
      select.disabled = !controlsEnabled || !powered;
      const apply = element('button', `Set ${title.toLowerCase()}`);
      const update = () => {apply.disabled = select.disabled || !select.value || select.value === state[field];};
      select.addEventListener('change', update); update();
      apply.addEventListener('click', () => send(field, select.value));
      group.append(label, select, apply); fields.append(group);
    }
    const group = element('div', undefined, 'avr-choice'); const label = element('label', 'Volume');
    const volume = element('input'); volume.id = 'avr-volume'; label.htmlFor = volume.id;
    volume.type = 'number'; volume.min = '0'; volume.max = String(state.volume_max ?? state.volume); volume.step = '0.5'; volume.value = String(state.volume);
    volume.disabled = !controlsEnabled || !powered || state.volume_max === undefined;
    const apply = element('button', 'Set volume'); apply.disabled = volume.disabled;
    apply.addEventListener('click', () => {
      if (!volume.value || !volume.checkValidity()) {statusLine.textContent = 'Enter a receiver volume within the displayed limit, in steps of 0.5.'; return;}
      send('volume', Number(volume.value));
    });
    group.append(label, volume, apply); fields.append(group); layout.append(fields);
  } catch (error) {
    section.append(element('p', error.message, 'detail'));
  }
}
// Local presentation graph: owner-reported topology, never discovered device state.
// IDs distinguish physical objects from their driver channels for a future Prism adapter.
const audioRoom = Object.freeze({
  id: 'audio:living-room', layout: '5.1.2', provenance: 'owner-reported',
  objects: [
    {id:'avr', name:'Denon AVR-S970H', kind:'receiver', detail:'Main-zone controls are on Receiver. Channel wiring is owner-reported.'},
    {id:'tv', name:'Hisense 85″ U6', kind:'display', detail:'Above the cabinet. Ethernet connected, owner-reported; IP address and router identity not yet verified.'},
    {id:'cabinet', name:'TV cabinet', kind:'furniture', detail:'Below the Hisense display; rack to its right, subwoofer to its left.'},
    {id:'rack', name:'Media rack', kind:'rack', detail:'Immediately to the right of the cabinet, with the right tower alongside. Illustration references the supplied rack photo; rack internals are not a live inventory.'},
    {id:'shield', name:'Living Room SHIELD', kind:'source', detail:'Above the Denon on the media rack. Connection port not yet verified.'},
    {id:'front-left', name:'Left Klipsch R-26FA', kind:'speaker', detail:'One physical tower, two independent connections: Front Left and Height Left.'},
    {id:'front-right', name:'Right Klipsch R-26FA', kind:'speaker', detail:'Beside the media rack, close to the cabinet. One physical tower, two independent connections: Front Right and Height Right.'},
    {id:'center', name:'Bose Smart Soundbar', kind:'speaker', detail:'Center role and AVR wiring reported by owner. Exact Bose model, connector and compatibility remain unverified.'},
    {id:'sub', name:'Klipsch R-12DW1', kind:'subwoofer', detail:'Subwoofer on the floor between the cabinet and left R-26FA; model designation as supplied by owner.'},
    {id:'surround-left', name:'Left Klipsch R-41M', kind:'speaker', detail:'Left surround / rear fill, shown behind the listening position; exact placement is illustrative.'},
    {id:'surround-right', name:'Right Klipsch R-41M', kind:'speaker', detail:'Right surround / rear fill, shown behind the listening position; exact placement is illustrative.'}
  ],
  channels: [
    {id:'FL', label:'Front Left', object:'front-left', direction:'forward'},
    {id:'FR', label:'Front Right', object:'front-right', direction:'forward'},
    {id:'C', label:'Center', object:'center', direction:'forward'},
    {id:'SL', label:'Surround Left', object:'surround-left', direction:'forward'},
    {id:'SR', label:'Surround Right', object:'surround-right', direction:'forward'},
    {id:'LFE', label:'Subwoofer', object:'sub', direction:'omnidirectional'},
    {id:'HL', label:'Height Left', object:'front-left', direction:'upward'},
    {id:'HR', label:'Height Right', object:'front-right', direction:'upward'}
  ],
  relationships: [
    {from:'tv', relation:'above', to:'cabinet'},
    {from:'center', relation:'above', to:'tv'},
    {from:'rack', relation:'right of', to:'cabinet'},
    {from:'sub', relation:'left of', to:'cabinet'},
    {from:'sub', relation:'right of', to:'front-left'},
    {from:'avr', relation:'on', to:'rack'},
    {from:'shield', relation:'above', to:'avr'},
    {from:'front-left', relation:'left of', to:'cabinet'},
    {from:'front-right', relation:'right of', to:'rack'}
  ]
});
function renderRoomLayout() {
  const room = document.getElementById('room-layout');
  const heading = element('div', undefined, 'room-heading');
  heading.append(element('h2', 'Living Room · 5.1.2'));
  room.append(heading);
  const speaker = (id, x, y, small, label) => `<g data-object="${id}" role="button" tabindex="0" aria-label="${label}" aria-pressed="false" transform="translate(${x} ${y})"><rect width="${small ? 44 : 56}" height="${small ? 64 : 142}" rx="4" fill="url(#cab)" stroke="#52616a"/><circle cx="${small ? 22 : 28}" cy="${small ? 16 : 24}" r="${small ? 7 : 11}" fill="#171c20" stroke="#bd8050"/><circle cx="${small ? 22 : 28}" cy="${small ? 43 : 66}" r="${small ? 15 : 20}" fill="url(#copper)" stroke="#bd8050"/><circle cx="${small ? 22 : 28}" cy="${small ? 43 : 66}" r="5" fill="#30251f"/>${small ? '' : '<circle cx="28" cy="111" r="20" fill="url(#copper)" stroke="#bd8050"/><circle cx="28" cy="111" r="5" fill="#30251f"/><path d="M1 0L12 -12H46L55 0" fill="#1c252c" stroke="#63737c"/><ellipse cx="29" cy="-5" rx="13" ry="4" fill="#b27a4c"/>'}</g>`;
  // Three short rays share one origin; the arrowhead and stroke match the copper drivers.
  const soundArrows = (channel, x, y, direction) => {
    const paths = [-22, 0, 22].map(spread => {
      const angle = (direction + spread) * Math.PI / 180;
      const endX = (x + 34 * Math.cos(angle)).toFixed(1);
      const endY = (y + 34 * Math.sin(angle)).toFixed(1);
      return `<path d="M${x} ${y}L${endX} ${endY}"/>`;
    }).join('');
    return `<g class="sound-arrows" data-channel="${channel}" aria-hidden="true">${paths}</g>`;
  };
  const graphic = element('div');
  graphic.innerHTML = `<svg class="room-diagram" viewBox="0 0 960 520" role="group" aria-label="Living Room equipment and illustrative 5.1.2 sound directions">
  <defs><marker id="sound-arrowhead" viewBox="0 0 6 6" refX="5" refY="3" markerWidth="4" markerHeight="4" orient="auto"><path d="M0 0L6 3L0 6Z" fill="#bd8050"/></marker><linearGradient id="cab" x2="1" y2="0"><stop stop-color="#1e2a32"/><stop offset=".5" stop-color="#10171c"/><stop offset="1" stop-color="#25333c"/></linearGradient><radialGradient id="copper"><stop stop-color="#523528"/><stop offset=".3" stop-color="#db9b60"/><stop offset=".8" stop-color="#99603d"/><stop offset="1" stop-color="#372d29"/></radialGradient><linearGradient id="screen" x2="1" y2="1"><stop stop-color="#142f40"/><stop offset=".5" stop-color="#16423d"/><stop offset="1" stop-color="#0b1827"/></linearGradient></defs>
  <path d="M85 20H920V285L950 510H20L85 285Z" fill="none" stroke="#223740"/>
  <path d="M85 285H920M85 285L300 505M920 285L690 505" fill="none" stroke="#223740"/>

  <g data-object="tv" tabindex="0" role="button" aria-label="Hisense 85 inch U6" aria-pressed="false"><rect x="273" y="62" width="369" height="179" rx="5" fill="#020608" stroke="#52616a" stroke-width="4"/><rect x="280" y="69" width="355" height="163" fill="url(#screen)"/><path d="M280 218Q360 103 450 170T635 104V232H280" fill="#336358" opacity=".35"/><text x="458" y="146" text-anchor="middle" style="fill:#d5e9e5;font-size:22px">Hisense 85″ U6</text></g>
  <g data-object="center" tabindex="0" role="button" aria-label="Bose Smart Soundbar, reported center channel" aria-pressed="false"><rect x="351" y="25" width="213" height="23" rx="11" fill="url(#cab)" stroke="#63737c"/><text x="457" y="41" text-anchor="middle" style="font-size:11px">Bose Smart Soundbar · C</text></g>
  <g data-object="cabinet" tabindex="0" role="button" aria-label="TV cabinet" aria-pressed="false"><rect x="275" y="254" width="364" height="59" rx="4" fill="#29312e" stroke="#63716b"/><path d="M395 255V310M517 255V310" stroke="#63716b"/><path d="M294 313V322M619 313V322" stroke="#63716b" stroke-width="7"/><text x="457" y="289" text-anchor="middle">Cabinet</text></g>
  <g data-object="rack" transform="translate(-80 0)" tabindex="0" role="button" aria-label="Media rack" aria-pressed="false"><rect x="740" y="173" width="92" height="150" rx="4" fill="url(#cab)" stroke="#63737c"/><path d="M747 184H825M747 203H825M747 223H825M747 247H825M747 274H825M747 300H825" stroke="#627077"/><path d="M752 188H819M752 211H819M752 235H819" stroke="#354851" stroke-width="8"/><path d="M754 284H817" stroke="#ba914b" stroke-width="4"/><text x="786" y="344" text-anchor="middle">Media rack</text></g>
  <g data-object="avr" transform="translate(-80 0)" tabindex="0" role="button" aria-label="Denon AVR-S970H" aria-pressed="false"><rect x="734" y="132" width="104" height="38" rx="4" fill="#141c22" stroke="#63737c"/><circle cx="747" cy="150" r="7" fill="#24343b"/><circle cx="825" cy="150" r="9" fill="#24343b"/><rect x="759" y="142" width="51" height="13" fill="#253e3a"/><text x="784" y="152" text-anchor="middle" style="font-size:8px;fill:#a2e2ca">DENON</text></g>
  <g data-object="shield" transform="translate(-80 0)" tabindex="0" role="button" aria-label="Living Room SHIELD" aria-pressed="false"><path d="M754 112H815L819 126H750Z" fill="#202b30" stroke="#65777d"/><path d="M797 113L803 125" stroke="#81c33d" stroke-width="3"/><text x="783" y="104" text-anchor="middle" style="font-size:10px">SHIELD</text></g>
  <g data-object="sub" tabindex="0" role="button" aria-label="Klipsch R-12DW1 subwoofer" aria-pressed="false"><rect x="193" y="254" width="65" height="68" rx="4" fill="url(#cab)" stroke="#52616a"/><circle cx="225" cy="287" r="25" fill="url(#copper)"/><circle cx="225" cy="287" r="8" fill="#30251f"/><text x="205" y="341" text-anchor="middle">LFE</text></g>
  ${speaker('front-left',119,161,false,'Left R-26FA: Front Left and Height Left')}
  ${speaker('front-right',769,161,false,'Right R-26FA: Front Right and Height Right')}
  <text class="channel" x="112" y="326" text-anchor="end">FL · R-26FA</text><text class="channel" x="832" y="326" text-anchor="start">FR · R-26FA</text>
  ${speaker('surround-left',184,438,true,'Left R-41M surround')}${speaker('surround-right',757,438,true,'Right R-41M surround')}
  <text class="channel" x="167" y="470" text-anchor="end">SL</text><text class="channel" x="815" y="470">SR</text>
  <g aria-label="Two theater chairs with a table and lamp between them"><g transform="translate(350 383)" role="img" aria-label="Padded theater recliner"><ellipse cx="50" cy="91" rx="57" ry="12" fill="#020609" opacity=".65"/><rect x="6" y="7" width="88" height="81" rx="20" fill="#162a29" stroke="#648079"/><rect x="17" y="0" width="66" height="57" rx="17" fill="#304a43" stroke="#789488"/><rect x="27" y="6" width="46" height="18" rx="8" fill="#405b50" stroke="#789488"/><path d="M25 32Q50 39 75 32M50 36V53" fill="none" stroke="#607f72"/><rect x="21" y="55" width="58" height="27" rx="10" fill="#3c554a" stroke="#789488"/><rect x="0" y="39" width="19" height="46" rx="9" fill="#2d443d" stroke="#789488"/><rect x="81" y="39" width="19" height="46" rx="9" fill="#2d443d" stroke="#789488"/><circle cx="9.5" cy="50" r="4" fill="#07120f" stroke="#8ca399"/><circle cx="90.5" cy="50" r="4" fill="#07120f" stroke="#8ca399"/><rect x="24" y="83" width="52" height="15" rx="6" fill="#304a43" stroke="#789488"/></g><g transform="translate(500 383)" role="img" aria-label="Padded theater recliner"><ellipse cx="50" cy="91" rx="57" ry="12" fill="#020609" opacity=".65"/><rect x="6" y="7" width="88" height="81" rx="20" fill="#162a29" stroke="#648079"/><rect x="17" y="0" width="66" height="57" rx="17" fill="#304a43" stroke="#789488"/><rect x="27" y="6" width="46" height="18" rx="8" fill="#405b50" stroke="#789488"/><path d="M25 32Q50 39 75 32M50 36V53" fill="none" stroke="#607f72"/><rect x="21" y="55" width="58" height="27" rx="10" fill="#3c554a" stroke="#789488"/><rect x="0" y="39" width="19" height="46" rx="9" fill="#2d443d" stroke="#789488"/><rect x="81" y="39" width="19" height="46" rx="9" fill="#2d443d" stroke="#789488"/><circle cx="9.5" cy="50" r="4" fill="#07120f" stroke="#8ca399"/><circle cx="90.5" cy="50" r="4" fill="#07120f" stroke="#8ca399"/><rect x="24" y="83" width="52" height="15" rx="6" fill="#304a43" stroke="#789488"/></g><g role="img" aria-label="Table and warm reading lamp"><ellipse cx="475" cy="457" rx="22" ry="7" fill="#030708"/><path d="M463 421V455M487 421V455" stroke="#79684e" stroke-width="5"/><rect x="454" y="411" width="42" height="14" rx="5" fill="#68553c" stroke="#a88b5e"/><ellipse cx="475" cy="410" rx="21" ry="6" fill="#8c7250" stroke="#b99b70"/><ellipse cx="475" cy="407" rx="9" ry="3" fill="#be9c62"/><path d="M475 405V386" stroke="#d4b478" stroke-width="3"/><path d="M465 370H485L491 389H459Z" fill="#e4cb95" stroke="#baa271"/><ellipse cx="475" cy="389" rx="16" ry="3" fill="#f3dfa9"/></g></g>
  ${soundArrows('FL',147,272,40)}${soundArrows('FR',797,272,140)}
  ${soundArrows('HL',148,156,-90)}${soundArrows('HR',798,156,-90)}
  ${soundArrows('C',457,48,90)}${soundArrows('LFE',225,287,40)}
  ${soundArrows('SL',206,481,-14)}${soundArrows('SR',779,481,-166)}</svg>`;
  room.append(graphic);
  graphic.title = 'Owner-reported layout; arrows illustrate direction, not live sound.';
  const picker = element('select', undefined, 'room-inspect');
  picker.dataset.presentation = 'true'; picker.setAttribute('aria-label', 'Inspect equipment');
  picker.add(new Option('Inspect equipment…', ''));
  for (const object of audioRoom.objects) picker.add(new Option(object.name, object.id));

  const detail = element('p', '', 'room-detail');
  detail.setAttribute('aria-live', 'polite'); room.append(detail);
  const names = Object.fromEntries(audioRoom.objects.map(object => [object.id, object.name]));
  function select(id) {
    const object = audioRoom.objects.find(item => item.id === id);
    if (!object) return;
    picker.value = id;
    const channels = audioRoom.channels.filter(channel => channel.object === id).map(channel => channel.label);
    detail.textContent = `${object.name} — ${object.detail}${channels.length ? ' Channels: ' + channels.join(', ') + '.' : ''}`;
    graphic.querySelectorAll('[data-object]').forEach(node => node.setAttribute('aria-pressed', String(node.dataset.object === id)));
  }
  picker.addEventListener('change', () => select(picker.value));
  graphic.querySelectorAll('[data-object]').forEach(node => {
    node.addEventListener('click', () => select(node.dataset.object));
    node.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') {event.preventDefault(); select(node.dataset.object);} });
  });
  const relations = element('details', undefined, 'room-relations');
  relations.append(element('summary', 'Equipment details'), picker);
  const list = element('ul');
  for (const edge of audioRoom.relationships) list.append(element('li', `${names[edge.from]} → ${edge.relation} → ${names[edge.to]}`));
  for (const channel of audioRoom.channels) list.append(element('li', `Denon → ${channel.label} → ${names[channel.object]} (${channel.direction}; owner-reported, unverified)`));
  relations.append(list); room.append(relations);
  // Explicit candidate graph for a reviewed Prism adapter; no writes to Prism/network stores.
  room.dataset.relationshipGraph = audioRoom.id;
}

function setAudioView(view) {
  if (!['receiver', 'speakers', 'shields'].includes(view)) return;
  document.body.dataset.view = view;
  if (view === 'shields') refreshShields();
  document.querySelectorAll('.local-nav button').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.view === view)));
  window.scrollTo(0, 0);
}
if (window.parent !== window) document.body.classList.add('embedded');
window.addEventListener('message', event => {
  if (event.origin !== location.origin || event.source !== window.parent) return;
  if (event.data?.type === 'argus-audio-view') setAudioView(event.data.view);
});
document.querySelectorAll('.local-nav button').forEach(button => button.addEventListener('click', () => setAudioView(button.dataset.view)));
document.getElementById('music-library-link').addEventListener('click', event => {
  if (window.parent === window) return;
  event.preventDefault(); window.parent.postMessage({type: 'argus-audio-library'}, location.origin);
});
refreshButton.addEventListener('click', () => refresh());
let selectedShield = 'living-room';
const shieldNames = {'living-room':'Living Room','bedroom':'Master Bedroom'};
let shieldBusy = false;
let shieldRefreshBusy = false;
const shieldCards = new Map();
function shieldButton(label, action, extra = {}) {
  const button = element('button', label, `shield-command shield-${action}`);
  button.type = 'button'; button.disabled = true;
  button.dataset.shieldAction = action;
  button.setAttribute('aria-label', `${shieldNames[selectedShield]} ${extra.app_id ? `open ${label}` : action}`);
  button.addEventListener('click', async () => {
    await shieldCommand(selectedShield, action, extra);
  });
  return button;
}
function renderShieldRemotes() {
  const card = element('article', undefined, 'shield-remote');
  const toolbar = element('div', undefined, 'shield-toolbar');
  const title = element('select', undefined, 'shield-device');
  title.setAttribute('aria-label', 'SHIELD room');
  for (const [id,name] of Object.entries(shieldNames)) {
    const option = element('option', name); option.value = id; title.append(option);
  }
  title.addEventListener('change', () => {
    selectedShield = title.value;
    const entry = shieldCards.get('living-room'); entry.enabled = false; entry.error = ''; entry.appSignature = '';
    entry.state.textContent = 'Connecting…'; updateShieldEnabled(entry);
    entry.card.querySelectorAll('[aria-label]').forEach(control => {
      control.setAttribute('aria-label',control.getAttribute('aria-label').replace(/^(Living Room|Master Bedroom)/,shieldNames[selectedShield]));
    });
    refreshShields();
  });
  const state = element('span', 'Connecting…', 'state'); state.setAttribute('role', 'status');
  toolbar.append(title, state);
  const apps = element('div', undefined, 'shield-apps'); apps.setAttribute('aria-label', 'App shortcuts');
  const remote = element('div', undefined, 'shield-console');
  const navigation = element('div', undefined, 'shield-navigation');
  const modes = element('div', undefined, 'shield-modes');
  const dpad = element('div', undefined, 'shield-dpad');
  dpad.setAttribute('aria-label', 'Directional pad');
  for (const [action, label] of [['up','⌃'],['left','‹'],['select','OK'],['right','›'],['down','⌄']]) dpad.append(shieldButton(label, action));
  const swipe = element('div', 'Swipe to move · Tap to select', 'shield-swipe');
  swipe.hidden = true; swipe.tabIndex = 0; swipe.setAttribute('role', 'button'); swipe.setAttribute('aria-label', 'Swipe pad');
  let start = null;
  swipe.addEventListener('pointerdown', event => {
    if (!event.isPrimary || event.button !== 0 || shieldBusy || !shieldCards.get('living-room').enabled) return;
    start = {x:event.clientX, y:event.clientY, id:event.pointerId}; swipe.setPointerCapture(event.pointerId);
  });
  swipe.addEventListener('pointerup', event => {
    if (!start || start.id !== event.pointerId) return;
    const dx = event.clientX - start.x, dy = event.clientY - start.y; start = null;
    const action = Math.max(Math.abs(dx),Math.abs(dy)) < 22 ? 'select'
      : Math.abs(dx) > Math.abs(dy) ? (dx > 0 ? 'right' : 'left') : (dy > 0 ? 'down' : 'up');
    shieldCommand(selectedShield, action);
  });
  swipe.addEventListener('pointercancel', () => { start = null; });
  swipe.addEventListener('lostpointercapture', () => { start = null; });
  for (const [mode, label] of [['dpad','D-pad'],['swipe','Swipe']]) {
    const button = element('button', label); button.type = 'button'; button.setAttribute('aria-pressed', String(mode === 'dpad'));
    button.addEventListener('click', () => {
      dpad.hidden = mode !== 'dpad'; swipe.hidden = mode !== 'swipe';
      modes.querySelectorAll('button').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
    }); modes.append(button);
  }
  const navKeys = element('div', undefined, 'shield-key-row');
  for (const [action,label] of [['back','‹ Back'],['home','⌂ Home'],['menu','☰ Menu']]) navKeys.append(shieldButton(label,action));
  const playback = element('div', undefined, 'shield-key-row');
  for (const [action,label] of [['rewind','⏪'],['play-pause','⏯'],['fast-forward','⏩']]) playback.append(shieldButton(label,action));
  navigation.append(modes,dpad,swipe,navKeys,playback);
  const tools = element('div', undefined, 'shield-tools');
  const volume = element('div', undefined, 'shield-key-row');
  for (const [action,label] of [['volume-down','−'],['mute','Mute'],['volume-up','+']]) volume.append(shieldButton(label,action));
  const power = element('div', undefined, 'shield-key-row');
  for (const [action,label] of [['wake','Wake'],['sleep','Sleep']]) power.append(shieldButton(label,action));
  const keyboard = element('form', undefined, 'shield-keyboard');
  const label = element('label','Keyboard'); label.htmlFor = 'shield-text';
  const text = element('input'); text.id = 'shield-text'; text.type = 'text'; text.maxLength = 500;
  text.placeholder = 'Select a text field on the TV'; text.autocomplete = 'off'; text.disabled = true; text.className = 'shield-command';
  const send = element('button','Send text','shield-command'); send.type = 'submit'; send.disabled = true;
  keyboard.append(label,text,send);
  keyboard.addEventListener('submit', event => { event.preventDefault(); if (text.value) shieldCommand(selectedShield,'text',{text:text.value}); });
  const editKeys = element('div', undefined, 'shield-key-row');
  for (const [action,label] of [['delete','⌫ Delete'],['enter','Enter']]) editKeys.append(shieldButton(label,action));
  const typing = element('details',undefined,'shield-typing');
  typing.append(element('summary','Keyboard'),keyboard,editKeys);
  volume.setAttribute('aria-label','SHIELD volume');
  tools.append(volume,power,typing);
  remote.append(navigation,tools);
  remote.tabIndex = 0; remote.setAttribute('aria-label','Living Room remote: arrow keys navigate');
  remote.addEventListener('keydown', event => {
    if (event.target.closest('input,button') || event.ctrlKey || event.metaKey || event.altKey) return;
    const action = {ArrowUp:'up',ArrowDown:'down',ArrowLeft:'left',ArrowRight:'right',Enter:'select',' ':'select',Escape:'back'}[event.key];
    if (action) { event.preventDefault(); if (!event.repeat) shieldCommand(selectedShield,action); }
  });
  const workspace = element('div',undefined,'shield-workspace');
  workspace.append(apps,remote);
  apps.addEventListener('keydown', event => {
    const tile = event.target.closest('.shield-app');
    if (!tile || !['ArrowLeft','ArrowRight','ArrowUp','ArrowDown'].includes(event.key)) return;
    event.preventDefault();
    const tiles = [...apps.querySelectorAll('.shield-app')];
    const columns = getComputedStyle(apps).gridTemplateColumns.split(' ').length;
    const delta = {ArrowLeft:-1,ArrowRight:1,ArrowUp:-columns,ArrowDown:columns}[event.key];
    tiles[Math.max(0,Math.min(tiles.length-1,tiles.indexOf(tile)+delta))]?.focus();
  });
  card.append(toolbar,workspace); document.getElementById('shield-remotes').append(card);
  shieldCards.set('living-room',{card,state,apps,enabled:false,error:'',appSignature:''});
}
function updateShieldEnabled(entry) {
  entry.card.querySelector('.shield-device').disabled = shieldBusy;
  entry.card.querySelectorAll('.shield-command').forEach(control => { control.disabled = shieldBusy || !entry.enabled || control.dataset.launchEnabled === 'false'; });
  entry.card.querySelector('.shield-swipe').setAttribute('aria-disabled', String(shieldBusy || !entry.enabled));
}
async function refreshShields() {
  if (shieldBusy || shieldRefreshBusy) return;
  shieldRefreshBusy = true;
  const refreshingRoom = selectedShield;
  try {
    const data = await request('api/shields');
    if (refreshingRoom !== selectedShield) return;
    const entry = shieldCards.get('living-room');
    const device = data.devices.find(device => device.id === selectedShield);
    entry.enabled = !!device?.controls_enabled;
    const appList = device?.apps || [];
    const signature = JSON.stringify(appList);
    if (signature !== entry.appSignature) {
      entry.apps.replaceChildren(); entry.appSignature = signature;
      for (const app of appList) {
        const tile = (app.id === 'settings' || app.package === 'com.android.tv.settings' || app.name === 'Settings') ? shieldButton(app.name,'settings') : shieldButton(app.name,'launch',{app_id:app.id});
        tile.classList.add('shield-app'); tile.dataset.app = app.id; tile.dataset.package = app.package || ''; tile.dataset.launchEnabled = String(app.launch_enabled !== false); entry.apps.append(tile);
      }
      if (!appList.some(app => app.id === 'settings' || app.package === 'com.android.tv.settings' || app.name === 'Settings')) {
        const settings = shieldButton('⚙ Settings','settings'); settings.classList.add('shield-app'); entry.apps.append(settings);
      }
      const columns = entry.apps.children.length > 28 ? 5 : 4;
      entry.apps.style.setProperty('--app-columns',String(columns));
      entry.apps.style.setProperty('--app-rows',String(Math.ceil(entry.apps.children.length/columns)));
    }
    const current = appList.find(app => app.package === device?.current_app)?.name;
    entry.apps.querySelectorAll('.shield-app').forEach(tile => {
      const active = !!device?.current_app && tile.dataset.package === device.current_app;
      tile.classList.toggle('is-active',active);
      if (active) tile.setAttribute('aria-current','true'); else tile.removeAttribute('aria-current');
    });
    entry.state.textContent = entry.error || [device?.status || 'Not configured',device?.current_app ? `On TV: ${current || (/launcher/.test(device.current_app) ? 'Home' : 'Other app')}` : 'Active app not reported'].join(' · ');
  } catch (error) {
    for (const entry of shieldCards.values()) { entry.enabled = false; entry.state.textContent = error.message; }
  } finally {
    shieldRefreshBusy = false;
    for (const entry of shieldCards.values()) updateShieldEnabled(entry);
    if (refreshingRoom !== selectedShield) refreshShields();
  }
}
async function shieldCommand(id, action, extra = {}) {
  const entry = shieldCards.get('living-room');
  if (shieldBusy || !entry?.enabled) return false;
  shieldBusy = true; entry.error = ''; entry.state.textContent = 'Sending…'; updateShieldEnabled(entry);
  let sent = false;
  try {
    await request('api/shield/control', {method:'POST',headers:{'Content-Type':'application/json','X-Media-Token':token},
      body:JSON.stringify({device_id:id,action,...extra})});
    sent = true;
  } catch (error) { entry.error = error.message; entry.state.textContent = entry.error; }
  finally { shieldBusy = false; await refreshShields(); updateShieldEnabled(entry); }
  return sent;
}
renderShieldRemotes();
setInterval(() => { if (!document.hidden && document.body.dataset.view === 'shields') refreshShields(); },3000);
renderRoomLayout();
refresh();
