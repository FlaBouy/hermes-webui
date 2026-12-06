import {initial, readDesign, analyze, sketch, fritzingDiagram, pins, types, terminals, terminalName} from './biggy-breadboard-model.js';
import {draw} from './biggy-breadboard-diagram.js';

let draft = initial();
export function openBreadboard(trigger) {
  const pane = document.createElement('dialog');
  pane.className = 'bb-station';
  pane.setAttribute('aria-labelledby','bb-title');
  pane.innerHTML = `
    <header><div><small>HEPHAESTUS · VIRTUAL BENCH</small><h2 id="bb-title">Arduino Breadboard Station</h2></div><button data-close>Close</button></header>
    <main><section class="bb-board"><div class="bb-heading"><h3>Circuit view</h3><select aria-label="Circuit view"><option>Breadboard</option><option>Schematic</option></select></div>
    <canvas width="1100" height="470" aria-label="Circuit drawing. Exact endpoints appear in the wiring editor below."></canvas>
    <p class="bb-caption"></p><div class="bb-heading"><h3>Connections</h3><span data-count></span></div><ul data-nets></ul></section>
    <section><h3>LED output test</h3><p>Virtual Uno R3 · ATmega328P</p><div class="bb-fields">
    <label>Digital output<select data-pin></select></label><label>Resistor (Ω)<input data-ohms type="number" min="1" max="1000000" step="1" required></label>
    <label>Model output<select data-level><option>HIGH</option><option>LOW</option></select></label></div>
    <output data-current></output><p>Ideal 5 V output and 2 V LED forward drop. Fixture target ≤ 10 mA.</p>
    <ul data-issues aria-live="polite"></ul><button data-sketch>Download sketch</button> <button data-fritzing>Export Fritzing diagram</button></section>
    <section class="bb-editor"><div class="bb-heading"><h3>Wiring editor</h3><button data-add>Add part</button></div>
    <p>Use one lead per socket. For each numbered strip, holes A–E are joined. LED leads are listed anode first.</p>
    <div data-parts></div></section></main>
    <footer><button data-export>Save project file</button><button data-import>Open project file</button><input type="file" accept=".json,application/json" hidden><span data-message role="status"></span></footer>`;
  const q = s => pane.querySelector(s);
  const options = (sel, values, name=String) => sel.replaceChildren(...values.map(v => new Option(name(v), v)));
  const pin = q('[data-pin]'), resistance = q('[data-ohms]'), view = q('[aria-label="Circuit view"]'),
    level = q('[data-level]'), message = q('[data-message]');
  options(pin,pins);
  const list = (node, items) => node.replaceChildren(...items.map(t => {
    const li = document.createElement('li'); li.textContent=t; return li;
  }));
  function validValue() { return resistance.validity.valid && Number.isInteger(resistance.valueAsNumber); }
  function inspect() {
    const result=analyze(draft);
    if (!validValue()) {
      result.issues.unshift('Enter a whole resistance between 1 and 1,000,000 Ω.');
      result.highMilliamp=null;
    }
    return result;
  }
  function refresh() {
    const result=inspect(), valid=validValue();
    const pass = !result.issues.length;
    list(q('[data-issues]'),pass ? ['Pin, LED polarity, series path and modeled current pass.'] : result.issues);
    q('[data-current]').textContent = pass ? (level.value==='HIGH'?result.highMilliamp:0).toFixed(2)+' mA' : 'Check circuit';
    q('[data-sketch]').disabled = !pass; q('[data-fritzing]').disabled = !pass; q('[data-export]').disabled = !valid;
    q('[data-count]').textContent = result.nets.length+' nets';
    list(q('[data-nets]'),result.nets.map(net => net.join(' ↔ ')));
    q('.bb-caption').textContent = view.value==='Breadboard' ? 'Terminal strip detail · rows A–E' : 'Series LED test schematic';
    draw(q('canvas'),draft,result,view.value==='Schematic',level.value==='HIGH');
    q('[data-add]').disabled = draft.parts.length>=32;
  }
  function renderEditor() {
    pin.value=draft.pin; resistance.value=draft.resistance;
    const rows = draft.parts.map((p,index) => {
      const row = document.createElement('div'); row.className='bb-part';
      for(const field of ['type','a','b']){
        const select = document.createElement('select');
        const key = field==='type'?'Component':field==='a'?(p.type==='led'?'Anode':'From'):(p.type==='led'?'Cathode':'To');
        const label = document.createElement('label'); label.textContent=key;
        select.setAttribute('aria-label',key+' '+(index+1));
        if(field==='type') options(select,types,v=>v==='led'?'LED':v.charAt(0).toUpperCase()+v.slice(1));
        else options(select,terminals,t=>terminalName(t,draft.pin));
        select.value=p[field];
        select.onchange=()=>{p[field]=select.value;message.textContent='';if(field==='type') renderEditor(); else refresh();};
        label.append(select);row.append(label);
      }
      const remove=document.createElement('button');remove.textContent='Remove';remove.setAttribute('aria-label','Remove part '+(index+1));
      remove.onclick=()=>{draft.parts.splice(index,1);renderEditor();};row.append(remove);return row;
    });
    q('[data-parts]').replaceChildren(...rows);refresh();
  }
  function download(name,body,type) {
    const url=URL.createObjectURL(new Blob([body],{type}));
    const a=document.createElement('a');a.href=url;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
  }
  q('[data-close]').onclick=()=>pane.close();
  pane.addEventListener('close',()=>{pane.remove();if(window.__biggyBreadboardClose===close) {window.__biggyBreadboardClose=null;delete window.BiggyBreadboard;}trigger?.focus();},{once:true});
  const close=()=>{if(pane.open)pane.close();};
  window.__biggyBreadboardClose=close;
  // Same validated project contract for the GUI and Biggy's simulated bench.
  window.BiggyBreadboard=Object.freeze({
    project: () => structuredClone(draft),
    inspect: () => ({mode:'virtual',...inspect()}),
    openProject: value => {draft=readDesign(value);renderEditor();return analyze(draft);},
    firmware: () => {if (!validValue()) throw Error('Invalid resistor value.');return sketch(draft);}
  });
  pane.addEventListener('input',()=>{message.textContent='';});
  pin.onchange=()=>{draft.pin=Number(pin.value);renderEditor();};
  resistance.oninput=()=>{if(validValue())draft.resistance=resistance.valueAsNumber;refresh();};
  level.onchange=refresh;view.onchange=refresh;
  q('[data-add]').onclick=()=>{
    const used=new Set(draft.parts.flatMap(p=>[p.a,p.b]));
    const available=terminals.filter(t=>!used.has(t));
    if(available.length<2){message.textContent='No free socket pair.';return;}
    draft.parts.push({type:'jumper',a:available[0],b:available[1]});renderEditor();
  };
  q('[data-export]').onclick=()=>download('breadboard.json',JSON.stringify(draft,null,2),'application/json');
  q('[data-sketch]').onclick=()=>download('LedFixture.ino',sketch(draft),'text/plain');
  q('[data-fritzing]').onclick=()=>download('led-fritzing.json',JSON.stringify(fritzingDiagram(draft),null,2),'application/json');
  const file=q('input[type=file]');q('[data-import]').onclick=()=>file.click();
  file.onchange=async()=>{
    const selected=file.files[0]; if(!selected)return;
    try{
      if(selected.size>65536)throw Error('Project file exceeds 64 KiB.');
      const next=readDesign(JSON.parse(await selected.text())); if(!pane.open)return;
      draft=next;renderEditor();message.textContent='Project opened.';
    }catch(e){message.textContent='Could not open project. '+e.message;}
    finally{file.value='';}
  };
  document.body.append(pane);renderEditor();pane.showModal();
}
