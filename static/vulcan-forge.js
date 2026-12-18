// VULCAN FORGE: the fleet's STL design editor for Hephaestus / VULCAN (Rick 2026-12-17, 06:10 CST).
// Parts come in 1:1 as designed (mm). Every change is an operation on a body tree that can be replayed exactly:
// imported STLs and shapes are leaves, groups combine solids and holes with real booleans (Manifold), splits and
// mirrors are derived bodies. Undo/redo replays snapshots of that tree. Saved designs keep the tree, and the
// exported solid is re-measured by the server independently (envelope, volume) before it is trusted for slicing.
import * as THREE from './vendor/three-0.187.0/three.module.js';
import {OrbitControls} from './vendor/three-0.187.0/OrbitControls.js';
import {TransformControls} from './vendor/three-0.187.0/TransformControls.js';

const BED=[220,220,300],IN=25.4,API='/api/biggy/printer/models';
const PALETTE=['#4fc9b0','#e6a85c','#6aa7e8','#d97a9e','#a3cf62','#b48be0','#e0d36a','#62c6e0'];
const SHAPES={
  box:{label:'Box',p:{x:20,y:20,z:20}},
  cyl:{label:'Cylinder',p:{d:20,h:20,seg:96}},
  cone:{label:'Cone',p:{d:20,top:0,h:20,seg:96}},
  sphere:{label:'Sphere',p:{d:20,seg:96}},
  wedge:{label:'Wedge',p:{x:20,y:20,z:20}},
  torus:{label:'Torus',p:{d:30,t:8,seg:96}},
  tube:{label:'Tube',p:{d:20,wall:2,h:20,seg:96}},
};
const pretty=n=>String(n).replace(/^(files|images|stl|models?)\s+-\s+/i,'');   // the folder import prefixes names with their subfolder
const PARAM_LABEL={x:'Width X',y:'Depth Y',z:'Height Z',d:'Diameter',h:'Height',top:'Top diameter',t:'Tube thickness',wall:'Wall',seg:'Facets'};

let MF=null;
async function manifold(){
  if(!MF){const {default:Module}=await import('./vendor/manifold-4.0.0/manifold.js');
    const bin=await (await fetch(new URL('./vendor/manifold-4.0.0/manifold.wasm',import.meta.url),{cache:'force-cache'})).arrayBuffer();
    MF=await Module({wasmBinary:bin});MF.setup()}
  return MF;
}

