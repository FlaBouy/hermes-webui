/* Neural Brain answer wiring (test).
   Watches the open conversation for a new owner message, typed or spoken, decides which
   category it belongs to, and shows the answer as a card on that category's node:
   - a phone-number ask is looked up in the Rolodex (Google Contacts, via the Planner's read-only endpoint);
   - every other recognized ask shows Biggy's own reply once it arrives;
   - a trip ask lights Map routing first, then the other categories it touches.
   Node sides follow the anatomical view: the brain's left hemisphere (analytic) is on the
   right of the picture, its right hemisphere (creative, sensory) on the left.
   The card stays until HOME is pressed or the next question is asked.
   It does not send, block or change any message. No model or microphone calls; the only network call is the same-origin Rolodex lookup. */
(() => {
  'use strict';
  if (window.BiggyNeuralAsks) return;
  // People asks are answered from the Rolodex: the same source the Planner and Biggy's lookup tool use.
  const ROLODEX_URL = '/api/biggy/pa/planner?rolodex=';
  let lookupSerial = 0, lastPeople = [];
  const NOT_NAMES = new Set(('hey hi ok okay biggy argus what whats who whos get give find show tell me my the a an is are was for of please can could would you i need want ' +
    'phone cell cellphone telephone mobile number numbers contact contacts reach call up look pull do does have has we and or to how on in at their his her its info information ' +
    'details home work office email address again now today it that this with from s are there any some thanks thank').split(' '));
  function personName(text) {
    const words = String(text || '').toLowerCase().replace(/[\u2019`]/g, "'").replace(/'s\b/g, '').match(/[a-z]+(?:[.-][a-z]+)*/g) || [];
    return words.filter(word => !NOT_NAMES.has(word)).slice(0, 3).join(' ');
  }
  const proper = name => String(name || '').replace(/\b[a-z]/g, letter => letter.toUpperCase());
  // Clearly asking for someone's number: "phone number", "number for X", "X's cell". The word "phone" alone is not:
  // "open Pandora on my phone" is about the device (2026-11-12: every phone command lit People with "Not in the Rolodex").
  const STRONG = /\b(?:phone|cell(?:\s?phone)?|telephone|mobile|work|home|office)\s*(?:number|#)|\bnumber\s+(?:for|of)\b|['’]s\s+(?:phone|cell(?:\s?phone)?|mobile|telephone|number)\b/i;
  const WEAK = /\b(number|reach|contact)\b/i;                          // a phone ask only when the Rolodex has that person
  // Categories in order of precedence. `node` is the node id in the pathway map.
  const CATEGORIES = [
    { node: 'planner', label: 'Planner', test: /\b(schedule[ds]?|calendar|planner|appointments?|meetings?|agenda|itinerary)\b|\bwhat(?:'s| is)\s+(?:planned|scheduled|on my (?:plate|day|week))\b|\bwhat do i have\s+(?:on|planned|scheduled|today|tomorrow|this week|next week)\b|\bam i (?:free|busy|clear|available)\b|\b(?:anything|what(?:'s| is)?)\s+(?:planned|scheduled|coming up)\b/i },
    { node: 'routing', label: 'Map routing', test: /\b(routes?|directions?|how far|how long (?:is|will|does) (?:the|it|my) (?:drive|trip|take)|drive to|driving to|navigate|miles to|distance|eta|traffic|on the map)\b/i },
    { node: 'fuel', label: 'Fuel', test: /\b(fuel|gas stations?|gas prices?|gasoline|diesel|fill up|charging stations?)\b/i },
    { node: 'lodging', label: 'Lodging', test: /\b(hotels?|motels?|lodging|place to stay|where to stay|airbnb|campgrounds?|room for the night)\b/i },
    { node: 'meals', label: 'Meals', test: /\b(restaurants?|eat|dinner|lunch|breakfast|food|meals?|coffee|barbecue|bbq)\b/i },
    { node: 'entertainment', label: 'Entertainment', test: /\b(movies?|shows?|concerts?|music|things to do|entertainment|tickets?|museums?|theaters?|the game|kickoff)\b/i },
    { node: 'weather', label: 'Weather', test: /\b(weather|forecast|rain|temperature|storms?|hurricane|radar)\b/i },
    { node: 'mail', label: 'Mail', test: /\b(e-?mails?|inbox|mail)\b/i },
    { node: 'tasks', label: 'Tasks', test: /\b(tasks?|to-?dos?|kanban)\b/i },
    { node: 'notes', label: 'Notes', test: /\b(notes?|write (?:that|this) down)\b/i },
    { node: 'alerts', label: 'Alerts', test: /\b(alerts?|alarms?|warnings?)\b/i },
    { node: 'decisions', label: 'Decisions', test: /\b(should (?:i|we)|decide|decision|which (?:one|option)|pros and cons)\b/i },
    { node: 'ideas', label: 'Ideas', test: /\b(ideas?|brainstorm|what if|imagine)\b/i }
  ];
  const TRIP = /\b(trip|road trip|travel(?:ing|ling)? to|drive to|driving to|on the way|along the way|en route)\b/i;
  const TRIP_STOPS = ['fuel', 'meals', 'lodging', 'entertainment'];
  const byNode = id => CATEGORIES.find(category => category.node === id);
  const listeners = new Set();
  let enabled = true, timer = 0, last = { session: '', key: '' }, lastResult = null, pending = null;
  const textOf = message => {
    const content = message?.content;
    if (typeof content === 'string') return content;
    if (Array.isArray(content)) return content.map(part => typeof part === 'string' ? part : (part?.text || '')).join(' ');
    return '';
  };
  const tidy = text => { const clean = String(text || '').replace(/[*_#`>]+/g, '').replace(/\s+/g, ' ').trim(); return clean.length > 260 ? clean.slice(0, 257).replace(/\s+\S*$/, '') + '…' : clean; };
  const report = result => { lastResult = result; listeners.forEach(fn => { try { fn(result); } catch (_) {} }); return result; };
  // Each person lands on a cluster node under People, chosen by name so the same person always lights the same node.
  function nodeFor(name) {
    const all = window.BiggyNeuralBrain?.pathways() || [];
    const clusters = all.filter(item => item.parent === 'people' && item.tier === 1 && !item.category);
    const index = [...String(name || '')].reduce((sum, letter) => sum + letter.charCodeAt(0), 0);
    return (clusters[index % Math.max(1, clusters.length)] || all.find(item => item.id === 'people') || {}).id || 'people';
  }
  function categoryMatch(clean) {
    const hits = CATEGORIES.filter(category => category.test.test(clean)).map(category => category.node);
    // A trip ask starts at Map routing and reaches each stop category it mentions (all four for a bare "plan a trip").
    if (TRIP.test(clean)) {
      const stops = TRIP_STOPS.filter(node => hits.includes(node));
      if (stops.length || /\bplan\b/i.test(clean)) return { kind: 'trip', node: 'routing', also: stops.length ? stops : TRIP_STOPS.slice(0, 3) };
      return { kind: 'category', node: 'routing' };
    }
    if (!hits.length) return null;
    return { kind: 'category', node: hits[0] };
  }
  function match(text) {
    const clean = String(text || '').slice(0, 400), strong = STRONG.test(clean);
    if (strong || WEAK.test(clean)) {
      const name = personName(clean);
      // "soft": only the word number/reach/contact; it is a people ask only if the Rolodex has exactly that person.
      if (name) return { kind: 'person', name, soft: !strong, rest: strong ? null : categoryMatch(clean) };
      if (strong) return { kind: 'missing', name: '' };
    }
    return categoryMatch(clean);
  }
  function clear() { pending = null; lookupSerial++; window.BiggyNeuralBrain?.deactivate(); }
  function lookup(hit, brain) {
    const mine = ++lookupSerial;
    if (!hit.soft) brain.thinking(true);
    fetch(ROLODEX_URL + encodeURIComponent(hit.name), { cache: 'no-store', signal: AbortSignal.timeout(15000) })
      .then(response => response.json())
      .then(data => { if (mine === lookupSerial) showPerson(hit, data, brain); })
      .catch(() => { if (mine === lookupSerial) showPerson(hit, { connected: false, detail: 'The Rolodex could not be reached.' }, brain); });
    return report({ matched: true, kind: 'person', name: hit.name, waiting: true, soft: hit.soft });
  }
  function showPerson(hit, data, brain) {
    const people = Array.isArray(data.matches) ? data.matches : [], near = Array.isArray(data.near) ? data.near : [];
    const card = (node, options) => brain.activate(node, { wait: 0.7, sticky: true, ...options }) === true;
    const giveUp = () => {            // a soft ask the Rolodex does not answer is treated as an ordinary message
      if (hit.rest) return category(hit.rest, brain);
      return report({ matched: false, text: hit.name });
    };
    if (!data.connected) {
      if (hit.soft) return giveUp();
      return report({ matched: true, kind: 'unavailable', name: hit.name, shown: card('people', { title: proper(hit.name), note: 'People · Rolodex', text: data.detail || 'The Rolodex is not connected.' }) });
    }
    let person = null, note = 'People · Rolodex';
    if (people.length === 1) person = people[0];
    else if (!people.length && near.length === 1 && !hit.soft) { person = near[0]; note += ' · closest spelling'; }
    if (person) {
      const phones = Array.isArray(person.phones) ? person.phones : [];
      const phone = phones.find(item => /mobile|cell/i.test(item.label || '')) || phones[0];
      if (phone && phone.label) note += ' · ' + phone.label;
      if (phones.length > 1) note += ` · +${phones.length - 1} more`;
      lastPeople = [person.name];
      return report({ matched: true, kind: 'found', name: person.name, shown: card(nodeFor(person.name), { title: person.name, note, text: phone ? phone.number : ((person.emails || [])[0] || 'No number on file.'), big: !!phone }) });
    }
    const several = people.length > 1 ? people : (hit.soft ? [] : near);
    if (several.length > 1) {
      lastPeople = several.map(item => item.name);
      return report({ matched: true, kind: 'several', name: hit.name, count: several.length, shown: card('people', { title: `Which ${proper(hit.name)}?`, note: 'People · Rolodex', text: several.slice(0, 5).map(item => item.name).join(' · ') + (several.length > 5 ? ` · +${several.length - 5} more` : '') }) });
    }
    if (hit.soft) return giveUp();
    return report({ matched: true, kind: 'missing', name: hit.name, shown: card('people', { title: proper(hit.name), note: 'People · Rolodex', text: 'Not in the Rolodex.' }) });
  }
  // A new owner message always removes the previous answer first.
  function handle(text) {
    const brain = window.BiggyNeuralBrain, hit = match(text);
    clear();
    if (!hit || !brain) return (lastResult = { matched: false, text: String(text || '').slice(0, 80) });
    if (hit.kind === 'person') return lookup(hit, brain);
    if (hit.kind === 'missing') return report({ matched: true, kind: 'missing', name: '', shown: brain.activate('people', { wait: 0.7, sticky: true, title: 'Phone number', note: 'People · Rolodex', text: 'Say whose number you want.' }) === true });
    return category(hit, brain);
  }
  function category(hit, brain) {
    pending = { since: Date.now(), text: '', stable: 0, node: hit.node, also: hit.also || [], label: hit.kind === 'trip' ? 'Trip' : byNode(hit.node).label };
    return report({ matched: true, kind: hit.kind, label: pending.label, also: pending.also, waiting: true, shown: brain.thinking(true) === true });
  }
  // The GUI keeps the open conversation in its page state. Read only.
  function conversation() {
    let state; try { state = S; } catch (_) { return null; } // eslint-disable-line no-undef
    const messages = state?.messages, session = state?.session?.session_id || '';
    if (!session || !Array.isArray(messages)) return null;
    let count = 0, found = null, reply = '';
    for (const message of messages) {
      if (message?.role === 'user') { count++; found = message; reply = ''; }
      else if (message?.role === 'assistant') { const text = textOf(message).trim(); if (text) reply = text; }
    }
    const stamp = found ? (found._ts || found.timestamp || found.ts || found.created_at || '') : '';
    return { session, key: found ? `${count}|${stamp}|${textOf(found).slice(0, 200)}` : '0', message: found, stamp, reply, busy: state.busy === true };
  }
  function poll() {
    if (!enabled) return;
    const now = conversation(); if (!now) return;
    if (now.session !== last.session) { last = { session: now.session, key: now.key }; clear(); return; } // another conversation: no replay
    if (now.key !== last.key) {
      last.key = now.key;
      if (!now.message) return;
      const seconds = Number(now.stamp) > 1e12 ? Number(now.stamp) / 1000 : Number(now.stamp) || Date.parse(now.stamp) / 1000;
      if (Number.isFinite(seconds) && seconds > 0 && Date.now() / 1000 - seconds > 90) return; // older history that just loaded
      handle(textOf(now.message));
      return;
    }
    if (!pending) return;
    // Wait for Biggy's reply to stop changing, then show it on the category node.
    if (Date.now() - pending.since > 120000) { const label = pending.label; clear(); report({ matched: true, kind: 'category', label, waiting: false, shown: false, timedOut: true }); return; }
    if (!now.reply) return;
    if (now.reply === pending.text) pending.stable++; else { pending.text = now.reply; pending.stable = 0; }
    if (pending.stable >= (now.busy ? 8 : 2)) {
      const done = pending, text = tidy(done.text); pending = null;
      const names = done.also.map(node => byNode(node)?.label).filter(Boolean);
      report({ matched: true, kind: done.also.length ? 'trip' : 'category', label: done.label, also: done.also, waiting: false,
        shown: window.BiggyNeuralBrain?.activate(done.node, { sticky: true, title: done.label, note: done.also.length ? `Map routing → ${names.join(' · ')}` : `${done.label} · Biggy's answer`, text, also: done.also }) === true });
    }
  }
  function setEnabled(on) {
    enabled = on !== false;
    clearInterval(timer); timer = 0; pending = null;
    if (enabled) { const now = conversation(); last = now ? { session: now.session, key: now.key } : { session: '', key: '' }; timer = setInterval(poll, 400); }
  }
  // HOME clears the answer.
  window.addEventListener('biggy:clean-home', () => { if (enabled) clear(); });
  window.BiggyNeuralAsks = { setEnabled, enabled: () => enabled, test: handle, match, clear, last: () => lastResult, onResult: fn => { listeners.add(fn); return () => listeners.delete(fn); }, entries: () => lastPeople.slice(), categories: () => CATEGORIES.map(category => ({ node: category.node, label: category.label })) };
})();
