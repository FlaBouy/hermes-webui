const fs = require('node:fs');
const vm = require('node:vm');
const assert = require('node:assert/strict');
const file = process.argv[2];
function deferred() { let resolve, reject; const promise = new Promise((a,b)=>{resolve=a;reject=b;}); return {promise,resolve,reject}; }
function harness({start, stop, frame, composite} = {}) {
  const nodes = new Map(), timers = new Map(), calls = [], events = {}, focused = []; let timerId = 0;
  class Element {
    constructor(tag) { this.tagName=tag; this.children=[]; this.style={}; this.events={}; this.hidden=false; this.disabled=false; this.classList={add(){},toggle(){}}; }
    set id(v) { this._id=v; nodes.set(v,this); } get id(){return this._id;}
    setAttribute(k,v) { if(k==='id')this.id=v; this[k]=v; }
    set innerHTML(value) { this.html=value; for(const match of value.matchAll(/<(\w+)\b([^>]+)>/g)) {const e=new Element(match[1]); for(const a of match[2].matchAll(/([\w-]+)="([^"]*)"/g))e.setAttribute(a[1],a[2]); e.hidden=/\bhidden\b/.test(match[2]); this.appendChild(e);} }
    querySelector(q){ return this.children.find(e=>q[0]==='#'?e.id===q.slice(1):e['data-testid']===q.match(/"([^"]+)"/)[1]) || null; }
    appendChild(e){e.parentNode=this;this.children.push(e); if(e.tagName==='link')queueMicrotask(()=>e.onload?.());return e;}
    remove(){if(this.parentNode)this.parentNode.children=this.parentNode.children.filter(e=>e!==this);this.parentNode=null;}
    addEventListener(k,f){this.events[k]=f;}
    click(){return this.events.click?.({preventDefault(){}});}
    removeAttribute(k){delete this[k];}
    getBoundingClientRect(){return {left:12,top:500,width:320,height:240,right:332,bottom:740};}
    getContext(){return {clearRect(){}};}
    focus(){focused.push(this.id);}
  }
  const document={body:new Element('body'),head:new Element('head'),createElement:t=>new Element(t),getElementById:id=>nodes.get(id)||null}; const vision=new Element('button');vision.id='biggyVision';document.body.appendChild(vision);
  const response=(data,ok=true)=>({ok,status:ok?200:503,json:async()=>data});
  const ctx={document,console,URL:{revokeObjectURL(){}},innerWidth:1920,innerHeight:1024,localStorage:{getItem(){return null;},setItem(){}},addEventListener(k,f){events[k]=f;},
    setTimeout:f=>{timers.set(++timerId,f);return timerId;},clearTimeout:i=>timers.delete(i),setInterval:f=>{timers.set(++timerId,f);return timerId;},clearInterval:i=>timers.delete(i),
    fetch:async(url,options)=>{calls.push({url,options}); if(url.endsWith('/health'))return response({status:'ok'}); if(url.endsWith('/view/stop') && stop)return stop(); if(url.endsWith('/view/start'))return start?start():response({lease_id:'test-lease'}); if(url.endsWith('/frame.jpg'))return frame?frame():response({error:'frame_failed'},false); return response({ok:true});}};
  if(composite!==false)ctx.BiggyTdCameraComposite={reopen(){},reset(){},abort(){},setCustomBackdrop(){}};
  ctx.window=ctx; vm.runInNewContext(fs.readFileSync(file,'utf8'),ctx);
  const api=ctx.BiggyTdCameraOverlay;
  const flush=async()=>{for(let i=0;i<30;i++)await Promise.resolve();};
  const begin=()=>{const panel=api.open();panel.querySelector('[data-testid="biggy-td-camera-start"]').click();};
  return {ctx,api,document,calls,timers,events,focused,flush,begin,response,feed:()=>document.body.children.find(e=>e.id==='biggyTdCameraFeed')};
}
const cases = {
  async 'late frame response after Stop cannot reschedule polling'(){const d=deferred();const h=harness({frame:()=>d.promise});h.begin();await h.flush();assert.equal(h.calls.filter(c=>c.url.endsWith('/frame.jpg')).length,1);await h.api.stopPreview();d.resolve(h.response({error:'late_frame'},false));await h.flush();assert.equal(h.feed(),undefined);assert.equal(h.timers.size,0);assert.equal(h.api.frameStats().deliveredFrameCount,0);},
  async 'captured heartbeat callback becomes inert after Stop'(){const h=harness();h.begin();await h.flush();const callbacks=[...h.timers.values()];await h.api.stopPreview();for(const f of callbacks)f();await h.flush();assert.equal(h.calls.filter(c=>c.url.endsWith('/view/heartbeat')).length,0);assert.equal(h.timers.size,0);},
  async 'close with restoreFocus false never focuses Vision'(){const h=harness();h.begin();await h.flush();h.focused.length=0;await h.api.close({restoreFocus:false});assert.equal(h.focused.length,0);},
  async 'pagehide tears down without focus restoration'(){const h=harness();h.begin();await h.flush();h.focused.length=0;h.events.pagehide();await h.flush();assert.equal(h.focused.length,0);assert.equal(h.feed(),undefined);assert.equal(h.api.isViewing(),false);assert.equal(h.timers.size,0);},
  async 'closing live settings preserves its independent feed'(){const h=harness();h.begin();await h.flush();h.api.openSettings();h.api.closeSettings();assert.equal(h.api.isViewing(),true);assert.ok(h.feed());assert.equal(h.calls.filter(c=>c.url.endsWith('/view/stop')).length,0);await h.api.stopPreview();},
  async 'failed start permits a successful retry'(){let n=0;const h=harness({start:()=>++n===1?Promise.reject(Error('offline')):Promise.resolve(h.response({lease_id:'retry-lease'}))});h.begin();await h.flush();assert.equal(h.feed(),undefined);h.begin();await h.flush();assert.equal(h.api.isViewing(),true);assert.ok(h.feed());await h.api.stopPreview();assert.equal(h.timers.size,0);},
  async 'stopping cancels drag state before reopen'(){const h=harness();h.begin();await h.flush();const drag=h.feed().querySelector('[data-testid="biggy-td-camera-header"]');drag.events.pointerdown({clientX:10,clientY:10,pointerId:1});await h.api.stopPreview();h.begin();await h.flush();const before={...h.feed().style};h.events.pointermove({clientX:90,clientY:60});assert.deepEqual(h.feed().style,before);await h.api.stopPreview();},
  async 'unauthenticated startup removes box and explains session failure'(){const h=harness({start:async()=>({ok:false,status:401,json:async()=>({error:'unauthenticated'})})});h.begin();await h.flush();assert.equal(h.feed(),undefined);assert.equal(h.api.isViewing(),false);assert.match(h.document.getElementById('biggyTdCameraSettings').querySelector('[data-testid="biggy-td-camera-note"]').textContent,/Camera request was not authorized/);assert.equal(h.timers.size,0);},
  async 'compositor failure tears down empty box'(){const h=harness({composite:false});h.begin();await h.flush();h.document.head.children.find(e=>e.tagName==='script').onerror();await h.flush();assert.equal(h.feed(),undefined);assert.equal(h.timers.size,0);},
  async 'settings Close cancels pending start'(){const d=deferred();const h=harness({start:()=>d.promise});h.begin();await h.flush();h.api.closeSettings();d.resolve(h.response({lease_id:'late-lease'}));await h.flush();assert.equal(h.api.isViewing(),false);assert.equal(h.feed(),undefined);assert.equal(h.timers.size,0);},
  async 'Stop remains enabled while starting'(){const d=deferred();const h=harness({start:()=>d.promise});h.begin();await h.flush();assert.equal(h.document.getElementById('biggyTdCameraSettings').querySelector('[data-testid="biggy-td-camera-stop"]').disabled,false);},
  async 'late old start does not disrupt reopened new lease'(){const d=deferred();let n=0;const h=harness({start:()=>++n===1?d.promise:Promise.resolve(h.response({lease_id:'new-lease'}))});h.begin();await h.flush();await h.api.stopPreview();h.begin();await h.flush();d.resolve(h.response({lease_id:'old-lease'}));await h.flush();assert.equal(h.api.isViewing(),true);assert.ok(h.feed());assert.deepEqual(h.calls.filter(c=>c.url.endsWith('/view/stop')).map(c=>JSON.parse(c.options.body).lease_id),['old-lease']);await h.api.stopPreview();},
  async 'slow close release does not remove reopened feed'(){const d=deferred();const h=harness({stop:()=>d.promise});h.begin();await h.flush();const closing=h.api.close({restoreFocus:false});h.begin();await h.flush();d.resolve(h.response({ok:true}));await closing;await h.flush();assert.equal(h.api.isViewing(),true);assert.ok(h.feed());await h.api.stopPreview();},
  async 'failed lease start removes empty feed and permits retry'(){const h=harness({start:async()=>{throw Error('offline');}});h.begin();await h.flush();assert.equal(h.feed(),undefined);assert.equal(h.api.isViewing(),false);assert.equal(h.timers.size,0);},
  async 'close during lease start cannot resurrect viewing or timers'(){const d=deferred();const h=harness({start:()=>d.promise});h.begin();await h.flush();await h.api.close({restoreFocus:false});d.resolve(h.response({lease_id:'late-lease'}));await h.flush();assert.equal(h.api.isViewing(),false);assert.equal(h.feed(),undefined);assert.equal(h.timers.size,0);assert.equal(h.calls.filter(c=>c.url.endsWith('/view/stop')).length,1);},
  async 'stop during compositor load cannot start a lease later'(){const h=harness({composite:false});h.begin();await h.flush();await h.api.stopPreview();const script=h.document.head.children.find(e=>e.tagName==='script');h.ctx.BiggyTdCameraComposite={reopen(){},reset(){},abort(){},setCustomBackdrop(){}};script.onload();await h.flush();assert.equal(h.calls.filter(c=>c.url.endsWith('/view/start')).length,0);assert.equal(h.feed(),undefined);},
  async 'normal stop removes feed releases lease and clears timers; reopen can start'(){const h=harness();h.begin();await h.flush();assert.equal(h.api.isViewing(),true);assert.ok(h.feed());await h.api.stopPreview();assert.equal(h.feed(),undefined);assert.equal(h.timers.size,0);assert.equal(h.calls.filter(c=>c.url.endsWith('/view/stop')).length,1);h.begin();await h.flush();assert.equal(h.api.isViewing(),true);await h.api.close({restoreFocus:false});assert.equal(h.timers.size,0);}
};
(async()=>{let failures=0;for(const [name,test]of Object.entries(cases)){try{await test();console.log('PASS',name);}catch(e){failures++;console.log('FAIL',name,e.message.split('\n').slice(0,5).join(' '));}}process.exitCode=failures?1:0;})();