export function mountForge(host,ctx){
const root=host.shadowRoot||host.attachShadow({mode:'open'});
root.innerHTML=`<style>
:host{display:block;color:#e8f1f8;font:14px system-ui,sans-serif;height:100%}
*{box-sizing:border-box}
.forge{display:grid;grid-template-columns:230px minmax(0,1fr) 300px;grid-template-rows:auto auto minmax(0,1fr) auto;border:1px solid #2b3b4a;border-radius:10px;background:#0d1720;overflow:hidden;height:100%;min-height:520px}
.top{grid-column:1/4;display:flex;flex-wrap:wrap;gap:6px;align-items:center;padding:8px 10px;border-bottom:1px solid #2a3947;background:#101c27}
.top .brand{font:700 12px Consolas,monospace;letter-spacing:.16em;color:#72e6cb;margin-right:8px}
.sep{width:1px;height:24px;background:#2a3947;margin:0 4px}
button{font:600 12px system-ui;color:#c9dbe9;background:#192a39;border:1px solid #34495d;padding:6px 9px;border-radius:5px;cursor:pointer}
button:hover,button.sel{background:#1c4043;border-color:#4eafa0;color:#84f7da}
button.prime{color:#092923;background:#75e6cb;border-color:#75e6cb}
button:disabled{opacity:.4;cursor:default}
select,input{background:#0a151f;border:1px solid #39546a;border-radius:4px;color:#fff;font:13px Consolas,monospace;padding:5px 6px}
input[type=number]{width:84px}
aside{padding:10px;overflow:auto;min-height:0;background:#0f1a24}
aside.lib{border-right:1px solid #2a3947}
aside.props{border-left:1px solid #2a3947}
h3{font:700 11px Consolas,monospace;letter-spacing:.12em;color:#7ce3ce;margin:12px 0 6px}
h3:first-child{margin-top:0}
.lib button{display:block;width:100%;text-align:left;margin:3px 0}
.lib .stl{font:12px/1.35 Consolas,monospace;white-space:normal;overflow-wrap:anywhere}
.proj{font:600 13px system-ui;color:#e8f1f8;max-width:320px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.stage{position:relative;min-height:0;background:#0b1118;overflow:hidden}
canvas{display:block;width:100%;height:100%;outline:none}
.filerow,.brow{display:grid;grid-template-columns:minmax(0,1fr) 28px 28px;gap:4px;margin:3px 0;align-items:stretch}
.brow{grid-template-columns:minmax(0,1fr) 46px 42px}
.filerow button,.brow button{padding:4px 6px}.filerow .stl,.brow .bn{text-align:left;font:12px/1.35 Consolas,monospace;white-space:normal;overflow-wrap:anywhere}
.brow .bn.sel{border-color:#84f7da;color:#84f7da}.brow.off .bn{opacity:.45}
.pm{font:700 15px system-ui;padding:0}
.pv{position:absolute;left:10px;right:10px;top:8px;z-index:3;display:flex;gap:8px;align-items:center;flex-wrap:wrap;padding:8px 10px;border:1px solid #ffcf77;border-radius:8px;background:#1b1a12ee;font:12px/1.5 Consolas,monospace;color:#ffe2a6;white-space:pre-wrap}
.pv span{flex:1;min-width:260px}
#sel.off input,#sel.off select,#sel.off button{opacity:.38;pointer-events:none}
#sel.off #selTitle{color:#ffcf77}
details.sec{border-top:1px solid #22313e;padding:4px 0}details.sec:first-of-type{border-top:0}
details.sec>summary{cursor:pointer;list-style:none;font:700 11px Consolas,monospace;letter-spacing:.12em;color:#7ce3ce;padding:6px 0}
details.sec>summary::before{content:'▸ ';color:#5d7a8c}details.sec[open]>summary::before{content:'▾ '}
#shapes{display:grid;grid-template-columns:1fr 1fr;gap:4px}#shapes button{margin:0}
.closeb{border-color:#6b4a4a;color:#ffd6cc;font-weight:700}
.forge{position:relative}.ask3{position:absolute;inset:0;z-index:9;display:flex;align-items:center;justify-content:center;background:#0008}
.ask3>div{background:#13202b;border:1px solid #3c5468;border-radius:10px;padding:18px 20px;max-width:440px;font:14px/1.5 system-ui}
.ask3 .row{margin-top:14px;justify-content:flex-end}
.danger{border-color:#7a3b3b;color:#ffb3a6}
.hud{position:absolute;left:10px;top:8px;font:12px Consolas,monospace;color:#9ab0c4;pointer-events:none;white-space:pre}
.mode{position:absolute;right:10px;top:8px;font:12px Consolas,monospace;color:#ffd27a;pointer-events:none}
.assist{grid-column:1/4;display:flex;flex-direction:column;gap:6px;padding:8px 10px;border-bottom:1px solid #2a3947;background:#0e1a23}
.assist .row{margin:0}.assist input[type=text]{flex:1;font:14px system-ui;padding:7px 9px}
.assist #who{font:700 13px Consolas,monospace;color:#ffcf77;min-width:130px}
.reply{font:13px/1.5 system-ui;color:#dbe8f2;white-space:pre-wrap}
.steps{font:12px/1.6 Consolas,monospace;color:#9ab0c4;margin:0;padding-left:20px}
.steps li.done{color:#84f7da}.steps li.fail{color:#ffb38a}
.status{grid-column:1/4;padding:7px 12px;border-top:1px solid #2a3947;font:12px Consolas,monospace;color:#9ab0c4;min-height:30px}
.status.err{color:#ffb38a}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:4px 0}
.row label{font:12px Consolas,monospace;color:#9ab0c4;min-width:58px}
.grid3{display:grid;grid-template-columns:repeat(3,1fr);gap:4px}
.grid3 button{padding:5px 2px}
.val{font:12px/1.5 Consolas,monospace;color:#cfe2ef;white-space:pre-wrap}
.warn{color:#ffcf77}
.muted{color:#7d93a6;font-size:12px}
[hidden]{display:none!important}
</style>
<div class="forge">
 <div class="top">
  <span class="brand">VULCAN · FORGE</span><span class="proj" id="projName"></span><button id="projPage" title="Project page: brief, starting files, other projects">Project page</button><span class="sep"></span>
  <button id="undo" title="Undo (Ctrl+Z)">Undo</button><button id="redo" title="Redo (Ctrl+Shift+Z)">Redo</button><span class="sep"></span>
  <button id="mMove" class="sel" title="Move handles (M)">Move</button><button id="mRot" title="Rotate handles (R)">Rotate</button><button id="mScale" title="Scale handles (S)">Scale</button><span class="sep"></span>
  <label class="muted">Snap <select id="snap"><option value="0">off</option><option value="0.1">0.1 mm</option><option value="1" selected>1 mm</option><option value="5">5 mm</option><option value="1.5875">1/16 in</option><option value="3.175">1/8 in</option></select></label>
  <label class="muted">Units <select id="units"><option value="mm">mm</option><option value="in">in</option></select></label><span class="sep"></span>
  <button id="vIso">3D</button><button id="vTop">Plan</button><button id="vFront">Front</button><button id="vSide">Side</button><button id="vFit" title="Frame the selection, or everything (F)">Fit</button><button id="vOrtho" title="Orthographic / perspective">Ortho</button><span class="sep"></span>
  <button id="ruler" title="Measure between two points">Ruler</button>
  <span class="sep"></span><button id="save" class="prime" title="Save this design to the project">Save design</button><button id="download" title="Download the solid as an STL file">Download STL</button>
  <span style="flex:1"></span>
  <button id="close" class="closeb" title="Close the editor and go back to VULCAN controls">Close ✕</button>
 </div>
 <div class="assist" id="assist" hidden>
  <div class="row"><select id="who" title="Who answers"><option value="local">Biggy (local)</option><option value="claude">Claude</option><option value="gpt">GPT</option></select><input type="text" id="ask" maxlength="2000" placeholder="Say what to change, e.g. put a 3 mm hole through the centre of the lid"><button id="askGo" class="prime">Ask</button><button id="askVoice" aria-pressed="false" title="Arm Biggy push-to-talk for this editor">Voice</button><label class="muted"><input type="checkbox" id="autoApply"> run steps without asking</label></div>
  <div id="answer" hidden><div class="reply" id="reply"></div><ol class="steps" id="steps"></ol><div class="row"><button id="applySteps" class="prime">Run these steps</button><button id="dropSteps">Dismiss</button><span class="muted">Each step is a normal editor action and can be undone.</span></div></div>
 </div>
 <aside class="lib">
  <details class="sec" open><summary>DESIGNS</summary><div class="row"><select id="designs" style="width:100%"></select></div><div class="row"><button id="openDesign" style="flex:1">Open design</button><button id="delDesign" class="danger" title="Delete the selected saved design. Imports and starting files are not touched.">Delete</button></div></details>
  <details class="sec" open><summary>PROJECT STL FILES</summary><div class="muted" style="font-size:11px">Click a name to look at it alone. + adds it to the design, − removes it.</div><div id="stls" class="muted">No project open.</div></details>
  <details class="sec" id="aiSec" hidden open><summary>AI SHAPE FROM A PICTURE</summary>
   <div class="muted" style="font-size:11px">Runs on this Mac only (Hunyuan3D-2 mini). About a minute. The shape has no real size: it arrives 100 mm on its longest side, so set the size before printing.</div>
   <input type="file" id="aiImg" accept="image/png,image/jpeg" style="width:100%;margin:4px 0;font-size:12px">
   <button id="aiGo" class="prime" style="width:100%">Generate shape</button></details>
  <details class="sec" open><summary>SHAPES</summary><div id="shapes"></div>
  <label class="row muted"><input type="checkbox" id="asHole"> add as hole</label></details>
  <details class="sec" id="printHead" hidden open><summary>PRINT ON VULCAN</summary>
  <div id="printBox" hidden>
   <div class="row"><select id="slQ" style="width:100%"><option value="0.12">Detail 0.12 mm</option><option value="0.16">Optimal 0.16 mm</option><option value="0.20" selected>Normal 0.20 mm</option><option value="0.28">Draft 0.28 mm</option></select></div>
   <div class="row"><select id="slM" style="width:100%"><option>PETG</option><option>PLA</option></select></div>
   <div class="row"><label style="min-width:0">Infill %</label><input type="number" id="slI" value="20" min="0" max="100" style="width:60px"></div>
   <div class="row"><select id="slS" style="width:100%"><option value="none">No supports</option><option value="buildplate">Supports from bed only</option><option value="everywhere">Supports everywhere</option></select></div>
   <label class="row muted"><input type="checkbox" id="slB"> brim 5 mm</label>
   <button id="slice" class="prime" style="width:100%">Slice saved design</button>
   <div class="val" id="slOut" style="margin-top:6px"></div>
   <button id="slDown" style="width:100%" hidden>Download G-code</button>
   <button id="slSend" style="width:100%" hidden>Send to VULCAN files</button>
  </div></details>
 </aside>
 <div class="stage" id="stage"><div class="pv" id="pv" hidden><span id="pvText"></span><button id="pvAdd">+ Add to design</button><button id="pvBack" class="prime">Back to design</button></div><div class="hud" id="hud"></div><div class="mode" id="modeTag"></div></div>
 <aside class="props">
  <details class="sec" id="bodiesSec" open><summary>BODIES IN THE DESIGN</summary><div id="blist" class="muted">No bodies yet.</div></details>
  <div id="noSel"><p class="muted" style="margin:4px 0">Click a body (in the view or in the list above) to use the tools. Shift-click adds to the selection. Drag empty space to orbit, right-drag to pan, scroll to zoom.</p></div>
  <div id="sel" hidden>
   <h3 id="selTitle">SELECTION</h3>
   <div class="row" id="nameRow"><label>Name</label><input id="bName" style="flex:1"></div>
   <div class="row"><button id="solid">Solid</button><button id="hole">Hole</button><input type="color" id="color" title="Colour" style="width:40px;padding:1px"></div>
   <h3>POSITION · <span class="u"></span></h3>
   <div class="row"><label>X min</label><input type="number" step="any" id="px"></div>
   <div class="row"><label>Y min</label><input type="number" step="any" id="py"></div>
   <div class="row"><label>Z min</label><input type="number" step="any" id="pz"></div>
   <div class="row"><button id="drop" title="Lowest point to the bed (D)">Drop to bed</button><button id="center">Center on bed</button></div>
   <div id="sizeBox"><h3>SIZE · <span class="u"></span></h3>
   <div class="row"><label>X</label><input type="number" step="any" id="sx"></div>
   <div class="row"><label>Y</label><input type="number" step="any" id="sy"></div>
   <div class="row"><label>Z</label><input type="number" step="any" id="sz"></div>
   <div class="row"><label class="muted"><input type="checkbox" id="lock" checked> keep proportions</label></div>
   <div class="row"><label>Scale %</label><input type="number" step="any" id="pct" value="100"><button id="pctGo">Apply</button></div>
   <div class="row"><button id="in2mm" title="The file was drawn in inches: scale ×25.4 so it is true size in mm">Inch file → mm ×25.4</button><button id="mm2in" title="Scale ÷25.4">mm → inch ÷25.4</button></div></div>
   <div id="paramBox"></div>
   <h3>ROTATE</h3>
   <div class="grid3"><button data-r="x,-90">X −90</button><button data-r="y,-90">Y −90</button><button data-r="z,-90">Z −90</button><button data-r="x,90">X +90</button><button data-r="y,90">Y +90</button><button data-r="z,90">Z +90</button></div>
   <div class="row"><select id="rAxis"><option>x</option><option>y</option><option selected>z</option></select><input type="number" step="any" id="rDeg" value="45"><span class="muted">°</span><button id="rGo">Rotate</button></div>
   <div class="row"><button id="layflat" title="Click a face to put it on the bed">Lay flat on face</button></div>
   <h3>MIRROR</h3><div class="grid3"><button data-mirror="x">X</button><button data-mirror="y">Y</button><button data-mirror="z">Z</button></div>
   <div id="alignBox"><h3>ALIGN</h3>
    <div class="grid3"><button data-al="0,0">X min</button><button data-al="0,1">X mid</button><button data-al="0,2">X max</button><button data-al="1,0">Y min</button><button data-al="1,1">Y mid</button><button data-al="1,2">Y max</button><button data-al="2,0">Z min</button><button data-al="2,1">Z mid</button><button data-al="2,2">Z max</button></div></div>
   <h3>COMBINE</h3><div class="row"><button id="group" title="Ctrl+G">Group</button><button id="ungroup" title="Ctrl+Shift+G">Ungroup</button></div>
   <h3>SPLIT</h3><div class="row"><select id="spAxis"><option>x</option><option>y</option><option selected>z</option></select><label style="min-width:0">at</label><input type="number" step="any" id="spAt"><button id="spGo">Split</button></div>
   <div class="row"><button id="dup" title="Ctrl+D">Duplicate</button><button id="del" title="Delete">Delete</button></div>
   <h3>MEASURE · SELECTION</h3><div class="val" id="selStats"></div>
  </div>
  <h3>RULER</h3><div class="val" id="rulerOut">Press Ruler, then click two points.</div>
  <h3>BUILD VOLUME · 220 × 220 × 300 mm</h3><div class="val" id="sceneStats"></div>
 </aside>
 <div class="status" id="status" role="status">Loading the editor…</div>
</div>`;
const $=id=>root.getElementById(id),stage=$('stage');
const say=(t,err)=>{$('status').textContent=t;$('status').classList.toggle('err',!!err)};

// ---------- three.js scene ----------
const renderer=new THREE.WebGLRenderer({antialias:true,preserveDrawingBuffer:true});
renderer.setPixelRatio(window.devicePixelRatio||1);stage.prepend(renderer.domElement);renderer.domElement.tabIndex=0;
const scene=new THREE.Scene();scene.background=new THREE.Color('#0b1118');
THREE.Object3D.DEFAULT_UP.set(0,0,1);
const persp=new THREE.PerspectiveCamera(40,1,.5,20000);persp.up.set(0,0,1);
const ortho=new THREE.OrthographicCamera(-200,200,200,-200,-20000,20000);ortho.up.set(0,0,1);
let cam=persp;
scene.add(new THREE.HemisphereLight('#dfefff','#2a3440',1.6));
const sun=new THREE.DirectionalLight('#ffffff',1.6);sun.position.set(-150,-250,400);scene.add(sun);
const sun2=new THREE.DirectionalLight('#9fd9ff',.6);sun2.position.set(300,200,150);scene.add(sun2);
// the bed: plate, 10 mm grid, 50 mm majors, and the 220 x 220 x 300 build volume
{const plate=new THREE.Mesh(new THREE.PlaneGeometry(BED[0],BED[1]),new THREE.MeshBasicMaterial({color:'#13222e'}));plate.position.set(BED[0]/2,BED[1]/2,-.02);plate.userData.bed=true;scene.add(plate);
 const pts=[];for(let v=0;v<=220;v+=10){const c=v%50===0?1:0;pts.push([v,0,v,220,c],[0,v,220,v,c])}
 for(const c of [0,1]){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.Float32BufferAttribute(pts.filter(p=>p[4]===c).flatMap(p=>[p[0],p[1],0,p[2],p[3],0]),3));
   scene.add(new THREE.LineSegments(g,new THREE.LineBasicMaterial({color:c?'#2f5566':'#1e3442'})))}
 const box=new THREE.LineSegments(new THREE.EdgesGeometry(new THREE.BoxGeometry(...BED)),new THREE.LineBasicMaterial({color:'#3a6a78',transparent:true,opacity:.55}));box.position.set(BED[0]/2,BED[1]/2,BED[2]/2);scene.add(box);
 const ax=new THREE.AxesHelper(24);ax.position.set(0,0,.05);scene.add(ax)}
const orbit=new OrbitControls(cam,renderer.domElement);orbit.target.set(110,110,0);orbit.enableDamping=false;
orbit.mouseButtons={LEFT:THREE.MOUSE.ROTATE,MIDDLE:THREE.MOUSE.DOLLY,RIGHT:THREE.MOUSE.PAN};
const tc=new TransformControls(cam,renderer.domElement);const tcHelper=tc.getHelper();scene.add(tcHelper);tc.setSize(.9);
const world=new THREE.Group();scene.add(world);           // bodies live here
const pivot=new THREE.Group();scene.add(pivot);           // temporary parent for a multi-selection
const marks=new THREE.Group();scene.add(marks);           // selection boxes, ruler line
let W=1,H=1;
function resize(){const r=stage.getBoundingClientRect();W=Math.max(200,r.width);H=Math.max(300,r.height);renderer.setSize(W,H,false);renderer.domElement.style.height=H+'px';
  persp.aspect=W/H;persp.updateProjectionMatrix();const s=ortho.userData.s||200;ortho.left=-s*W/H;ortho.right=s*W/H;ortho.top=s;ortho.bottom=-s;ortho.updateProjectionMatrix();render()}
