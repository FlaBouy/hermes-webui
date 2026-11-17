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
  document.querySelectorAll('button,input,select').forEach(node => { node.disabled = true; });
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
  document.getElementById('duck-status').textContent = duck.error || (duck.enabled
    ? 'Room speech lowers playing, unmuted speakers temporarily. Manual changes take priority; grouped speakers are left alone.'
    : 'Automatic music ducking is not enabled.');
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
      pandoraStatus.textContent = `${catalog.stations.length} Pandora stations${catalog.truncated ? ' (first 500 entries)' : ''} · Connected through HEOS`;
      pandoraFilter.disabled = false;
      renderPandoraStations();
    } catch (error) {
      pandoraStations = []; renderPandoraStations();
      pandoraStatus.textContent = error.message;
    }
    statusLine.textContent = message || `${data.players.length} speakers found · Updated ${new Date(data.observed_at).toLocaleTimeString()}`;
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
  section.replaceChildren(element('h2', 'AV receiver'));
  try {
    const receiver = await request('api/avr');
    const state = receiver.state;
    const controlsEnabled = receiver.controls_enabled;
    const powered = state.power === 'ON';
    section.append(element('h3', `${receiver.name} · Main zone`));
    const source = receiver.inputs.find(i => i.value === state.input);
    const mode = receiver.sound_modes.find(m => m.value === state.sound_mode);
    section.append(element('p', `${powered ? 'On' : 'Off'} · ${source?.label || state.input} · Volume ${state.volume} · ${state.mute ? 'Muted' : 'Unmuted'} · ${mode?.label || state.sound_mode}`, 'state'));
    const send = (field, value) => command(receiver, 'avr', {field, value, expected: state});
    const graphic = element('div', undefined, 'avr-graphic');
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
    graphic.append(overlayButton('⏻', powered ? 'Turn main zone off' : 'Turn main zone on', `avr-power ${powered ? 'is-on' : ''}`, !controlsEnabled, () => send('power', powered ? 'OFF' : 'ON')));
    const focusControl = id => { const control = document.getElementById(id); control.focus(); control.scrollIntoView({block:'nearest',behavior:'smooth'}); };
    graphic.append(overlayButton('INPUT', 'Choose receiver input below', 'avr-source-knob', !controlsEnabled || !powered, () => focusControl('avr-input')));
    const volumeKeys = element('div', undefined, 'avr-volume-keys');
    for (const [label, offset] of [['−', -0.5], ['+', 0.5]]) {
      const value = state.volume + offset;
      volumeKeys.append(overlayButton(label, offset < 0 ? 'Lower receiver volume by 0.5' : 'Raise receiver volume by 0.5', 'avr-volume-key', !controlsEnabled || !powered || state.volume_max === undefined || value < 0 || value > state.volume_max, () => send('volume', value)));
    }
    graphic.append(volumeKeys);
    graphic.append(overlayButton(state.mute ? 'UNMUTE' : 'MUTE', state.mute ? 'Unmute receiver' : 'Mute receiver', 'avr-mute', !controlsEnabled || !powered, () => send('mute', !state.mute)));
    graphic.append(overlayButton('SOUND MODE', 'Choose sound mode below', 'avr-mode', !controlsEnabled || !powered, () => focusControl('avr-sound_mode')));
    section.append(graphic);
    const caption = element('p', undefined, 'avr-caption');
    caption.append(document.createTextNode('Receiver status overlaid on '));
    const credit = element('a', 'Denon’s product image'); credit.href = 'https://www.denon.com/en-us/product/av-receivers/avr-s970h/300612.html'; credit.target = '_blank'; credit.rel = 'noopener';
    caption.append(credit, document.createTextNode('. Input and sound mode apply using the selectors below.'));
    section.append(caption);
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
    const group = element('div', undefined, 'avr-choice'); const label = element('label', 'Receiver volume');
    const volume = element('input'); volume.id = 'avr-volume'; label.htmlFor = volume.id;
    volume.type = 'number'; volume.min = '0'; volume.max = String(state.volume_max ?? state.volume); volume.step = '0.5'; volume.value = String(state.volume);
    volume.disabled = !controlsEnabled || !powered || state.volume_max === undefined;
    const apply = element('button', 'Set receiver volume'); apply.disabled = volume.disabled;
    apply.addEventListener('click', () => {
      if (!volume.value || !volume.checkValidity()) {statusLine.textContent = 'Enter a receiver volume within the displayed limit, in steps of 0.5.'; return;}
      send('volume', Number(volume.value));
    });
    group.append(label, volume, apply); fields.append(group); section.append(fields);
    section.append(element('p', 'Receiver settings apply to the current input. Changing power, input, or sound mode can interrupt TV audio. Zone 2 is separate.', 'detail'));
  } catch (error) {
    section.append(element('p', error.message, 'detail'));
  }
}
refreshButton.addEventListener('click', () => refresh());
refresh();
