export const pins = [2, 3, 4, 5, 6, 7];
export const letters = 'ABCDE';
export const columns = 12;
export const holes = Array.from({length: columns}, (_, i) => [...letters].map(a => a + (i + 1))).flat();
export const terminals = ['OUT', 'GND', ...holes];
export const types = ['jumper', 'resistor', 'led'];
export const initial = () => ({
  version: 1, target: 'arduino:avr:uno', pin: 7, resistance: 330,
  parts: [
    {type: 'jumper', a: 'OUT', b: 'A2'}, {type: 'resistor', a: 'B2', b: 'B6'},
    {type: 'led', a: 'C6', b: 'C9'}, {type: 'jumper', a: 'A9', b: 'GND'}
  ]
});
export function readDesign(value) {
  if (value?.version !== 1 || value.target !== 'arduino:avr:uno' || !pins.includes(value.pin) ||
      !Number.isInteger(value.resistance) || value.resistance < 1 || value.resistance > 1000000 ||
      !Array.isArray(value.parts) || value.parts.length > 32) throw Error('Unsupported board, value or project format.');
  const parts = value.parts.map(part => {
    if (!types.includes(part?.type) || !terminals.includes(part.a) || !terminals.includes(part.b)) {
      throw Error('Unknown component or terminal.');
    }
    return {type: part.type, a: part.a, b: part.b};
  });
  return {version: 1, target: value.target, pin: value.pin, resistance: value.resistance, parts};
}
export const terminalName = (terminal, pin) => terminal === 'OUT' ? 'Uno D' + pin : terminal === 'GND' ? 'Uno GND' : terminal;
export function analyze(design) {
  const parents = new Map();
  const group = t => holes.includes(t) ? 'strip ' + t.slice(1) : t;
  function root(t) {
    let n = group(t);
    while (parents.has(n)) n = parents.get(n);
    return n;
  }
  const issues = [], occupied = new Set();
  for (const part of design.parts) {
    for (const t of [part.a, part.b]) {
      if (occupied.has(t)) issues.push(terminalName(t, design.pin) + ' has two leads in one socket.');
      occupied.add(t);
    }
    if (part.type === 'jumper' && root(part.a) !== root(part.b)) parents.set(root(part.a), root(part.b));
  }
  const nets = new Map();
  for (const t of occupied) {
    const name = root(t);
    if (!nets.has(name)) nets.set(name, []);
    nets.get(name).push(terminalName(t, design.pin));
  }
  if (root('OUT') === root('GND')) issues.push('Direct connection between the output and ground.');
  const resistors = design.parts.filter(p => p.type === 'resistor');
  const leds = design.parts.filter(p => p.type === 'led');
  if (resistors.length !== 1 || leds.length !== 1) issues.push('The LED test requires one resistor and one LED.');
  else {
    const r = resistors[0], led = leds[0];
    const ends = [root(r.a),root(r.b)], out = root('OUT'), mid = root(led.a), ground = root('GND');
    if (new Set([out, mid, ground]).size !== 3 || !ends.includes(out) || !ends.includes(mid) || root(led.b) !== ground) {
      issues.push('Expected output → resistor → LED anode, with LED cathode connected to ground.');
    }
    if ([...nets.keys()].some(n => ![out, mid, ground].includes(n))) issues.push('A separate net is disconnected from the test circuit.');
  }
  const current = 3000 / design.resistance;
  if (current > 10) issues.push('The estimated HIGH current exceeds the 10 mA fixture target.');
  return {issues, nets: [...nets.values()], highMilliamp: issues.length ? null : current};
}
export function sketch(design) {
  if (analyze(design).issues.length) throw Error('Correct the LED test circuit before exporting firmware.');
  return [
    '// Virtual Uno R3 fixture', 'constexpr byte LED_PIN = ' + design.pin + ';', '',
    'void setup() {', '  pinMode(LED_PIN, OUTPUT);', '}', '',
    'void loop() {', '  digitalWrite(LED_PIN, HIGH);', '  delay(500);',
    '  digitalWrite(LED_PIN, LOW);', '  delay(500);', '}', ''
  ].join('\n');
}

// Fritzing core Uno Rev3 connector IDs from the pinned library's part metadata.
const unoConnector = {2:'connector63',3:'connector64',4:'connector65',5:'connector66',6:'connector67',7:'connector68'};
export function fritzingDiagram(design) {
  if (analyze(design).issues.length) throw Error('Correct the LED test topology before exporting its schematic.');
  return {
    parts:[
      {id:'uno',part:'core/arduino_Uno_Rev3(fix).fzp',x:0,y:0,label:'Uno R3'},
      {id:'r1',part:'core/resistor.fzp',x:310,y:-30,label:'R1 '+design.resistance+' ohm'},
      {id:'led',part:'core/LED-generic-5mm_6852162_005.fzp',x:400,y:-25,label:'LED1',color:'red'}
    ],
    wires:[
      {from:'uno.'+unoConnector[design.pin],to:'r1.connector0',color:'orange'},
      {from:'r1.connector1',to:'led.connector1',color:'green'},
      {from:'led.connector0',to:'uno.connector57',color:'black'}
    ]
  };
}