let raf=0;function render(){if(raf)return;raf=requestAnimationFrame(()=>{raf=0;refreshMarks();renderer.render(scene,cam)})}
orbit.addEventListener('change',render);tc.addEventListener('change',render);
const ro=new ResizeObserver(resize);ro.observe(stage);

// ---------- geometry (Manifold) ----------
const cache=new Map();          // key -> {man (local Manifold), geo (BufferGeometry), c0:[x,y,z], ok:true} or {geo, c0, ok:false, why}
const stlCache=new Map();       // file -> {pos Float32Array}
const keyOf=b=>JSON.stringify({...b,m:undefined,id:undefined,name:undefined,color:undefined,hole:undefined});
function weld(pos){
  const map=new Map(),out=[],idx=new Uint32Array(pos.length/3);
  for(let i=0;i<idx.length;i++){const k=Math.round(pos[i*3]*1e4)+','+Math.round(pos[i*3+1]*1e4)+','+Math.round(pos[i*3+2]*1e4);
    let j=map.get(k);if(j===undefined){j=out.length/3;map.set(k,j);out.push(pos[i*3],pos[i*3+1],pos[i*3+2])}idx[i]=j}
  return new MF.Mesh({numProp:3,vertProperties:Float32Array.from(out),triVerts:idx});
}
function geoFromMan(man){
  const m=man.getMesh(),v=m.vertProperties,t=m.triVerts,np=m.numProp,pos=new Float32Array(t.length*3);
  for(let i=0;i<t.length;i++){const o=t[i]*np;pos[i*3]=v[o];pos[i*3+1]=v[o+1];pos[i*3+2]=v[o+2]}
  return geoFromPos(pos);
}
function geoFromPos(pos){const g=new THREE.BufferGeometry();g.setAttribute('position',new THREE.BufferAttribute(pos,3));g.computeVertexNormals();g.computeBoundingBox();return g}
function centre(man){const b=man.boundingBox();return [0,1,2].map(i=>(b.min[i]+b.max[i])/2)}
function parseSTL(buf,name){
  const dv=new DataView(buf),n=buf.byteLength>=84?dv.getUint32(80,true):0;
  if(n&&84+n*50===buf.byteLength){const pos=new Float32Array(n*9);for(let i=0;i<n;i++)for(let j=0;j<9;j++)pos[i*9+j]=dv.getFloat32(84+i*50+12+j*4,true);return pos}
  const t=new TextDecoder().decode(buf),v=[...t.matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)].flatMap(x=>[+x[1],+x[2],+x[3]]);
  if(!v.length||v.length%9||v.some(x=>!isFinite(x)))throw Error(name+' is not a readable STL.');
  return Float32Array.from(v);
}
async function stlPos(file){
  if(stlCache.has(file))return stlCache.get(file);
  const r=await fetch(API+'?part=files&raw=1&name='+encodeURIComponent(ctx.project())+'&file='+encodeURIComponent(file),{credentials:'same-origin',cache:'no-store'});
  if(!r.ok)throw Error('Could not read '+file+' ('+r.status+').');
  const pos=parseSTL(await r.arrayBuffer(),file);stlCache.set(file,pos);return pos;
}
const toMat=m=>Array.from(m);
// local geometry of a body, centred on its own bounding box (c0 is where that centre was)
async function local(b){
  const k=keyOf(b);if(cache.has(k))return cache.get(k);
  const {Manifold,CrossSection}=MF;let man,res;
  const P=b.params||{};
  try{
    switch(b.kind){
    case 'box':man=Manifold.cube([P.x,P.y,P.z],true);break;
    case 'cyl':man=Manifold.cylinder(P.h,P.d/2,P.d/2,P.seg,true);break;
    case 'cone':man=Manifold.cylinder(P.h,P.d/2,Math.max(0,P.top/2),P.seg,true);break;
    case 'sphere':man=Manifold.sphere(P.d/2,P.seg);break;
    case 'wedge':man=new CrossSection([[[-P.x/2,-P.z/2],[P.x/2,-P.z/2],[-P.x/2,P.z/2]]]).extrude(P.y,0,0,1,true).rotate([90,0,0]);break;
    case 'torus':man=CrossSection.circle(P.t/2,Math.max(12,Math.round(P.seg/3))).translate([(P.d-P.t)/2,0]).revolve(P.seg);break;
    case 'tube':man=Manifold.cylinder(P.h,P.d/2,P.d/2,P.seg,true).subtract(Manifold.cylinder(P.h+2,P.d/2-P.wall,P.d/2-P.wall,P.seg,true));break;
    case 'stl':{const pos=await stlPos(b.file);
      try{man=new Manifold(weld(pos))}catch(e){man=null}
      if(!man||man.status()!=='NoError'){   // still shown and printable 1:1, but booleans need a closed mesh
        const g=geoFromPos(pos.slice()),bb=g.boundingBox,c0=[0,1,2].map(i=>(bb.min.getComponent(i)+bb.max.getComponent(i))/2);g.translate(-c0[0],-c0[1],-c0[2]);
        res={geo:g,c0,ok:false,why:b.file+' is not a closed (watertight) mesh, so it cannot be grouped or split. It can still be moved, scaled, rotated and exported.'};cache.set(k,res);return res}
      break}
    case 'group':{const sol=[],hol=[];
      for(const c of b.children){const w=await worldMan(c);(c.hole?hol:sol).push(w)}
      man=sol.length?Manifold.union(sol):Manifold.union(hol);
      if(sol.length&&hol.length)man=man.subtract(Manifold.union(hol));
      if(man.isEmpty())throw Error('Nothing is left after the holes are subtracted.');break}
    case 'split':{const w=await worldMan(b.of),n=[0,0,0];n['xyz'.indexOf(b.axis)]=1;
      const [above,below]=w.splitByPlane(n,b.at);man=b.half==='above'?above:below;
      if(man.isEmpty())throw Error('The cut plane does not cross that body.');break}
    case 'mirror':{const w=await worldMan(b.of),c=centre(w),n=[0,0,0];n['xyz'.indexOf(b.axis)]=1;
      man=w.translate(c.map(x=>-x)).mirror(n).translate(c);break}
    default:throw Error('Unknown body type '+b.kind);
    }
    if(man.status&&man.status()!=='NoError')throw Error('That operation gave an invalid solid ('+man.status()+').');
    const c0=centre(man);man=man.translate(c0.map(x=>-x));
    res={man,geo:geoFromMan(man),c0,ok:true};
  }catch(e){if(b.kind==='stl'&&!String(e.message).includes('readable'))throw e;throw e}
  cache.set(k,res);return res;
}
async function worldMan(b){const L=await local(b);if(!L.ok)throw Error(L.why);return L.man.transform(toMat(b.m))}

// ---------- bodies ----------
const MAT_HOLE=new THREE.MeshStandardMaterial({color:'#9aa7b2',transparent:true,opacity:.32,depthWrite:false,roughness:.8,side:THREE.DoubleSide});
let seq=1;const newId=()=>'b'+Date.now().toString(36)+(seq++);
function material(b){return b.hole?MAT_HOLE:new THREE.MeshStandardMaterial({color:b.color||PALETTE[0],roughness:.55,metalness:.05,side:THREE.DoubleSide})}
async function makeMesh(b){
  const L=await local(b),mesh=new THREE.Mesh(L.geo,material(b));
  mesh.userData.b={...b};delete mesh.userData.b.m;
  new THREE.Matrix4().fromArray(b.m).decompose(mesh.position,mesh.quaternion,mesh.scale);
  mesh.userData.ok=L.ok;mesh.userData.why=L.why;mesh.userData.c0=L.c0;return mesh;
}
const bodies=()=>world.children.concat(pivot.children);
const previewG=new THREE.Group();let preview=null;      // view-only look at one project STL; never part of the design
function docOf(mesh){mesh.updateMatrixWorld(true);return {...mesh.userData.b,m:mesh.matrixWorld.toArray()}}
function sceneDoc(){return {units:'mm',bed:BED,bodies:bodies().map(docOf)}}
let selected=[];

// ---------- history ----------
let hist=[],at=-1,restoring=false;
function commit(note){
  if(restoring)return;const s=JSON.stringify(sceneDoc());if(hist[at]===s){refresh();return}
  hist=hist.slice(0,at+1);hist.push(s);if(hist.length>200)hist.shift();at=hist.length-1;dirty=true;if(note)say(note);refresh();
}
async function restore(s,keep){
  restoring=true;try{select([]);world.clear();const d=JSON.parse(s);
    for(const b of d.bodies){try{world.add(await makeMesh(b))}catch(e){say('Could not rebuild '+(b.name||b.kind)+': '+e.message,true)}}
    if(keep)select(bodies().filter(x=>keep.includes(x.userData.b.id)));
  }finally{restoring=false;refresh()}
}
$('undo').onclick=async()=>{if(at>0){const keep=selected.map(x=>x.userData.b.id);at--;await restore(hist[at],keep);dirty=true;say('Undone.')}};
$('redo').onclick=async()=>{if(at<hist.length-1){const keep=selected.map(x=>x.userData.b.id);at++;await restore(hist[at],keep);dirty=true;say('Redone.')}};
let dirty=false;

// ---------- selection ----------
function select(list){
  tc.detach();
  for(const o of pivot.children.slice())world.attach(o);
  pivot.position.set(0,0,0);pivot.quaternion.identity();pivot.scale.set(1,1,1);pivot.updateMatrixWorld(true);
  selected=list.filter(Boolean);
  if(selected.length===1)tc.attach(selected[0]);
  else if(selected.length>1){const b=boxOf(selected);b.getCenter(pivot.position);pivot.updateMatrixWorld(true);for(const o of selected)pivot.attach(o);tc.attach(pivot)}
  setMode(mode);refresh();
}
function boxOf(list){const b=new THREE.Box3();for(const o of list){o.updateMatrixWorld(true);b.expandByObject(o)}return b}
let mode='translate';
function setMode(m){mode=m;
  if(m==='scale'&&selected.length>1){say('Scale handles work on one body at a time. Group the bodies first, or type a size.');m='translate';mode='translate'}
  tc.setMode(m);for(const [id,k] of [['mMove','translate'],['mRot','rotate'],['mScale','scale']])$(id).classList.toggle('sel',mode===k);render()}
$('mMove').onclick=()=>setMode('translate');$('mRot').onclick=()=>setMode('rotate');$('mScale').onclick=()=>setMode('scale');
function applySnap(){const s=+$('snap').value;tc.setTranslationSnap(s||null);tc.setRotationSnap(s?THREE.MathUtils.degToRad(15):null);tc.setScaleSnap(s?.05:null)}
$('snap').onchange=applySnap;applySnap();
tc.addEventListener('dragging-changed',e=>{orbit.enabled=!e.value;if(!e.value)commit(mode==='translate'?'Moved.':mode==='rotate'?'Rotated.':'Scaled.')});

// ---------- picking ----------
const ray=new THREE.Raycaster();
function hit(ev,objs){const r=renderer.domElement.getBoundingClientRect();
  ray.setFromCamera(new THREE.Vector2((ev.clientX-r.left)/r.width*2-1,-(ev.clientY-r.top)/r.height*2+1),cam);
  return ray.intersectObjects(objs,false)[0]}
let down=null,pickMode=null,rulerPts=[];
renderer.domElement.addEventListener('pointerdown',e=>{down=[e.clientX,e.clientY]});
renderer.domElement.addEventListener('pointerup',e=>{
  if(!down||Math.hypot(e.clientX-down[0],e.clientY-down[1])>4||tc.dragging||e.button!==0||preview)return;down=null;
  if(pickMode==='ruler'){const h=hit(e,bodies().concat(scene.children.filter(o=>o.userData.bed)));if(!h)return;
    let p=h.point.clone();
    if(h.face&&h.object.geometry){const pa=h.object.geometry.attributes.position,best=[0,1,2].map(i=>new THREE.Vector3().fromBufferAttribute(pa,[h.face.a,h.face.b,h.face.c][i]).applyMatrix4(h.object.matrixWorld)).sort((a,b)=>a.distanceTo(p)-b.distanceTo(p))[0];
      if(best&&best.distanceTo(p)<Math.max(1,cameraScale()*.012))p=best}
    rulerPts.push(p);if(rulerPts.length>2)rulerPts=[p];showRuler();return}
  if(pickMode==='layflat'){const h=hit(e,selected.length===1?[selected[0]]:[]);if(!h){say('Click a face of the selected body.');return}
    const n=h.face.normal.clone().transformDirection(h.object.matrixWorld);layFlat(h.object,n);pickMode=null;$('modeTag').textContent='';return}
  const h=hit(e,bodies().filter(o=>o.visible));
  if(!h){if(!e.shiftKey)select([]);return}
  const o=h.object;
  if(e.shiftKey)select(selected.includes(o)?selected.filter(x=>x!==o):[...selected,o]);else select([o]);
});

// ---------- the operations (the same ones Biggy will call) ----------
function unit(){return $('units').value==='in'?IN:1}
const fmt=(mm,d)=>(mm/unit()).toFixed(d??(unit()===1?2:4));
function worldBox(o){o.updateMatrixWorld(true);return new THREE.Box3().setFromObject(o)}
function moveBy(list,d){for(const o of list){const p=o.parent;world.attach(o);o.position.add(d);o.updateMatrixWorld(true);if(p===pivot)pivot.attach(o)}}
function premul(list,M,about){   // world-space linear change about a point; keeps each body decomposable
  const T=new THREE.Matrix4().makeTranslation(about.x,about.y,about.z),Ti=new THREE.Matrix4().makeTranslation(-about.x,-about.y,-about.z),A=T.multiply(M).multiply(Ti);
  for(const o of list){const p=o.parent;world.attach(o);o.updateMatrixWorld(true);A.clone().multiply(o.matrixWorld).decompose(o.position,o.quaternion,o.scale);o.updateMatrixWorld(true);if(p===pivot)pivot.attach(o)}
}
const need=(n=1)=>{if(selected.length<n)throw Error(n>1?'Select '+n+' or more bodies first.':'Select a body first.')};
const ops={
  select(names){const want=[].concat(names||[]);const list=bodies().filter(o=>want.includes(o.userData.b.id)||want.includes(o.userData.b.name));
    if(want.length&&list.length!==want.length)throw Error('No body named '+want.filter(n=>!list.some(o=>o.userData.b.id===n||o.userData.b.name===n)).join(', ')+'.');select(list);return list.length},
  list(){return bodies().map(o=>{const b=worldBox(o),d=o.userData.b;return {id:d.id,name:d.name,kind:d.kind,hole:!!d.hole,min:b.min.toArray(),size:b.getSize(new THREE.Vector3()).toArray(),selected:selected.includes(o)}})},
  async add(kind,{hole=false,params,at,name}={}){
    const S=SHAPES[kind];if(!S)throw Error('Unknown shape.');
    const b={id:newId(),kind,name:(name&&String(name).trim().slice(0,80))||S.label+' '+(bodies().filter(o=>o.userData.b.kind===kind).length+1),hole,color:PALETTE[bodies().length%PALETTE.length],params:{...S.p,...(params||{})}};
    const L=await local(b),bb=L.geo.boundingBox,h=bb.max.z-bb.min.z;
    b.m=new THREE.Matrix4().makeTranslation(at?.[0]??110,at?.[1]??110,(at?.[2]??0)+h/2).toArray();
    const mesh=await makeMesh(b);world.add(mesh);select([mesh]);commit('Added '+b.name+(hole?' as a hole':'')+'.');return mesh;
  },
  async importSTL(file){
    const b={id:newId(),kind:'stl',file,name:pretty(file).replace(/\.stl$/i,''),hole:false,color:PALETTE[bodies().length%PALETTE.length]};
    say('Importing '+file+' at 1:1…');const L=await local(b),bb=L.geo.boundingBox,sz=new THREE.Vector3();bb.getSize(sz);
    b.m=new THREE.Matrix4().makeTranslation(110,110,sz.z/2).toArray();
    const mesh=await makeMesh(b);world.add(mesh);select([mesh]);
    commit('Imported '+file+' 1:1 · native size '+[sz.x,sz.y,sz.z].map(v=>v.toFixed(2)).join(' × ')+' mm, placed on the bed centre.'+(L.ok?'':' '+L.why));return mesh;
  },
  removeFile(file){if(preview)endPreview();const list=bodies().filter(o=>o.userData.b.kind==='stl'&&o.userData.b.file===file);
    if(!list.length)throw Error(pretty(file)+' is not in the design as its own body. If it was grouped, ungroup it first.');
    const o=list.find(x=>selected.includes(x))||list[list.length-1],left=list.length-1;   // − takes away one copy: the selected one, else the newest
    select(selected.filter(x=>x!==o));o.parent.remove(o);commit('Removed one copy of '+pretty(file)+' from the design'+(left?' ('+left+' left)':'')+'. Undo brings it back.')},
  show(names,on){const list=names==null?bodies():bodies().filter(o=>names.includes(o.userData.b.name));for(const o of list)o.visible=on;if(!on)select(selected.filter(o=>o.visible));refresh();render()},
  solo(name){const o=bodies().find(o=>o.userData.b.name===name);if(!o)throw Error('No body named '+name+'.');const only=bodies().every(x=>x===o||!x.visible)&&o.visible;
    for(const x of bodies())x.visible=only||x===o;select(only?selected:[o]);say(only?'Showing all bodies.':'Showing only '+name+'. Press Solo again or Show all to bring the rest back.')},
  setPos(axis,valueMm){need();const i='xyz'.indexOf(axis),b=boxOf(selected),d=new THREE.Vector3();d.setComponent(i,valueMm-b.min.getComponent(i));moveBy(selected,d);commit('Moved.')},
  drop(){need();for(const o of selected){const b=worldBox(o);moveBy([o],new THREE.Vector3(0,0,-b.min.z))}commit('Dropped to the bed.')},
  center(){need();const b=boxOf(selected),c=new THREE.Vector3();b.getCenter(c);moveBy(selected,new THREE.Vector3(110-c.x,110-c.y,-b.min.z));commit('Centred on the bed.')},
  setSize(axis,valueMm,keep){need();if(selected.length>1)throw Error('Type a size for one body at a time.');const o=selected[0],bb=o.geometry.boundingBox,i='xyz'.indexOf(axis),cur=(bb.max.getComponent(i)-bb.min.getComponent(i))*Math.abs(o.scale.getComponent(i));
    if(!(valueMm>0)||!(cur>0))throw Error('Enter a size above zero.');const f=valueMm/cur,b0=worldBox(o);
    if(keep)o.scale.multiplyScalar(f);else o.scale.setComponent(i,o.scale.getComponent(i)*f);o.updateMatrixWorld(true);
    const b1=worldBox(o);moveBy([o],new THREE.Vector3(b0.min.x-b1.min.x,b0.min.y-b1.min.y,b0.min.z-b1.min.z));commit('Resized.')},
  scalePct(p,note){need();if(!(p>0))throw Error('Enter a percentage above zero.');for(const o of selected){const b0=worldBox(o);o.scale.multiplyScalar(p/100);o.updateMatrixWorld(true);const b1=worldBox(o);moveBy([o],new THREE.Vector3(b0.min.x-b1.min.x,b0.min.y-b1.min.y,b0.min.z-b1.min.z))}commit(note||'Scaled '+p+'%.')},
  rotate(axis,deg){need();const c=new THREE.Vector3(),b=boxOf(selected);b.getCenter(c);const M=new THREE.Matrix4()['makeRotation'+axis.toUpperCase()](THREE.MathUtils.degToRad(deg));
    premul(selected,M,c);const b1=boxOf(selected);moveBy(selected,new THREE.Vector3(0,0,b.min.z-b1.min.z));commit('Rotated '+deg+'° about '+axis.toUpperCase()+'.')},
  async mirror(axis){need();const out=[];for(const o of selected.slice()){const d=docOf(o),nb={id:newId(),kind:'mirror',of:d,axis,name:d.name+' mirrored',hole:d.hole,color:d.color};
      const L=await local(nb);nb.m=new THREE.Matrix4().makeTranslation(...L.c0).toArray();const mesh=await makeMesh(nb);world.add(mesh);out.push(mesh);o.removeFromParent()}
    select(out);commit('Mirrored on '+axis.toUpperCase()+'.')},
  align(i,where){if(selected.length<2)throw Error('Select two or more bodies to align.');const B=boxOf(selected),t=[B.min,new THREE.Vector3().addVectors(B.min,B.max).multiplyScalar(.5),B.max][where].getComponent(i);
    for(const o of selected){const b=worldBox(o),v=[b.min,new THREE.Vector3().addVectors(b.min,b.max).multiplyScalar(.5),b.max][where].getComponent(i),d=new THREE.Vector3();d.setComponent(i,t-v);moveBy([o],d)}
    commit('Aligned.')},
  async group(){if(selected.length<2)throw Error('Select two or more bodies to group.');
    const kids=selected.map(docOf),bad=selected.find(o=>!o.userData.ok);if(bad)throw Error(bad.userData.why);
    const allHoles=kids.every(k=>k.hole),nb={id:newId(),kind:'group',children:kids,name:'Group '+(bodies().filter(o=>o.userData.b.kind==='group').length+1),hole:allHoles,color:kids.find(k=>!k.hole)?.color||PALETTE[0]};
    say('Combining '+kids.length+' bodies…');const L=await local(nb);nb.m=new THREE.Matrix4().makeTranslation(...L.c0).toArray();
    const mesh=await makeMesh(nb);for(const o of selected.slice())o.removeFromParent();select([]);world.add(mesh);select([mesh]);
    commit('Grouped '+kids.length+' bodies'+(kids.some(k=>k.hole)&&!allHoles?' (holes subtracted).':'.'))},
  async ungroup(){const g=selected.filter(o=>o.userData.b.kind==='group');if(!g.length)throw Error('Select a group to ungroup.');const out=[];
    for(const o of g){const d=docOf(o),M=new THREE.Matrix4().fromArray(d.m).multiply(new THREE.Matrix4().makeTranslation(...o.userData.c0.map(x=>-x)));
      for(const c of d.children){const mesh=await makeMesh({...c,m:M.clone().multiply(new THREE.Matrix4().fromArray(c.m)).toArray()});world.add(mesh);out.push(mesh)}o.removeFromParent()}
    select(out);commit('Ungrouped.')},
  async split(axis,atMm){if(selected.length!==1)throw Error('Select one body to split.');const o=selected[0];if(!o.userData.ok)throw Error(o.userData.why);
    const d=docOf(o),out=[];
    for(const half of ['below','above']){const nb={id:newId(),kind:'split',of:d,axis,at:atMm,half,name:d.name+' '+half,hole:d.hole,color:half==='above'?PALETTE[(PALETTE.indexOf(d.color)+1)%PALETTE.length]:d.color};
      const L=await local(nb);nb.m=new THREE.Matrix4().makeTranslation(...L.c0).toArray();out.push(await makeMesh(nb))}
    o.removeFromParent();select([]);out.forEach(m=>world.add(m));select(out);commit('Split on '+axis.toUpperCase()+' = '+fmt(atMm)+' '+$('units').value+'. Both halves are kept and capped.')},
  layFlat(o,n){const M=new THREE.Matrix4().makeRotationFromQuaternion(new THREE.Quaternion().setFromUnitVectors(n.clone().normalize(),new THREE.Vector3(0,0,-1)));
    const c=new THREE.Vector3();worldBox(o).getCenter(c);premul([o],M,c);moveBy([o],new THREE.Vector3(0,0,-worldBox(o).min.z));commit('Laid flat on the picked face.')},
  duplicate(){need();const out=[];for(const o of selected){const d=docOf(o);const m=new THREE.Mesh(o.geometry,material(d));m.userData={...o.userData,b:{...o.userData.b,id:newId(),name:d.name+' copy'}};
      new THREE.Matrix4().fromArray(d.m).decompose(m.position,m.quaternion,m.scale);m.position.x+=10;m.position.y+=10;world.add(m);out.push(m)}select(out);commit('Duplicated.')},
  remove(){need();const n=selected.length;for(const o of selected.slice())o.removeFromParent();select([]);commit('Deleted '+n+' bod'+(n===1?'y':'ies')+'.')},
  setHole(h){need();for(const o of selected){o.userData.b.hole=h;o.material=material(o.userData.b)}commit(h?'Set as hole.':'Set as solid.')},
  setColor(c){for(const o of selected){o.userData.b.color=c;if(!o.userData.b.hole)o.material=material(o.userData.b)}commit()},
  rename(n){if(selected.length===1&&n.trim()){selected[0].userData.b.name=n.trim().slice(0,80);commit()}},
  async setParam(k,v){need();if(!selected[0].userData.b.params)throw Error('Only shapes have shape settings.');const o=selected[0],d=docOf(o);if(!(v>0)&&k!=='top')throw Error('Enter a value above zero.');
    const nb={...d,params:{...d.params,[k]:k==='seg'?Math.max(8,Math.min(256,Math.round(v))):v}};if(nb.kind==='tube'&&nb.params.wall*2>=nb.params.d)throw Error('The wall is too thick for that diameter.');
    const b0=worldBox(o),mesh=await makeMesh(nb);o.removeFromParent();world.add(mesh);const b1=worldBox(mesh);moveBy([mesh],new THREE.Vector3(b0.min.x-b1.min.x,b0.min.y-b1.min.y,b0.min.z-b1.min.z));select([mesh]);commit('Changed '+PARAM_LABEL[k].toLowerCase()+'.')},
};
const layFlat=ops.layFlat;
const run=fn=>async(...a)=>{try{await fn(...a)}catch(e){say(e.message||String(e),true)}};

// ---------- panels ----------
$('shapes').replaceChildren(...Object.entries(SHAPES).map(([k,s])=>{const b=document.createElement('button');b.textContent=s.label;b.onclick=run(()=>ops.add(k,{hole:$('asHole').checked}));return b}));
$('solid').onclick=run(()=>ops.setHole(false));$('hole').onclick=run(()=>ops.setHole(true));
$('color').oninput=e=>ops.setColor(e.target.value);$('bName').onchange=e=>ops.rename(e.target.value);
for(const a of 'xyz'){$('p'+a).onchange=run(()=>ops.setPos(a,+$('p'+a).value*unit()));$('s'+a).onchange=run(()=>ops.setSize(a,+$('s'+a).value*unit(),$('lock').checked))}
$('pctGo').onclick=run(()=>ops.scalePct(+$('pct').value));
$('in2mm').onclick=run(()=>ops.scalePct(2540,'Converted from inches: ×25.4.'));$('mm2in').onclick=run(()=>ops.scalePct(100/25.4,'Converted to inch units: ÷25.4.'));
$('drop').onclick=run(()=>ops.drop());$('center').onclick=run(()=>ops.center());
root.querySelectorAll('[data-r]').forEach(b=>b.onclick=run(()=>{const [a,d]=b.dataset.r.split(',');return ops.rotate(a,+d)}));
$('rGo').onclick=run(()=>ops.rotate($('rAxis').value,+$('rDeg').value));
$('layflat').onclick=()=>{if(selected.length!==1){say('Select one body, then pick the face to put on the bed.');return}pickMode='layflat';$('modeTag').textContent='PICK A FACE TO PUT ON THE BED · Esc cancels';say('Click the face that should sit on the bed.')};
root.querySelectorAll('[data-mirror]').forEach(b=>b.onclick=run(()=>ops.mirror(b.dataset.mirror)));
root.querySelectorAll('[data-al]').forEach(b=>b.onclick=run(()=>{const [i,w]=b.dataset.al.split(',').map(Number);return ops.align(i,w)}));
$('group').onclick=run(()=>ops.group());$('ungroup').onclick=run(()=>ops.ungroup());
$('spGo').onclick=run(()=>ops.split($('spAxis').value,+$('spAt').value*unit()));
$('spAxis').onchange=()=>refresh();
$('dup').onclick=run(()=>ops.duplicate());$('del').onclick=run(()=>ops.remove());
$('units').onchange=()=>{root.querySelectorAll('.u').forEach(x=>x.textContent=$('units').value);refresh();showRuler()};
root.querySelectorAll('.u').forEach(x=>x.textContent='mm');
$('ruler').onclick=()=>{pickMode=pickMode==='ruler'?null:'ruler';rulerPts=[];$('ruler').classList.toggle('sel',pickMode==='ruler');$('modeTag').textContent=pickMode==='ruler'?'RULER · click two points · corners snap · Esc ends':'';showRuler()};

function volumeOf(o){   // signed volume of the drawn triangles, in world mm³ (independent of Manifold)
  const p=o.geometry.attributes.position.array;let v=0;
  for(let i=0;i<p.length;i+=9)v+=p[i]*(p[i+4]*p[i+8]-p[i+5]*p[i+7])-p[i+1]*(p[i+3]*p[i+8]-p[i+5]*p[i+6])+p[i+2]*(p[i+3]*p[i+7]-p[i+4]*p[i+6]);
  o.updateMatrixWorld(true);return Math.abs(v/6*o.matrixWorld.determinant());
}
function refresh(){
  bodyList();
  const n=selected.length,u=$('units').value,d=unit()===1?2:4;
  $('undo').disabled=at<=0;$('redo').disabled=at>=hist.length-1;
  $('noSel').hidden=!!n;$('sel').hidden=false;$('sel').classList.toggle('off',!n);
  if(!n){$('selTitle').textContent='TOOLS · select a body to use them';for(const i of $('sel').querySelectorAll('input[type=number]'))if(i.closest('#sel'))i.value='';$('nameRow').hidden=false;$('bName').value='';$('sizeBox').hidden=false;$('alignBox').hidden=true;paramPanel(null)}
  if(n){const B=boxOf(selected),s=new THREE.Vector3();B.getSize(s);const one=n===1?selected[0]:null,b=one?.userData.b;
    $('selTitle').textContent=one?(b.hole?'HOLE · ':'SOLID · ')+(b.kind==='stl'?'IMPORTED STL':b.kind.toUpperCase()):n+' BODIES SELECTED';
    $('nameRow').hidden=!one;if(one){$('bName').value=b.name||'';$('color').value=b.color||PALETTE[0]}
    for(const a of 'xyz'){$('p'+a).value=fmt(B.min['xyz'.indexOf(a)===0?'x':a]);}
    $('px').value=fmt(B.min.x);$('py').value=fmt(B.min.y);$('pz').value=fmt(B.min.z);
    $('sizeBox').hidden=!one;
    if(one){const bb=one.geometry.boundingBox;for(const a of 'xyz'){const i='xyz'.indexOf(a);$('s'+a).value=fmt((bb.max.getComponent(i)-bb.min.getComponent(i))*Math.abs(one.scale.getComponent(i)))}}
    $('alignBox').hidden=n<2;$('group').disabled=n<2;$('ungroup').disabled=!selected.some(o=>o.userData.b.kind==='group');
    $('spGo').disabled=n!==1;$('layflat').disabled=n!==1;
    if(document.activeElement!==$('spAt')&&root.activeElement!==$('spAt')){const i='xyz'.indexOf($('spAxis').value);$('spAt').value=fmt((B.min.getComponent(i)+B.max.getComponent(i))/2)}
    paramPanel(one);
    const vol=selected.filter(o=>!o.userData.b.hole).reduce((a,o)=>a+volumeOf(o),0);
    $('selStats').textContent='Envelope  '+[s.x,s.y,s.z].map(v=>fmt(v,d)).join(' × ')+' '+u+'\n'+(u==='in'?'          '+[s.x,s.y,s.z].map(v=>v.toFixed(2)).join(' × ')+' mm\n':'          '+[s.x,s.y,s.z].map(v=>(v/IN).toFixed(4)).join(' × ')+' in\n')
      +'Volume    '+(vol/unit()**3).toFixed(u==='in'?5:1)+' '+u+'³'+(one&&!one.userData.ok?'\n'+one.userData.why:'')}
  // build volume
  const solids=bodies().filter(o=>!o.userData.b.hole);
  if(!solids.length)$('sceneStats').textContent='Empty workplane.';
  else{const B=boxOf(solids),s=new THREE.Vector3();B.getSize(s);
    const out=solids.filter(o=>{const b=worldBox(o);return b.min.x<-.001||b.min.y<-.001||b.min.z<-.001||b.max.x>BED[0]+.001||b.max.y>BED[1]+.001||b.max.z>BED[2]+.001});
    const fits=s.x<=BED[0]&&s.y<=BED[1]&&s.z<=BED[2];
    $('sceneStats').textContent=solids.length+' solid'+(solids.length>1?'s':'')+' · '+(bodies().length-solids.length)+' hole'+(bodies().length-solids.length===1?'':'s')+'\nEnvelope  '+[s.x,s.y,s.z].map(v=>v.toFixed(2)).join(' × ')+' mm\n'
      +(fits?'Fits the bed in this orientation.':'TOO BIG for the bed in this orientation.')+(out.length?'\nOutside the build volume: '+out.map(o=>o.userData.b.name).join(', ')+'. Use Center on bed or Drop to bed.':fits?'\nEverything is inside the build volume.':'')+'\nFit is untested until printed.';
    $('sceneStats').classList.toggle('warn',!fits||!!out.length);
    for(const o of solids)if(o.material.emissive)o.material.emissive.set(out.includes(o)?'#5a1a10':'#000000')}
  $('hud').textContent=bodies().length?bodies().length+' bodies · '+(dirty?'unsaved changes':'saved')+(design?' · design D'+design:''):'';
  render();
}
function paramPanel(one){
  const box=$('paramBox');const P=one?.userData.b.params;
  if(!one||!P){box.replaceChildren();return}
  const h=document.createElement('h3');h.textContent='SHAPE · '+$('units').value;box.replaceChildren(h);
  for(const [k,v] of Object.entries(P)){const r=document.createElement('div');r.className='row';const l=document.createElement('label');l.textContent=PARAM_LABEL[k]||k;
    const i=document.createElement('input');i.type='number';i.step='any';i.value=k==='seg'?v:fmt(v);i.onchange=run(()=>ops.setParam(k,k==='seg'?+i.value:+i.value*unit()));r.append(l,i);box.append(r)}
}
const selBoxes=[];
function refreshMarks(){
  for(const b of selBoxes)marks.remove(b);selBoxes.length=0;
  for(const o of selected){const h=new THREE.Box3Helper(worldBox(o),'#84f7da');selBoxes.push(h);marks.add(h)}
}
let rulerLine=null;
function showRuler(){
  if(rulerLine){marks.remove(rulerLine);rulerLine=null}
  const u=$('units').value,d=unit()===1?2:4;
  if(rulerPts.length===2){const [a,b]=rulerPts,g=new THREE.BufferGeometry().setFromPoints([a,b]);rulerLine=new THREE.Line(g,new THREE.LineBasicMaterial({color:'#ffd27a',depthTest:false}));rulerLine.renderOrder=9;marks.add(rulerLine);
    const v=b.clone().sub(a);$('rulerOut').textContent='Distance  '+fmt(v.length(),d)+' '+u+'\nΔX '+fmt(v.x,d)+'  ΔY '+fmt(v.y,d)+'  ΔZ '+fmt(v.z,d)+' '+u+'\nFrom ('+[a.x,a.y,a.z].map(x=>fmt(x,d)).join(', ')+')\nTo   ('+[b.x,b.y,b.z].map(x=>fmt(x,d)).join(', ')+')'}
  else $('rulerOut').textContent=pickMode==='ruler'?(rulerPts.length?'Click the second point.':'Click the first point.'):'Press Ruler, then click two points.';
  render();
}

// ---------- views ----------
function cameraScale(){return cam.isOrthographicCamera?(ortho.top-ortho.bottom)/ortho.zoom:cam.position.distanceTo(orbit.target)}
function frame(list){
  const B=list.length?boxOf(list):new THREE.Box3(new THREE.Vector3(0,0,0),new THREE.Vector3(220,220,40));
  const c=new THREE.Vector3(),s=new THREE.Vector3();B.getCenter(c);B.getSize(s);const r=Math.max(list.length?2:20,s.length()/2);
  const dir=cam.position.clone().sub(orbit.target).normalize();orbit.target.copy(c);
  persp.position.copy(c).addScaledVector(dir,r/Math.sin(THREE.MathUtils.degToRad(persp.fov/2))*1.1);
  ortho.position.copy(c).addScaledVector(dir,2000);ortho.userData.s=r*1.15;ortho.zoom=1;resize();orbit.update();render();
}
function view(dir){const d=new THREE.Vector3(...dir).normalize();for(const c of [persp,ortho])c.position.copy(orbit.target).addScaledVector(d,c===ortho?2000:Math.max(150,cam.position.distanceTo(orbit.target)));orbit.update();frame(selected.length?selected:bodies())}
$('vIso').onclick=()=>view([1,-1.3,1]);$('vTop').onclick=()=>view([0,-0.0001,1]);$('vFront').onclick=()=>view([0,-1,0]);$('vSide').onclick=()=>view([1,0,0]);
$('vFit').onclick=()=>frame(selected.length?selected:bodies());
$('vOrtho').onclick=()=>{const was=cam;cam=cam===persp?ortho:persp;cam.position.copy(was.position);orbit.object=cam;tc.camera=cam;$('vOrtho').classList.toggle('sel',cam===ortho);frame(selected.length?selected:bodies())};

// ---------- keys ----------
renderer.domElement.addEventListener('keydown',e=>{
  if(/INPUT|SELECT|TEXTAREA/.test(e.target.tagName))return;const k=e.key.toLowerCase(),c=e.ctrlKey||e.metaKey;
  if(c&&k==='z'){e.preventDefault();(e.shiftKey?$('redo'):$('undo')).click()}
  else if(c&&k==='y'){e.preventDefault();$('redo').click()}
  else if(c&&k==='g'){e.preventDefault();(e.shiftKey?$('ungroup'):$('group')).click()}
  else if(c&&k==='d'){e.preventDefault();$('dup').click()}
  else if(k==='delete'||k==='backspace'){if(selected.length){e.preventDefault();$('del').click()}}
  else if(k==='escape'){pickMode=null;rulerPts=[];$('ruler').classList.remove('sel');$('modeTag').textContent='';showRuler();select([])}
  else if(k==='m')setMode('translate');else if(k==='r')setMode('rotate');else if(k==='s')setMode('scale');
  else if(k==='d'&&selected.length)$('drop').click();else if(k==='f')$('vFit').click();else if(k==='h'&&selected.length)ops.setHole(!selected[0].userData.b.hole);
});

// ---------- project, save, export ----------
let design=0,designBase=0;
function csrf(){const t=window.__HERMES_CONFIG__?.csrfToken;return t?{'X-Hermes-CSRF-Token':t}:{}}
async function getJSON(q){const r=await fetch(API+q,{credentials:'same-origin',cache:'no-store',headers:{Accept:'application/json'}});const d=await r.json().catch(()=>({error:'No answer from printer storage.'}));if(!r.ok||d.error)throw Error(d.error||'Error '+r.status);return d}
async function post(q,body,type){const r=await fetch(API+q,{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':type||'application/json',Accept:'application/json',...csrf()},body:type?body:JSON.stringify(body)});
  const d=await r.json().catch(()=>({error:'No answer from printer storage.'}));if(!r.ok||d.error)throw Error(d.error||'Error '+r.status);return d}
async function exportSolid(){   // union of every solid top-level body (ungrouped holes are not part of the print)
  const solids=bodies().filter(o=>!o.userData.b.hole);if(!solids.length)throw Error('There is no solid to export.');
  let pos,how;
  if(solids.every(o=>o.userData.ok)){const parts=[];for(const o of solids)parts.push(await worldMan(docOf(o)));const u=parts.length>1?MF.Manifold.union(parts):parts[0];
    const g=geoFromMan(u);pos=g.attributes.position.array;how='merged into one solid';}
  else{const arr=[];for(const o of solids){o.updateMatrixWorld(true);const p=o.geometry.attributes.position.array,M=o.matrixWorld,v=new THREE.Vector3(),flip=M.determinant()<0;
      for(let i=0;i<p.length;i+=9){const tri=[0,1,2].map(j=>v.set(p[i+j*3],p[i+j*3+1],p[i+j*3+2]).applyMatrix4(M).toArray());if(flip)tri.reverse();arr.push(...tri.flat())}}
    pos=Float32Array.from(arr);how='written as separate shells (one body is not watertight)'}
  const n=pos.length/9,buf=new ArrayBuffer(84+n*50),dv=new DataView(buf);
  new Uint8Array(buf,0,80).set(new TextEncoder().encode(('VULCAN FORGE '+(ctx.project()||'design')).slice(0,80)));dv.setUint32(80,n,true);
  let vol=0;const lo=[1/0,1/0,1/0],hi=[-1/0,-1/0,-1/0];
  for(let i=0;i<n;i++){const o=84+i*50,p=i*9,a=[pos[p],pos[p+1],pos[p+2]],b=[pos[p+3],pos[p+4],pos[p+5]],c=[pos[p+6],pos[p+7],pos[p+8]];
    const ux=b[0]-a[0],uy=b[1]-a[1],uz=b[2]-a[2],vx=c[0]-a[0],vy=c[1]-a[1],vz=c[2]-a[2];let nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;const L=Math.hypot(nx,ny,nz)||1;
    dv.setFloat32(o,nx/L,true);dv.setFloat32(o+4,ny/L,true);dv.setFloat32(o+8,nz/L,true);
    for(let j=0;j<9;j++){dv.setFloat32(o+12+j*4,pos[p+j],true);const k=j%3;if(pos[p+j]<lo[k])lo[k]=pos[p+j];if(pos[p+j]>hi[k])hi[k]=pos[p+j]}
    vol+=(a[0]*(b[1]*c[2]-b[2]*c[1])-a[1]*(b[0]*c[2]-b[2]*c[0])+a[2]*(b[0]*c[1]-b[1]*c[0]))/6}
  return {buf,n,how,size:hi.map((h,i)=>h-lo[i]),vol:Math.abs(vol),holesLeft:bodies().some(o=>o.userData.b.hole)};
}
$('download').onclick=run(async()=>{const e=await exportSolid(),a=document.createElement('a');a.href=URL.createObjectURL(new Blob([e.buf],{type:'model/stl'}));a.download=(ctx.project()||'forge')+(design?' D'+design:'')+'.stl';a.click();setTimeout(()=>URL.revokeObjectURL(a.href),5000);
  say('Downloaded the solid: '+e.n.toLocaleString()+' triangles, '+e.size.map(v=>v.toFixed(2)).join(' × ')+' mm, '+e.how+'.'+(e.holesLeft?' Holes that are not grouped are not part of the solid.':''))});
$('save').onclick=run(()=>saveDesign());
async function saveDesign(){
  const name=ctx.project();if(!name)throw Error('Open or create a project first.');
  const e=await exportSolid();say('Saving design…');
  const s=await post('?part=scene&name='+encodeURIComponent(name),{base:designBase,scene:sceneDoc()});
  const chk=(await post('?part=scene&stl=1&name='+encodeURIComponent(name)+'&n='+s.n,e.buf,'application/octet-stream')).check;
  design=designBase=s.n;dirty=false;
  const same=chk.size_mm.every((v,i)=>Math.abs(v-e.size[i])<.01)&&Math.abs(chk.volume_mm3-e.vol)<=Math.max(.01,e.vol*1e-6);
  say('Saved design D'+s.n+'. Server check of the saved solid: '+chk.size_mm.map(v=>v.toFixed(2)).join(' × ')+' mm, '+chk.volume_mm3.toFixed(1)+' mm³, '+chk.n.toLocaleString()+' triangles · '+(same?'matches the editor.':'DOES NOT MATCH the editor ('+e.size.map(v=>v.toFixed(2)).join(' × ')+' mm, '+e.vol.toFixed(1)+' mm³). Do not print it; report this.'),!same);
  await loadDesigns(s.n);refresh();await showSlices()}
let designRows=[];
function ask3(text,buttons){return new Promise(res=>{const w=document.createElement('div');w.className='ask3';const box=document.createElement('div');
  const p=document.createElement('div');p.textContent=text;const row=document.createElement('div');row.className='row';
  for(const [label,val,cls] of buttons){const b=document.createElement('button');b.textContent=label;if(cls)b.className=cls;b.onclick=()=>{w.remove();res(val)};row.append(b)}
  box.append(p,row);w.append(box);root.querySelector('.forge').append(w);row.lastChild.focus()})}
$('close').onclick=run(async()=>{
  if(dirty&&bodies().length){const a=await ask3('The design has unsaved changes.',[['Cancel','cancel'],['Discard changes','discard','danger'],['Save design','save','prime']]);
    if(a==='cancel')return;if(a==='save'){await saveDesign();if(dirty)return}if(a==='discard')dirty=false}
  dirty=false;ctx.close?.();
});
$('delDesign').onclick=run(async()=>{const n=+$('designs').value,r=designRows.find(x=>x.n===n);if(!n||!r)return;
  const when=r.at?r.at.slice(0,16).replace('T',' '):'unknown time';
  const a=await ask3('Delete design D'+n+' of '+ctx.project()+', saved '+when+(r.size_mm?' ('+r.size_mm.map(v=>v.toFixed(1)).join(' × ')+' mm)':'')+'? Its saved solid and any slices go to the project\'s deleted folder. Imported STL and starting files are not touched.',[['Cancel','cancel'],['Delete D'+n,'del','danger']]);
  if(a!=='del')return;await post('?part=scene&name='+encodeURIComponent(ctx.project())+'&delete='+n,{confirm:n});
  if(design===n){design=0;dirty=true}const d=await loadDesigns();designBase=d.designs.at(-1)?.n||0;say('Deleted design D'+n+'.'+(d.designs.length?'':' No saved designs left.'));await showSlices().catch(()=>{});
});
async function loadDesigns(sel){
  const name=ctx.project();$('designs').replaceChildren();if(!name)return;
  const d=await getJSON('?part=scene&name='+encodeURIComponent(name));
  for(const r of d.designs.slice().reverse())$('designs').add(new Option('D'+r.n+(r.at?' · '+r.at.slice(5,16).replace('T',' '):'')+(r.size_mm?' · '+r.size_mm.map(v=>Math.round(v)).join('×')+' mm':''),r.n));
  if(sel)$('designs').value=sel;$('openDesign').disabled=$('delDesign').disabled=!d.designs.length;designRows=d.designs;return d;
}
$('openDesign').onclick=run(async()=>{const n=+$('designs').value;if(!n)return;if(dirty&&!confirm('Discard the unsaved changes in the editor?'))return;
  const d=await getJSON('?part=scene&name='+encodeURIComponent(ctx.project())+'&n='+n);await restore(JSON.stringify(d.scene));selectDefault();hist=[JSON.stringify(sceneDoc())];at=0;design=n;designBase=d.designs.at(-1).n;dirty=false;frame(bodies());showSlices().catch(()=>{});say('Opened design D'+n+'.'+(n!==designBase?' Saving makes it the newest design.':''))});
// ---------- slice and send (phase 3) ----------
let lastSlice=null;
const hms=s=>{const h=Math.floor(s/3600),m=Math.round(s%3600/60);return (h?h+' h ':'')+m+' min'};
async function showSlices(){
  const name=ctx.project();$('slDown').hidden=$('slSend').hidden=true;lastSlice=null;$('slOut').classList.remove('warn');
  let d=null;if(name){try{d=await getJSON('?part=slice&name='+encodeURIComponent(name)+'&n='+(design||0))}catch(e){d=null}}
  $('printBox').hidden=$('printHead').hidden=!d;           // slicing not on this server yet: show nothing that cannot work
  if(!d)return;
  if(!d.available){$('slOut').textContent='The slicer is not installed on Smedley.';$('slice').disabled=true;return}
  $('slice').disabled=false;
  if(!design){$('slOut').textContent='Save the design, then slice it.';return}
  const s=d.slices.at(-1);if(s)sliceResult(s);else $('slOut').textContent='Design D'+design+' is not sliced yet.';
}
function sliceResult(s){
  lastSlice=s;const e=s.extent_mm;
  $('slOut').textContent='D'+s.n+' · slice S'+s.k+' · '+s.settings.material+' · '+s.settings.quality+' mm · '+s.settings.infill+'% infill'+(s.settings.supports!=='none'?' · supports':'')+(s.settings.brim?' · brim':'')
    +'\nPrint time  '+hms(s.time_s)+'\nFilament    '+(s.filament_mm/1000).toFixed(2)+' m · '+s.filament_g+' g\nLayers      '+s.layers
    +'\nPrinted extent X '+e.min[0].toFixed(1)+'–'+e.max[0].toFixed(1)+'  Y '+e.min[1].toFixed(1)+'–'+e.max[1].toFixed(1)+'  Z to '+e.max[2].toFixed(2)+' mm'
    +'\n'+(s.inside_bed?'Every printed move is on the bed.':'SOME PRINTED MOVES ARE OFF THE BED. Do not send this.')+(s.warnings?.length?'\nSlicer notes: '+s.warnings.join(' · '):'')+'\nVULCAN file name: '+s.vulcan_name;
  $('slOut').classList.toggle('warn',!s.inside_bed);$('slDown').hidden=false;$('slSend').hidden=!s.inside_bed;
}
$('slice').onclick=run(async()=>{
  const name=ctx.project();if(!name)throw Error('Open or create a project first.');
  if(!design||dirty)throw Error('Save the design first. Slicing uses the saved, server-checked solid.');
  $('slice').disabled=true;say('Slicing design D'+design+'… this can take a minute.');
  try{const r=await post('?part=slice&name='+encodeURIComponent(name),{n:design,quality:$('slQ').value,material:$('slM').value,infill:+$('slI').value,supports:$('slS').value,brim:$('slB').checked});
    sliceResult(r);say('Sliced D'+design+' (S'+r.k+'): '+hms(r.time_s)+', '+r.filament_g+' g of '+r.settings.material+'.',!r.inside_bed)}
  finally{$('slice').disabled=false}});
const gurl=s=>API+'?part=slice&raw=1&name='+encodeURIComponent(ctx.project())+'&n='+s.n+'&k='+s.k;
$('slDown').onclick=()=>{if(!lastSlice)return;const a=document.createElement('a');a.href=gurl(lastSlice);a.download=lastSlice.vulcan_name;a.click()};
$('slSend').onclick=run(async()=>{
  const s=lastSlice;if(!s||!s.inside_bed)return;
  if(!confirm('Put '+s.vulcan_name+' on VULCAN\'s file list? This does not start a print.'))return;
  say('Sending '+s.vulcan_name+' to VULCAN…');
  const g=await fetch(gurl(s),{credentials:'same-origin',cache:'no-store'});if(!g.ok)throw Error('Could not read the G-code ('+g.status+').');
  const body=await g.blob();
  const r=await fetch('/api/biggy/printer/vulcan/upload?name='+encodeURIComponent(s.vulcan_name),{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'Content-Type':'application/octet-stream',Accept:'application/json',...csrf()},body});
  const d=await r.json().catch(()=>({error:'No answer from VULCAN.'}));
  if(!r.ok||d.error)throw Error('VULCAN did not take the file: '+(d.error||r.status));
  say('VULCAN has '+d.name+' in its file list. Nothing is printing: start it from the VULCAN controls when you are ready.')});
// ---------- Biggy (phase 4): proposals become the same operations as the menus ----------
const STEP={
  select:a=>ops.select(a.names),add:a=>ops.add(a.kind,{hole:a.hole,params:a.params,at:a.at,name:a.name}),set_position:a=>ops.setPos(a.axis,a.value),
  set_size:a=>ops.setSize(a.axis,a.value,a.keep_proportions),scale_percent:a=>ops.scalePct(a.percent),inch_to_mm:()=>ops.scalePct(2540,'Converted from inches: ×25.4.'),
  rotate:a=>ops.rotate(a.axis,a.degrees),mirror:a=>ops.mirror(a.axis),align:a=>ops.align('xyz'.indexOf(a.axis),{min:0,mid:1,max:2}[a.to]),
  group:()=>ops.group(),ungroup:()=>ops.ungroup(),split:a=>ops.split(a.axis,a.at),drop_to_bed:()=>ops.drop(),center_on_bed:()=>ops.center(),
  duplicate:()=>ops.duplicate(),delete:()=>ops.remove(),set_hole:a=>ops.setHole(a.hole),rename:a=>ops.rename(a.name),set_shape:a=>ops.setParam(a.key,a.value),
  import_stl:a=>ops.importSTL(a.file)};
const stepText=s=>s.op.replace(/_/g,' ')+(Object.keys(s.args).length?' '+JSON.stringify(s.args).replace(/[{}"]/g,'').replace(/,/g,', ').replace(/:/g,' '):'');
let pending=[],asking=false;
async function ask(text,voice){
  const name=ctx.project();if(!name)throw Error('Open or create a project first.');
  if(asking)throw Error('Biggy is still answering.');asking=true;$('askGo').disabled=true;const who=$('who').selectedOptions[0].textContent;say(who+' is thinking…');
  try{const r=await post('?part=assist&name='+encodeURIComponent(name),{question:text,voice:!!voice,model:$('who').value,units:$('units').value,scene:ops.list().map(b=>({...b,min:b.min.map(v=>+v.toFixed(3)),size:b.size.map(v=>+v.toFixed(3))}))});
    pending=r.ops||[];$('answer').hidden=false;$('reply').textContent=r.answer;
    $('steps').replaceChildren(...pending.map(s=>Object.assign(document.createElement('li'),{textContent:stepText(s)})));
    $('applySteps').hidden=$('dropSteps').hidden=!pending.length;say(pending.length?who+' proposed '+pending.length+' step'+(pending.length>1?'s':'')+'.':'Biggy answered.');
    if(pending.length&&$('autoApply').checked)await applySteps();
  }finally{asking=false;$('askGo').disabled=false}
}
async function applySteps(){
  const li=[...$('steps').children];
  for(let i=0;i<pending.length;i++){try{await STEP[pending[i].op](pending[i].args);li[i]?.classList.add('done')}
    catch(e){li[i]?.classList.add('fail');pending=[];$('applySteps').hidden=true;throw Error('Step '+(i+1)+' stopped: '+(e.message||e)+' Earlier steps stay; use Undo to step back.')}}
  say('Ran '+pending.length+' step'+(pending.length>1?'s':'')+' from '+$('who').selectedOptions[0].textContent+'. Undo steps back one at a time.');pending=[];$('applySteps').hidden=true;
}
$('askGo').onclick=run(async()=>{const t=$('ask').value.trim();if(!t)return;$('ask').value='';await ask(t)});
$('ask').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();$('askGo').click()}});
$('applySteps').onclick=run(applySteps);$('dropSteps').onclick=()=>{pending=[];$('answer').hidden=true};
let voiceApi=null,prevVoice=null;
function unarmVoice(){if(voiceApi&&window.__biggyCreate3d===voiceApi)window.__biggyCreate3d=prevVoice;voiceApi=null;$('askVoice').classList.remove('sel');$('askVoice').setAttribute('aria-pressed','false')}
$('askVoice').onclick=()=>{
  if(voiceApi){unarmVoice();say('Voice off.');return}
  prevVoice=window.__biggyCreate3d;if(prevVoice?.armed?.()){say('Another window has voice armed. Turn it off there first.',true);return}
  voiceApi={armed:()=>!!ctx.project()&&host.isConnected&&!document.hidden&&!asking,
    say:text=>{if(!voiceApi?.armed()||!text?.trim())return {ok:false,detail:'FORGE is busy or has no project open.'};
      $('ask').value='';run(()=>ask(text.trim().slice(0,2000),true))();return {ok:true,detail:'Sent to Biggy in FORGE.'}}};
  window.__biggyCreate3d=voiceApi;$('askVoice').classList.add('sel');$('askVoice').setAttribute('aria-pressed','true');say('Voice armed: use Biggy push-to-talk and speak the change.');
};
$('projPage').onclick=()=>ctx.page?.();
$('aiGo').onclick=run(async()=>{
  const name=ctx.project();if(!name)throw Error('Open or create a project first.');const f=$('aiImg').files[0];
  if(!f)throw Error('Choose a picture first (PNG or JPEG).');if(!/^image\/(png|jpeg)$/.test(f.type))throw Error('Use a PNG or JPEG picture.');
  $('aiGo').disabled=true;say('Generating a shape from '+f.name+' on this Mac… about a minute.');
  try{const r=await post('?part=generate&name='+encodeURIComponent(name),await f.arrayBuffer(),f.type);
    await listSTLs();await ops.importSTL(r.file);
    say('AI shape '+r.n+' added from '+f.name+' in '+r.seconds+' s · '+r.faces.toLocaleString()+' triangles · '+(r.watertight?'closed mesh':'NOT a closed mesh')+'. It is 100 mm on its longest side: set the real size before printing.')}
  finally{$('aiGo').disabled=false}});
async function previewSTL(file){
  select([]);say('Loading '+pretty(file)+' for a look…');
  const L=await local({kind:'stl',file}),g=L.geo,bb=g.boundingBox,sz=new THREE.Vector3();bb.getSize(sz);
  previewG.clear();const m=new THREE.Mesh(g,material({color:'#ffcf77'}));m.position.set(110,110,sz.z/2);previewG.add(m);
  if(!preview)scene.add(previewG);preview=file;world.visible=pivot.visible=marks.visible=false;tc.detach();
  const fit=sz.x<=BED[0]&&sz.y<=BED[1]&&sz.z<=BED[2],u=$('units').value,f=v=>fmt(v);
  $('pvText').textContent='VIEW ONLY · '+pretty(file)+' · native 1:1\nEnvelope '+[sz.x,sz.y,sz.z].map(f).join(' × ')+' '+u+' · volume '+(L.ok?(L.man.volume()/unit()**3).toFixed(unit()===1?1:4)+' '+u+'³':'n/a (not a closed mesh)')+
    '\n'+(fit?'Fits the 220 × 220 × 300 mm build volume as drawn.':'Larger than the 220 × 220 × 300 mm build volume as drawn.')+' Nothing here changes the design.';
  $('pv').hidden=false;$('pvAdd').onclick=run(async()=>{const f=preview;endPreview();await ops.importSTL(f)});frame([m]);say('Looking at '+pretty(file)+' on its own. Back to design returns to your work.');
}
function endPreview(quiet){if(!preview)return;scene.remove(previewG);previewG.clear();preview=null;world.visible=pivot.visible=marks.visible=true;$('pv').hidden=true;frame(bodies().filter(o=>o.visible));if(!quiet)say('Back to the design.');refresh()}
$('pvBack').onclick=()=>endPreview();
function selectDefault(){   // after opening a design: the largest body is selected so the tools are live
  const vis=bodies().filter(o=>o.visible);if(!vis.length)return;
  const size=o=>{const s=new THREE.Vector3();worldBox(o).getSize(s);return s.x*s.y*s.z};
  select([vis.reduce((a,o)=>size(o)>size(a)?o:a)]);
}
function bodyList(){
  const box=$('blist'),list=bodies();if(!list.length){box.textContent='No bodies yet.';return}
  const all=document.createElement('button');all.textContent='Show all';all.style.width='100%';all.onclick=()=>ops.show(null,true);
  box.replaceChildren(all,...list.map(o=>{const b=o.userData.b,row=document.createElement('div');row.className='brow'+(o.visible?'':' off');
    const n=document.createElement('button');n.className='bn'+(selected.includes(o)?' sel':'');n.textContent=(b.hole?'◌ ':'● ')+b.name;n.title='Select '+b.name;
    n.onclick=()=>{if(preview)endPreview(true);if(!o.visible)o.visible=true;select([o])};
    const v=document.createElement('button');v.textContent=o.visible?'Hide':'Show';v.onclick=()=>ops.show([b.name],!o.visible);
    const so=document.createElement('button');so.textContent='Solo';so.title='Show only '+b.name;so.onclick=run(()=>ops.solo(b.name));
    row.append(n,v,so);return row}));
}
async function listSTLs(){
  const name=ctx.project(),box=$('stls');if(!name){box.textContent='No project open.';return []}
  const d=await getJSON('?part=files&name='+encodeURIComponent(name)),stls=d.files.filter(f=>/\.stl$/i.test(f.name));
  box.replaceChildren(...(stls.length?stls.map(f=>{const row=document.createElement('div');row.className='filerow';
    const mk=(t,cls,title,fn)=>{const b=document.createElement('button');b.textContent=t;b.className=cls;b.title=title;b.onclick=run(fn);return b};
    row.append(mk(pretty(f.name),'stl','Look at '+f.name+' on its own (view only)',()=>previewSTL(f.name)),
      mk('+','pm','Add '+f.name+' to the design at 1:1',()=>ops.importSTL(f.name)),
      mk('−','pm','Remove '+f.name+' from the design',()=>ops.removeFile(f.name)));return row}):[Object.assign(document.createElement('span'),{textContent:'No STL files in this project. Use Add starting files above.'})]));
  return stls;
}
async function open(){
  endPreview(true);select([]);world.clear();hist=[];at=-1;design=designBase=0;dirty=false;rulerPts=[];showRuler();
  const name=ctx.project();$('projName').textContent=name||'';$('projName').title=name||'';$('projPage').hidden=!ctx.page;
  if(!name){say('Create or open a project to start designing.');commit();return}
  try{await manifold();const [stls,d]=await Promise.all([listSTLs(),loadDesigns()]);
    try{await getJSON('?part=assist&name='+encodeURIComponent(name));$('assist').hidden=false}catch(e){$('assist').hidden=true;unarmVoice()}
    try{await getJSON('?part=generate&name='+encodeURIComponent(name));$('aiSec').hidden=false}catch(e){$('aiSec').hidden=true}   // only when the local generator is installed and the route answers
    try{await post('?part=scene&name='+encodeURIComponent(name)+'&delete=0',{confirm:-1});$('delDesign').hidden=true}catch(e){$('delDesign').hidden=!/Confirm which design/.test(e.message)}   // shown only when the server can delete   // only when the server has Biggy for FORGE
    if(d?.scene){await restore(JSON.stringify(d.scene));selectDefault();design=designBase=d.n;say('Opened design D'+d.n+' of '+name+'.')}
    else{const b=ctx.brief?.();const src=b?.start==='stl'?String(b.source||'').split(' · ')[0]:'';
      if(src&&stls.some(f=>f.name===src)){await ops.importSTL(src);dirty=true}
      else say(stls.length?'Add a shape, or add one of the project STL files from the left.':'Add a shape to start.')}
    hist=[JSON.stringify(sceneDoc())];at=0;frame(bodies());refresh();
    const mat=ctx.brief?.()?.material;if(mat==='PLA'||mat==='PETG')$('slM').value=mat;await showSlices();
  }catch(e){say(e.message||String(e),true)}
}
resize();view([1,-1.3,1]);
manifold().then(()=>{if(!ctx.project())say('Create or open a project to start designing.')},e=>say('The boolean engine did not load: '+e.message,true));
return {open,ops,scene:sceneDoc,selected:()=>selected.map(docOf),isDirty:()=>dirty,
  destroy(){unarmVoice();ro.disconnect();tc.dispose();orbit.dispose();renderer.dispose()}};
}
