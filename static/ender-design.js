export function mountDesign(host,dialog,initial,revision,leave){
 const root=host.shadowRoot||host.attachShadow({mode:'open'});
 root.innerHTML="<style>\n*{box-sizing:border-box}:host{display:block;background:#0b1118;margin:0;color:#e8f1f8;font:15px system-ui,sans-serif}main{max-width:1390px;padding:22px 3vw;margin:auto}\nheader,.bar,.row,.tabs,footer{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}header{padding-bottom:20px;border-bottom:1px solid #2a3947}b{font-weight:600}\nsmall,.tag,.note,.val,header,footer{font:12px/1.6 Consolas,monospace;letter-spacing:.05em;color:#9ab0c4}header strong{color:#72e6cb;letter-spacing:.14em;font-size:15px}h1{font-size:clamp(23px,3vw,34px);letter-spacing:-.035em;margin:16px 0 6px}h2{font-size:17px;margin:0 0 14px}p{font-size:14px;line-height:1.55;margin:6px 0 12px;color:#aabfcf}.tag{color:#ffcf77;border:1px solid #715a36;background:#2e261b;padding:4px 10px;border-radius:4px}\n.grid{display:grid;grid-template-columns:minmax(0,1fr) 354px;gap:16px;margin:16px 0}.box{background:#111c27;border:1px solid #2b3b4a;border-radius:10px;overflow:hidden}.panel{padding:18px}.bar{padding:13px 15px;border-bottom:1px solid #273847}.tabs{gap:6px}\n#model{display:flex;gap:4px;flex:3}#model button{padding:7px 6px}\nbutton,.load{font:600 13px system-ui;color:#c9dbe9;background:#192a39;border:1px solid #34495d;padding:9px 13px;border-radius:5px;cursor:pointer;text-align:center}button:hover,.load:hover,button.sel{background:#1c4043;border-color:#4eafa0;color:#84f7da}button.prime{color:#092923;background:#75e6cb;border-color:#75e6cb}button:disabled{opacity:.42;cursor:default}\n.stage{position:relative;background:radial-gradient(ellipse at 46% 42%,#1e3545,transparent 72%),linear-gradient(#22324055 1px,transparent 1px),linear-gradient(90deg,#22324055 1px,transparent 1px);background-size:auto,32px 32px,32px 32px}\ncanvas{width:100%;height:clamp(330px,43vh,550px);display:block;touch-action:none;cursor:grab}canvas:active{cursor:grabbing}.note{position:absolute;left:16px;top:14px;pointer-events:none}#hint{padding:0 14px 13px;text-align:center;display:block}\n.stats{display:grid;grid-template-columns:1.3fr 1fr 1fr;border-top:1px solid #2c4052}.stats div{padding:14px}.stats b{display:block;margin-top:6px;font:14px Consolas,monospace;color:#87e3d2}\nlabel.row{margin:10px 0;font-size:14px}input[type=number]{border:1px solid #39546a;color:white;background:#0a151f;width:113px;font:16px Consolas,monospace;padding:8px;border-radius:4px}summary{cursor:pointer;font-size:14px;color:#7cdecf}details{margin:14px 0}hr{border:0;border-top:1px solid #293b4c;margin:16px 0}.export{display:grid;grid-template-columns:1fr 1fr;gap:7px}.export button{padding:11px 3px}#msg{font-size:13px;color:#fbcc79;margin:8px 0}#msg:empty{display:none}.guide{display:grid;grid-template-columns:1fr 1fr 1fr;gap:26px}.guide b{color:#dfedf6}.guide span{color:#72e6cb;margin-right:8px;font:14px Consolas,monospace}\nfooter{margin-top:18px} [hidden]{display:none!important}@media(max-width:890px){.grid,.guide{grid-template-columns:1fr}.guide{gap:6px}.stats div{padding:9px}.stats b{font-size:13px}.stats small{font-size:10px}}\n\n.shelf{margin:15px 0 6px}.shelf input,select{padding:8px;background:#0a151f;border:1px solid #39546a;border-radius:5px;color:white;font:14px system-ui;max-width:210px}\n#notice{min-height:21px;font:13px/1.6 monospace;color:#88dbcc}#notice.warn{color:#ffcf77}\n#device{color:#b9cfdc} .export{grid-template-columns:repeat(3,1fr)} #exit{margin-left:8px}\nmain{padding:16px 2.3vw}header{padding-bottom:12px} #save{min-width:115px}\n\nmain{padding:12px 1.6vw}.shelf{margin-top:10px}h1{font-size:24px;margin-top:7px}.grid{grid-template-columns:minmax(0,1fr) 388px;gap:12px;margin-top:8px;align-items:start}\n.right{padding:12px}.right .row{margin-bottom:7px}.right select,.right button,#revert{padding:7px 10px}\n#pages{display:flex;gap:5px;border-bottom:1px solid #304250;padding-bottom:9px}#pages button{flex:1}\n#thread{height:clamp(165px,28vh,415px);overflow:auto;overscroll-behavior:contain;padding:8px;background:#09131d;border:1px solid #24394a;border-radius:5px}\n#thread p{font-size:14px;color:#dde9f1;white-space:pre-wrap;overflow-wrap:anywhere;margin:2px 0 11px;line-height:1.45}\n#thread small{color:#7ce3ce}#thread .proposal{white-space:pre-wrap;text-align:left;color:#ffdc8e;width:100%;margin-bottom:8px}\n#thread .byMe{color:#9bc4ff}.composer{display:flex;gap:6px}textarea{resize:vertical;min-width:0;flex:1;color:white;background:#0a151f;border:1px solid #39546a;border-radius:4px;padding:9px;font:14px system-ui}\n#fit,#chatStatus{font:12px/1.45 system-ui;color:#aad7d3;padding:5px 0}#fit{padding-top:0}#chatStatus{min-height:30px}.warn{color:#ffc87a!important}\n#review .row{font:13px system-ui}#advice{font-size:12px;margin-bottom:0}.right hr{margin:10px 0}canvas{height:clamp(330px,48vh,600px)}\n@media(max-width:980px){.grid{grid-template-columns:1fr}canvas{height:36vh}.grid>*{min-width:0}.stats b{overflow-wrap:anywhere}.shelf input,select{max-width:150px}.tabs{justify-content:flex-start}.stats{grid-template-columns:1fr 1fr 1fr}}\n\nmain.forge .grid{display:none!important}main.forge #profileBox,main.forge #editDims,main.forge .export,main.forge #fit,main.forge #advice,main.forge #revs,main.forge #new,main.forge #sketch,main.forge #name,main.forge #save,main.forge #revert,main.forge #status,main.forge>details{display:none!important}\n#forgeHost{margin:10px 0;height:calc(100vh - 60px)}main.opening>*{visibility:hidden}main.opening::after{content:attr(data-opening);position:fixed;inset:0;display:flex;align-items:center;justify-content:center;font:600 16px Consolas,monospace;letter-spacing:.08em;color:#84f7da;background:#0b1118;z-index:80}main.forge.full #forgeHost{position:fixed;inset:0;z-index:60;margin:0;height:100vh;padding:6px;background:#0b1118}main.starting #forgeHost{display:none}\n</style><main><header><strong>VULCAN &nbsp; / &nbsp; DESIGN &amp; REVIEW</strong><button id=\"exit\" title=\"Close Design &amp; Review and go back to VULCAN controls\">Close ✕</button></header>\n<div class=\"row shelf\"><div class=\"tabs\">\n<label>Models <select id=\"models\" aria-label=\"Saved models\"></select></label>\n<select id=\"revs\" aria-label=\"Revision\"></select><button id=\"load\">Open</button>\n<button id=\"newProject\" class=\"prime\">New project</button><button id=\"wsForge\" title=\"VULCAN FORGE: the STL design editor\">FORGE editor</button><button id=\"wsProfile\" title=\"The 2D profile and probe-rack tool\">Profile tool</button><button id=\"new\">New rack</button><button id=\"sketch\">New profile</button></div>\n<div class=\"tabs\"><input id=\"name\" aria-label=\"Model name\" placeholder=\"Model name\" maxlength=\"60\" value=\"Oscope Clip\"><button id=\"save\" class=\"prime\">Save revision</button></div></div>\n<div class=\"row\"><div id=\"notice\" role=\"status\"></div><button hidden id=\"revert\">Revert to saved</button></div>\n<div id=\"shape\" hidden class=\"box panel\"><label>Base <select id=\"kind\"><option>Rectangle</option><option>Circle</option></select></label> <label><span id=\"wx\">Width</span> (in) <input type=\"number\" min=\".01\" max=\"8.66\" step=\"any\" id=\"sx\" value=\"2\"></label> <label id=\"wy\">Depth (in) <input type=\"number\" min=\".01\" max=\"8.66\" step=\"any\" id=\"sy\" value=\"1\"></label> <button id=\"build\">Create profile</button> <button id=\"dismiss\">Cancel</button></div>\n<div class=\"row\"><h1 id=\"title\">Four-probe rack</h1><span class=\"tag\" id=\"status\">INCHES  ·  FIT UNTESTED</span></div>\n<p id=\"sub\">One right upright. Four independent jaws facing the chair. Pull each probe straight forward.</p>\n<div id=\"forgeHost\" hidden></div><div class=\"grid\"><section class=\"box\" id=\"profileBox\"><div class=\"bar\"><div class=\"tabs\"><button class=\"sel\" id=\"iso\">3D solid</button><button id=\"top\">Plan</button><button id=\"side\">Front</button></div><div class=\"tabs\"><select id=\"viewSrc\" aria-label=\"What the 3D view shows\" hidden></select><select id=\"meshUnit\" aria-label=\"STL file units\" hidden><option value=\"1\">STL in mm</option><option value=\"25.4\">STL in inches</option></select><button id=\"reset\">Reset view</button><label class=\"load\" for=\"file\">Open DXF</label><input hidden type=\"file\" accept=\".dxf\" id=\"file\"></div></div>\n<div class=\"stage\"><div class=\"note\" id=\"lens\"></div><canvas id=\"gl\" aria-hidden=\"true\" hidden style=\"position:absolute;pointer-events:none\"></canvas><canvas id=\"view\" aria-label=\"Rotatable solid model\"></canvas><small id=\"hint\">Drag to orbit · Scroll to zoom · Double-click to reset</small></div>\n<div class=\"stats\"><div><small>ENVELOPE · IN</small><b id=\"size\"></b></div><div><small>AREA · IN²</small><b id=\"area\"></b></div><div><small>VOLUME · IN³</small><b id=\"volume\"></b></div></div></section>\n<section class=\"box panel right\">\n<div class=\"row\" id=\"pages\"><button class=\"sel\" id=\"talk\">Review</button><button id=\"editDims\">Dimensions</button></div>\n<div id=\"review\">\n<div class=\"row\"><small id=\"revLabel\"></small><button id=\"voice\" aria-pressed=\"false\">Voice</button><div id=\"model\" role=\"radiogroup\" aria-label=\"Reviewer\"><button data-m=\"local\" class=\"sel\" role=\"radio\" aria-checked=\"true\">STRATA</button><button data-m=\"claude\" role=\"radio\" aria-checked=\"false\">CLAUDE</button><button data-m=\"gpt\" role=\"radio\" aria-checked=\"false\">GPT</button></div></div>\n<div class=\"row\"><label for=\"focus\">Focus</label><select id=\"focus\"></select></div>\n<div id=\"thread\" role=\"log\" aria-live=\"polite\"></div>\n<div id=\"chatStatus\" role=\"status\"></div>\n<div class=\"composer\"><textarea id=\"question\" rows=\"2\" maxlength=\"3000\" aria-label=\"Review question\" placeholder=\"Ask or direct a change…\"></textarea><button class=\"prime\" id=\"send\">Send</button></div></div>\n<div id=\"dimensions\" hidden><div class=\"row\"><h2 id=\"params\">Fit dimensions</h2><small>in</small></div>\n<div id=\"clip\"><label class=\"row\">Upright OD<input type=\"number\" id=\"pipe\" value=\"0.9960630\" min=\"0.85\" max=\"1.25\" step=\"any\"></label><label class=\"row\">Probe barrel OD<input type=\"number\" id=\"probe\" value=\"0.2362205\" min=\"0.1968504\" max=\"0.3000\" step=\"any\"></label><label class=\"row\">Probe centers<input type=\"number\" id=\"span\" value=\"1.000\" min=\"0.625\" max=\"1.750\" step=\"any\"></label></div>\n<label class=\"row\">Extrusion height<input type=\"number\" id=\"height\" value=\"0.4724409\" min=\"0.001\" max=\"39.3700787\" step=\"any\"></label>\n<div id=\"adj\"><details><summary>Jaw fit and spacing</summary>\n<label class=\"row\">Upright bore adjustment<input type=\"number\" id=\"pa\" value=\"-0.0039370\" min=\"-0.0236220\" max=\"0.0314961\" step=\"any\"></label>\n<label class=\"row\">Barrel bore adjustment<input type=\"number\" id=\"ba\" value=\"0.0000000\" min=\"-0.0236220\" max=\"0.0314961\" step=\"any\"></label>\n<label class=\"row\">Barrel center from rail<input type=\"number\" id=\"reach\" value=\"0.375\" min=\"0.26\" max=\"0.7\" step=\"any\"></label>\n<label class=\"row\">Probe opening (%)<input type=\"number\" id=\"mouth\" value=\"94\" min=\"86\" max=\"98\" step=\".1\"></label>\n<p>Positive adjustments loosen the bore. A larger opening reduces the flex needed to snap on. Change one setting per test.</p></details>\n<p class=\"val\" id=\"bores\"></p><div class=\"tabs\"><button id=\"test\">Thin fit test</button><button id=\"full\" class=\"sel\">Full rack</button></div></div>\n<button hidden id=\"back\">Return to rack</button>\n</div><hr><div id=\"fit\"></div>\n<div class=\"export\"><button data-out=\"step\" class=\"prime\">STEP solid</button><button data-out=\"stl\">STL · mm</button><button data-out=\"dxf\">DXF · in</button></div>\n<p id=\"msg\" role=\"alert\"></p><p id=\"advice\">CAD uses inches. STL uses millimeters for slicing. Print the thin PETG test flat at 100% scale.</p>\n</section></div>\n<details class=\"box panel\"><summary>DXF import limits and workflow</summary><p>Open one simple, closed, zero-elevation LWPOLYLINE with straight segments or circular bulges, in an ASCII DXF marked as inches or millimeters. Use model space, zero width and world XY. No holes, blocks, text, title borders or other entities. The contour must be free of crossings. Curves are sampled for the viewer and STL. STEP and DXF retain circular arcs. Inspect any imported design before fabrication.</p><p>Export the rack profile to DXF, edit it in your CAD system and bring it back here for extrusion. CAD exports use inches. The DXF carries the outline only, so set extrusion height separately. Each saved revision has its own review history in Printer Projects. Exports are local downloads.</p></details>\n<footer><span>HEPHAESTUS / PRINTER PROJECTS</span><span>MODEL ONLY · NO HARDWARE COMMANDS</span></footer></main>";
 const fields=['pipe','probe','span','height','pa','ba','reach','mouth'];
 let current=null,clean='',busy=false,entries=[];
 const api='/api/biggy/printer/models';
 // 2026-12-17 (Rick 05:08 CST): Start a project panel, with a folder of starting files imported for discussion.
 root.querySelector('style').insertAdjacentText('beforeend',`
#start{margin:10px 0 14px;border-color:#4eafa0}#start h2{color:#84f7da}#start label.row{justify-content:flex-start}#start label.row>span{min-width:170px;color:#c9dbe9}
#start input:not([type=file]),#start select{max-width:none;padding:8px;background:#0a151f;border:1px solid #39546a;border-radius:5px;color:white;font:14px system-ui}
#pName{width:min(420px,60vw)}#pPurpose{max-width:640px}#pW,#pD{width:113px}#pMsg{color:#ffcf77;font-size:13px}#pMsg:empty{display:none}
main.starting .grid,main.starting #sub,main.starting .row:has(> #title),main.starting #filesBox,main.starting details.box{display:none!important}
#filesBox{margin:2px 0 8px;justify-content:flex-start}#filesList{max-width:100%;overflow-wrap:anywhere}`);
 root.querySelector('#shape').insertAdjacentHTML('beforebegin',`<div id="start" hidden class="box panel"><h2>Start a project</h2>
<label class="row"><span>Project name</span><input id="pName" maxlength="60" placeholder="Letters, numbers, dash, underscore or spaces"></label>
<label class="row"><span>Purpose or requirement</span><textarea id="pPurpose" rows="3" maxlength="2000" placeholder="What is it for? What must it fit, hold or survive?"></textarea></label>
<label class="row"><span>Material</span><select id="pMat"><option>PETG</option><option>PLA</option><option>TPU</option><option>Other</option></select></label>
<div class="row" style="justify-content:flex-start"><span style="min-width:170px;color:#c9dbe9">Starting files</span><label class="load" for="pDir">Choose folder…</label><input hidden type="file" id="pDir" webkitdirectory multiple><small id="pDirNote">Optional. Every file in the folder is imported for discussion.</small></div>
<label class="row"><span>Start from</span><select id="pStart"><option value="profile">Rectangle or circle profile</option><option value="dxf">DXF from the starting files</option><option value="stl">STL from the starting files</option><option value="rack">Four-probe rack template</option></select></label>
<div class="row" id="pProf" style="justify-content:flex-start"><span style="min-width:170px"></span><select id="pKind" aria-label="Profile shape"><option>Rectangle</option><option>Circle</option></select> <label><span id="pWl">Width</span> (in) <input type="number" min=".01" max="8.66" step="any" id="pW" value="2"></label> <label id="pDl">Depth (in) <input type="number" min=".01" max="8.66" step="any" id="pD" value="1"></label></div>
<label class="row" id="pDxfRow" hidden><span>DXF</span><select id="pDxf" aria-label="DXF to start from"></select></label>
<div class="row" id="pStlRow" hidden style="justify-content:flex-start"><span style="min-width:170px;color:#c9dbe9">STL</span><select id="pStl" aria-label="STL to start from"></select> <small id="pStlSize"></small></div>
<p id="pStlNote" hidden style="max-width:780px">This tool edits flat profiles extruded straight up. An STL start becomes its outline at half height, extruded to its full height: exact for straight-sided parts, an approximation for anything else. If no clean outline comes out, the project is still created with a placeholder box the STL's size, marked as not derived. The original STL always stays in the project's starting files for reference and for the reviewers. STLs import in their native millimetres; convert units in the project after it is created.</p>
<div class="row" style="justify-content:flex-start"><button class="prime" id="pCreate">Create project</button><button id="pCancel">Cancel</button></div>
<p id="pMsg" role="alert"></p></div>`);
 root.querySelector('#height').closest('label').insertAdjacentHTML('afterend',`<div id="conv" hidden><div class="row" style="justify-content:flex-start;gap:6px"><small>CONVERT UNITS</small><button id="toMm" title="The file was drawn in inches: multiply every size by 25.4">in → mm  (× 25.4)</button><button id="toIn" title="The file was drawn in millimetres but read as inches: divide every size by 25.4">mm → in  (÷ 25.4)</button></div></div>`);
 root.querySelector('#sub').insertAdjacentHTML('afterend',`<div id="filesBox" class="row" hidden><small id="filesList"></small><label class="load" for="addDir">Add starting files…</label><input hidden type="file" id="addDir" webkitdirectory multiple></div>`);

'use strict';
const $=s=>root.getElementById(s),pi=Math.PI,tau=2*pi,cos=Math.cos,sin=Math.sin,add=(a,b)=>[a[0]+b[0],a[1]+b[1]],polar=(c,r,t)=>add(c,[r*cos(t),r*sin(t)]),cross=(a,b,c)=>(b[0]-a[0])*(c[1]-a[1])-(b[1]-a[1])*(c[0]-a[0]),fmt=n=>Number(n.toFixed(9)).toString(),fix=(n,k=2)=>n.toFixed(k);
function val(k){let x=$(k);if(!x.value||!x.validity.valid)throw Error('Check '+x.parentNode.textContent.trim()+' ('+x.min+' to '+x.max+').');return k==='mouth'?+x.value:Math.round(+x.value*25.4*100000)/100000}
let m,custom=null,mode='iso',rot=-.24,el=1.02,zoom=1,mesh=null;
// 2026-12-14 (Rick 10:06): design reviewer toggle STRATA / CLAUDE / GPT. 'local' is Strata (gateway td-heavy).
const REVIEWERS={local:'STRATA',claude:'CLAUDE',gpt:'GPT'},reviewerName=k=>REVIEWERS[k]||String(k||'').toUpperCase();
(()=>{const box=$('model'),buttons=()=>box.querySelectorAll('button[data-m]');
 Object.defineProperty(box,'value',{get:()=>box.querySelector('button.sel')?.dataset.m||'local',
  set:v=>buttons().forEach(b=>{const on=b.dataset.m===v;b.classList.toggle('sel',on);b.setAttribute('aria-checked',String(on))})});
 Object.defineProperty(box,'disabled',{get:()=>buttons()[0].disabled,set:v=>buttons().forEach(b=>b.disabled=!!v)});
 box.addEventListener('click',e=>{const b=e.target.closest('button[data-m]');if(!b||b.disabled||b.dataset.m===box.value)return;box.value=b.dataset.m;box.onchange?.()});})();
function makeClip(){
 const D=val('pipe')+val('pa'),d=val('probe')+val('ba'),pitch=val('span'),open=val('mouth')/100;
 const a=D/2,b=d/2,w=2.4,v=1.2,front=-(a+w+2.54+5.08),back=front+5.08,reach=val('reach'),half=pitch*1.5+6.35;
 const pts=[], marks=[[0,0,D,'POST']],corner=Math.SQRT2-1;
 function line(x,y,k=0){pts.push([x,y,k])}
 function jaw(x,y,r,t,off,neck,ratio){
  let R=r+t,M=r+t/2,ang=Math.asin((r*ratio+t/2)/M),alpha=Math.asin(neck/R),c=[x,y];
  function arc(center,radius,start,end){
   let count=Math.ceil(Math.abs(end-start)/(pi/2+1e-8)),u=(end-start)/count;
   for(let i=0;i<count;i++)pts.push([...polar(center,radius,start+i*u),Math.tan(u/4)]);
  }
  arc(c,R,off+pi-alpha,off+ang);
  arc(polar(c,M,off+ang),t/2,off+ang,off+ang-pi);
  arc(c,r,off+ang,off+tau-ang);
  arc(polar(c,M,off-ang),t/2,off+pi-ang,off-ang);
  arc(c,R,off-ang,off-pi+alpha);
  pts.push([...polar(c,R,off-pi+alpha),0]);
 }
 const n=6.35,f=2.0,c=1.9;
 jaw(0,0,a,w,pi/2,n,.92);
 line(n,back+f,corner); line(n+f,back);
 line(half-c,back,-corner); line(half,back-c);
 line(half,front+c,-corner);line(half-c,front);
 const k=(b+v)*.66,F=1.05;
 if(k+F>6.35-c-.1||reach<=b+v+F)throw Error('Increase the reach or decrease the probe diameter.');
 for(let i=3;i>=0;i--){
  const x=(i-1.5)*pitch;
  line(x+k+F,front,corner);line(x+k,front-F);
  jaw(x,front-reach,b,v,-pi/2,k,open);
  line(x-k,front-F,corner);line(x-k-F,front);
  marks.push([x,front-reach,d,'CH '+(1+i)])
 }
 line(-half+c,front,-corner);line(-half,front+c);
 line(-half,back-c,-corner);line(-half+c,back);
 line(-n-f,back,corner);line(-n,back+f);
 $('bores').textContent='Post Ø '+fix(D/25.4,4)+'   /   4 × Ø '+fix(d/25.4,4)+' in';
 return {pts,marks};
}

function rev(p){return p.map((_,i)=>{let k=p.length-1-i;return [p[k][0],p[k][1],-p[(k+p.length-1)%p.length][2]]})}
function geom(src,h){
 let {pts,marks}=src,edges=[],poly=[],area=0,ext=[];
 pts.forEach((a,i)=>{
 let b=pts[(i+1)%pts.length],q=a[2],dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
 if(!(len>1e-5))throw Error('Remove duplicate vertices.');
 let e={a,b,q},theta=4*Math.atan(q);
 area+=cross(pts[0],a,b)/2;ext.push(a);
 if(Math.abs(q)>1e-9){
 let k=(1-q*q)/(4*q),c=[(a[0]+b[0])/2-dy*k,(a[1]+b[1])/2+dx*k],r=len*(1+q*q)/(4*Math.abs(q)),t=Math.atan2(a[1]-c[1],a[0]-c[0]);
 Object.assign(e,{c,r,t,theta});area+=r*r*(theta-sin(theta))/2;
 let n=Math.max(3,Math.ceil(Math.abs(theta)/Math.min(.063,Math.sqrt(.08/r))));
 if(n>1500)throw Error('Arc exceeds preview limit.');
 for(let j=0;j<n;j++)poly.push(j?polar(c,r,t+theta*j/n):a.slice(0,2));
 for(let j=0;j<4;j++){let u=j*pi/2;if(((u-t)*Math.sign(q)+tau*2)%tau<Math.abs(theta))ext.push(polar(c,r,u))}
 }else poly.push(a.slice(0,2));edges.push(e)
 });
 if(Math.abs(area)<1e-5||poly.length>2200)throw Error('Empty or overly dense profile.');
 if(area<0)return geom({pts:rev(pts),marks},h);
 let X=ext.map(p=>p[0]),Y=ext.map(p=>p[1]),x=Math.min(...X),y=Math.min(...Y),W=Math.max(...X)-x,H=Math.max(...Y)-y;
 if(!Number.isFinite(W+H+area)||Math.max(W,H)>1e5)throw Error('Check profile extents.');
 let p=poly.map(a=>[a[0]-x,a[1]-y]),tri=ears(p);
 return {pts,marks,edges,poly,p,area,x,y,W,H,h,tri};
}
function ears(p){
 const n=p.length,idx=p.map((_,i)=>i),out=[];
 for(let i=0;i<n;i++)for(let j=i+2;j<n;j++){
 if(!i&&j===n-1)continue;
 let a=p[i],b=p[(i+1)%n],c=p[j],d=p[(j+1)%n];
 if(Math.max(a[0],b[0])<Math.min(c[0],d[0])||Math.max(c[0],d[0])<Math.min(a[0],b[0])||Math.max(a[1],b[1])<Math.min(c[1],d[1])||Math.max(c[1],d[1])<Math.min(a[1],b[1]))continue;
 if(cross(a,b,c)*cross(a,b,d)<=0&&cross(c,d,a)*cross(c,d,b)<=0)throw Error('Profile crosses or touches itself.');
 }
 while(idx.length>3){let ok=false;
 for(let j=0;j<idx.length;j++){
 let a=idx[(j+idx.length-1)%idx.length],b=idx[j],c=idx[(j+1)%idx.length];
 if(cross(p[a],p[b],p[c])<1e-9)continue;
 if(idx.some(k=>k!==a&&k!==b&&k!==c&&cross(p[a],p[b],p[k])>=-1e-10&&cross(p[b],p[c],p[k])>=-1e-10&&cross(p[c],p[a],p[k])>=-1e-10))continue;
 out.push([a,b,c]);idx.splice(j,1);ok=true;break;}
 if(!ok)throw Error('Check contour continuity.');
 }
 if(cross(...idx.map(i=>p[i]))<1e-9)throw Error('Degenerate contour.');out.push(idx);return out;
}

function dxf(m){
 let v=['0','SECTION',2,'HEADER',9,'$ACADVER',1,'AC1015',9,'$INSUNITS',70,1,0,'ENDSEC',0,'SECTION',2,'ENTITIES',0,'LWPOLYLINE',5,'100',100,'AcDbEntity',8,'0',100,'AcDbPolyline',90,m.pts.length,70,1];
 for(let [x,y,b] of m.pts)v.push(10,fmt(x/25.4),20,fmt(y/25.4),42,fmt(b));
 return [...v,0,'ENDSEC',0,'EOF',''].join('\r\n')
}
function parse(s){
 let l=s.replace(/^\uFEFF/,'').trim().split(/\r?\n/).map(x=>x.trim()),ok=false,scope=false,items=[],p=[],closed=false,n;
 for(let i=0;i<l.length;i+=2){let k=+l[i],v=l[i+1];
 if(k===9&&v==='$INSUNITS')ok=+l[i+2]===70&&({1:25.4,4:1})[+l[i+3]];
 if(k===2&&v==='ENTITIES'&&l[i-1]==='SECTION'){scope=true;continue}
 if(!scope)continue;
 if(k===0&&v==='ENDSEC')break;
 if(k===0){if(v!=='LWPOLYLINE'||items.length)throw Error('Use one closed LWPOLYLINE only.');items.push(v)}
 if(k===70)closed=(+v&1)>0;
 if(k===90)n=+v;
 if([30,38,39,40,41,43,67,210,220].includes(k)&&+v!==0||k===230&&+v!==1)throw Error('Use a zero-width world XY profile at Z=0.');
 if(k===10)p.push([+v,NaN,0]);
 if(k===20||k===42)p[p.length-1][k===20?1:2]=+v;
 }
 if(!ok||!closed||p.length!==n||n>700||n<2||!p.flat().every(x=>Number.isFinite(x)&&Math.abs(x)<1e8))throw Error('Expected a closed inch or metric DXF profile with 2 to 700 vertices.');
 return {pts:p.map(([x,y,b])=>[x*ok,y*ok,b])}
}
function stl(m){
 let n=m.p.length,faces=[],xyz=[0,m.h].flatMap(z=>m.p.map(a=>[...a,z]));
 for(let [a,b,c] of m.tri)faces.push([c,b,a],[a+n,b+n,c+n]);
 m.p.forEach((p,i)=>{let j=(i+1)%n;faces.push([i,j,j+n],[i,j+n,i+n])});
 let out=new DataView(new ArrayBuffer(84+50*faces.length));out.setUint32(80,faces.length,true);
 faces.forEach((f,k)=>{
 let [a,b,c]=f.map(i=>xyz[i]),u=b.map((x,j)=>x-a[j]),v=c.map((x,j)=>x-a[j]),N=u.map((_,i)=>u[(i+1)%3]*v[(i+2)%3]-u[(i+2)%3]*v[(i+1)%3]);
 [...N.map(x=>x/Math.hypot(...N)),...a,...b,...c].forEach((x,j)=>out.setFloat32(84+50*k+4*j,x,true));
 });return out.buffer
}

function step(base){
 const inch=v=>v/25.4,p=a=>[inch(a[0]),inch(a[1])],m={pts:base.pts.map(p),h:inch(base.h),edges:base.edges.map(e=>({...e,a:p(e.a),b:p(e.b),c:e.c&&p(e.c),r:inch(e.r)}))};
 let L=[],f=x=>{let t=x.toFixed(10);return t.replace(/0+$/,'')},id=s=>{L.push('#'+(L.length+1)+'='+s+';');return '#'+L.length},list=a=>'('+a.join(',')+')',nums=a=>list(a.map(f)),
 pt=a=>id("CARTESIAN_POINT('',"+nums(a)+")"),dir=a=>id("DIRECTION('',"+nums(a)+")"),z=dir([0,0,1]),X=dir([1,0,0]),axis=(p,n=z,x=X)=>id("AXIS2_PLACEMENT_3D('',"+[p,n,x]+")"),world=axis(pt([0,0,0])),
 ctx=id("APPLICATION_CONTEXT('automotive design')"),protocol=id("APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,"+ctx+")"),
 pc=id("PRODUCT_CONTEXT('',"+ctx+",'mechanical')"),prod=id("PRODUCT('PrinterPart','Profile extrusion','',("+pc+"))"),form=id("PRODUCT_DEFINITION_FORMATION('C','',"+prod+")"),pdc=id("PRODUCT_DEFINITION_CONTEXT('part definition',"+ctx+",'design')"),pd=id("PRODUCT_DEFINITION('design','',"+form+","+pdc+")"),shape=id("PRODUCT_DEFINITION_SHAPE('','',"+pd+")"),
 si=id("(LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.))"),dim=id("DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.)"),factor=id("LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),"+si+")"),mm=id("(CONVERSION_BASED_UNIT('INCH',"+factor+") LENGTH_UNIT() NAMED_UNIT("+dim+"))"),rad=id("(NAMED_UNIT(*) PLANE_ANGLE_UNIT() SI_UNIT($,.RADIAN.))"),sr=id("(NAMED_UNIT(*) SI_UNIT($,.STERADIAN.) SOLID_ANGLE_UNIT())"),tol=id("UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-8),"+mm+",'distance_accuracy_value','')"),context=id("(GEOMETRIC_REPRESENTATION_CONTEXT(3) GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT(("+tol+")) GLOBAL_UNIT_ASSIGNED_CONTEXT(("+[mm,rad,sr]+")) REPRESENTATION_CONTEXT('','3D'))"),
 flag=b=>b?'.T.':'.F.',edge=(a,b,g,fl=true)=>id("EDGE_CURVE('',"+[a,b,g,flag(fl)]+")"),oe=(e,b=true)=>id("ORIENTED_EDGE('',*,*,"+e+","+flag(b)+")"),line=(p,d)=>id("LINE('',"+p+","+id("VECTOR('',"+d+",1.)")+")"),plane=a=>id("PLANE('',"+a+")"),
 face=(arr,surf,sense)=>{let loop=id("EDGE_LOOP('',"+list(arr)+")"),bd=id("FACE_OUTER_BOUND('',"+loop+",.T.)");return id("ADVANCED_FACE('',("+bd+"),"+surf+","+flag(sense)+")")},
 N=m.pts.length,points=[0,m.h].map(h=>m.pts.map(([x,y])=>pt([x,y,h]))),verts=points.map(q=>q.map(p=>id("VERTEX_POINT('',"+p+")"))),
 up=points[0].map((p,i)=>edge(verts[0][i],verts[1][i],line(p,z))),walls=[],bottom=[],top=[];
 m.edges.forEach(({a,b,c,r,q},i)=>{
 let j=(i+1)%N,dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy),tangent=dir([dx/len,dy/len,0]),ar=c?dir([(a[0]-c[0])/r,(a[1]-c[1])/r,0]):null;
 let pair=[0,m.h].map((h,k)=>{let g=c?id("CIRCLE('',"+axis(pt([...c,h]),z,ar)+","+f(r)+")"):line(points[k][i],tangent);return edge(verts[k][i],verts[k][j],g,!c||q>0)});
 let surf=c?id("CYLINDRICAL_SURFACE('',"+axis(pt([...c,0]),z,ar)+","+f(r)+")"):plane(axis(points[0][i],dir([dy/len,-dx/len,0]),tangent));
 walls.push(face([oe(pair[0]),oe(up[j]),oe(pair[1],false),oe(up[i],false)],surf,!c||q>0));
 bottom.unshift(oe(pair[0],false));top.push(oe(pair[1]));
 });
 walls.push(face(bottom,plane(world),false),face(top,plane(axis(pt([0,0,m.h]))),true));
 let shell=id("CLOSED_SHELL('',"+list(walls)+")"),solid=id("MANIFOLD_SOLID_BREP('PrinterPart',"+shell+")"),rep=id("ADVANCED_BREP_SHAPE_REPRESENTATION('',("+world+","+solid+"),"+context+")");id("SHAPE_DEFINITION_REPRESENTATION("+shape+","+rep+")");
 return ["ISO-10303-21;","HEADER;","FILE_DESCRIPTION(('Extruded profile'),'2;1');","FILE_NAME('PrinterPart.step','"+new Date().toISOString().slice(0,19)+"',('Hephaestus'),('Lab'),'Hephaestus CAD','Profile tool','');","FILE_SCHEMA(('AUTOMOTIVE_DESIGN'));","ENDSEC;","DATA;",...L,"ENDSEC;","END-ISO-10303-21;",""].join('\n')
}

const view=$('view'),ctx=view.getContext('2d'),glc=$('gl');let gl=null,glp=null;
function draw(){
 let W=view.clientWidth,H=view.clientHeight,dpr=window.devicePixelRatio||1;view.width=W*dpr;view.height=H*dpr;ctx.scale(dpr,dpr);
 glc.hidden=!mesh;if(mesh)return drawMesh(W,H);if(!m)return;
 const t=mode==='iso'?rot:0,q=mode==='iso'?el:mode==='top'?pi/2:0,ct=cos(t),st=sin(t),sq=sin(q),cq=cos(q);
 function pos([x,y],z){x-=m.W/2;y-=m.H/2;z-=m.h/2;let b=x*st+y*ct;return [x*ct-y*st,-b*sq-z*cq,-b*cq+z*sq]}
 let bounds=m.p.flatMap(p=>[pos(p,0),pos(p,m.h)]),mn=i=>Math.min(...bounds.map(p=>p[i])),mx=i=>Math.max(...bounds.map(p=>p[i])),cx=(mn(0)+mx(0))/2,cy=(mn(1)+mx(1))/2,S=zoom*Math.min((W-70)/(mx(0)-mn(0)),(H-100)/(mx(1)-mn(1)));
 let project=([x,y,z])=>[W/2+(x-cx)*S,H/2+10+(y-cy)*S,z],a=m.p.map(p=>project(pos(p,0))),b=m.p.map(p=>project(pos(p,m.h)));
 function path(P,fill,edge,sw=1){ctx.beginPath();for(let v of P)ctx.lineTo(v[0],v[1]);ctx.closePath();ctx.fillStyle=fill;ctx.fill();ctx.strokeStyle=edge;ctx.lineWidth=sw;ctx.stroke()}
 if(mode!=='top'){
 let sides=[];a.forEach((p,i)=>{let j=(i+1)%a.length,u=a[j],dx=u[0]-p[0],dy=(u[1]-p[1])/Math.max(sq,.00001);
 if(dx<=0)return;let col=34+17*(.6*dx+.8*dy)/Math.max(.001,Math.hypot(dx,dy)),fill='hsl(184 47% '+col+'%)';
 sides.push([p[2]+u[2],[p,u,b[j],b[i]],fill])});
 sides.sort((x,y)=>x[0]-y[0]).forEach(([,p,c])=>path(p,c,c,.95));
 }
 if(mode!=='side'){
 let fill=ctx.createLinearGradient(0,0,W,H);fill.addColorStop(0,'#cdf7df');fill.addColorStop(.5,'#74dfc9');fill.addColorStop(1,'#40b3b8');path(b,fill,'#c6fff2',1.1);
 if(mode==='top'&&m.marks)for(let [x,y,d,name] of m.marks){
 let [u,v]=project(pos([x-m.x,y-m.y],0));if($('focus').value===(name==='POST'?'Upright':name)){ctx.strokeStyle='#ffcd66';ctx.lineWidth=2;ctx.beginPath();ctx.arc(u,v,d*S/2+9,0,tau);ctx.stroke()}ctx.textAlign='center';ctx.fillStyle='#edffff';ctx.font='bold 13px Consolas, monospace';ctx.fillText('Ø'+fix(d/25.4,4),u,v+4);
 ctx.fillStyle=['','#ffdf5c','#ed9acd','#66c9ff','#8ef2bc'][+name.at(-1)]||'#98c4d6';ctx.font='bold 13px Consolas,monospace';if(name!=='POST')ctx.fillText(name,u,H-14);
 }}
}
// The real STL, drawn triangle by triangle (Rick 2026-12-17 06:03 CST). Same orbit, Plan and Front views as the profile.
function drawMesh(W,H){
 const k=mesh.scale,T=mesh.tris,n=mesh.n,lo=mesh.lo,hi=mesh.hi;
 const t=mode==='iso'?rot:0,q=mode==='iso'?el:mode==='top'?pi/2:0,ct=cos(t),st=sin(t),sq=sin(q),cq=cos(q);
 const c0=(lo[0]+hi[0])/2,c1=(lo[1]+hi[1])/2,c2=(lo[2]+hi[2])/2;
 const P=new Float32Array(n*9);let x0=1/0,x1=-1/0,y0=1/0,y1=-1/0;
 for(let i=0;i<n*3;i++){const x=(T[i*3]-c0)*k,y=(T[i*3+1]-c1)*k,z=(T[i*3+2]-c2)*k,b=x*st+y*ct,X=x*ct-y*st,Y=-b*sq-z*cq,Z=-b*cq+z*sq;
   P[i*3]=X;P[i*3+1]=Y;P[i*3+2]=Z;if(X<x0)x0=X;if(X>x1)x1=X;if(Y<y0)y0=Y;if(Y>y1)y1=Y}
 const S=zoom*Math.min((W-70)/Math.max(1e-9,x1-x0),(H-100)/Math.max(1e-9,y1-y0)),cx=(x0+x1)/2,cy=(y0+y1)/2;
 // WebGL with a real depth buffer, so hidden faces are hidden however big the triangles are.
 const D=Math.max(1e-9,...[0,1,2].map(i=>(hi[i]-lo[i])*k))*1.8,pos=new Float32Array(n*9),col=new Float32Array(n*9);
 for(let i=0;i<n;i++){const o=i*9,ax=P[o+3]-P[o],ay=P[o+4]-P[o+1],az=P[o+5]-P[o+2],bx=P[o+6]-P[o],by=P[o+7]-P[o+1],bz=P[o+8]-P[o+2];
   const nx=ay*bz-az*by,ny=az*bx-ax*bz,nz=ax*by-ay*bx,L=Math.hypot(nx,ny,nz)||1,l=.32+.5*Math.abs((-.35*nx-.55*ny+.76*nz)/L);
   for(let v=0;v<3;v++){const j=o+v*3;pos[j]=(P[j]-cx)*S/(W/2);pos[j+1]=-((P[j+1]-cy)*S+10)/(H/2);pos[j+2]=-P[j+2]/D;
     col[j]=.30*l+.05;col[j+1]=.82*l+.05;col[j+2]=.76*l+.05}}
 const dpr=window.devicePixelRatio||1;
 Object.assign(glc.style,{left:view.offsetLeft+'px',top:view.offsetTop+'px',width:W+'px',height:H+'px'});glc.width=W*dpr;glc.height=H*dpr;
 if(!gl){gl=glc.getContext('webgl',{antialias:true,alpha:true,preserveDrawingBuffer:true});
   if(!gl){glc.hidden=true;ctx.fillStyle='#ffd27a';ctx.font='14px system-ui';ctx.fillText('This browser has no WebGL, so the STL cannot be drawn.',20,40);return}
   const sh=(t,src)=>{const x=gl.createShader(t);gl.shaderSource(x,src);gl.compileShader(x);return x};
   glp=gl.createProgram();gl.attachShader(glp,sh(gl.VERTEX_SHADER,'attribute vec3 p;attribute vec3 c;varying vec3 v;void main(){v=c;gl_Position=vec4(p,1.0);}'));
   gl.attachShader(glp,sh(gl.FRAGMENT_SHADER,'precision mediump float;varying vec3 v;void main(){gl_FragColor=vec4(v,1.0);}'));gl.linkProgram(glp);
   glp.bp=gl.createBuffer();glp.bc=gl.createBuffer()}
 gl.viewport(0,0,glc.width,glc.height);gl.clearColor(0,0,0,0);gl.enable(gl.DEPTH_TEST);gl.depthFunc(gl.LEQUAL);gl.clear(gl.COLOR_BUFFER_BIT|gl.DEPTH_BUFFER_BIT);gl.useProgram(glp);
 for(const[buf,data,name]of[[glp.bp,pos,'p'],[glp.bc,col,'c']]){gl.bindBuffer(gl.ARRAY_BUFFER,buf);gl.bufferData(gl.ARRAY_BUFFER,data,gl.DYNAMIC_DRAW);const at=gl.getAttribLocation(glp,name);gl.enableVertexAttribArray(at);gl.vertexAttribPointer(at,3,gl.FLOAT,false,0,0)}
 gl.drawArrays(gl.TRIANGLES,0,n*3);
}
function meshStats(){   // envelope and volume of the shown STL, in mm, after the units choice
 const k=mesh.scale;return {W:(mesh.hi[0]-mesh.lo[0])*k,H:(mesh.hi[1]-mesh.lo[1])*k,h:(mesh.hi[2]-mesh.lo[2])*k,vol:mesh.vol*k**3};
}
function update(){
 dirty();
 $('msg').textContent='';try{m=geom(custom||makeClip(),val('height'));
 $('size').textContent=[m.W,m.H,m.h].map(x=>fix(x/25.4,4)).join(' × ')+'   ('+[m.W,m.H,m.h].map(x=>fix(x,2)).join(' × ')+' mm)';$('area').textContent=fix(m.area/25.4**2,5);$('volume').textContent=fix(m.area*m.h/25.4**3,5);
 $('lens').textContent=m.edges.length+' EDGES   /   '+m.edges.filter(e=>e.c).length+' ARCS   /   Z '+fix(m.h/25.4,5)+' in';
 $('status').textContent=custom?'PROFILE':val('probe')===6&&val('pipe')===25.3?'INCHES  ·  FIT UNTESTED':'CUSTOM DIMENSIONS';
 }catch(e){m=null;$('msg').textContent=e.message;for(let k of ['size','area','volume','lens'])$(k).textContent='—'}
 if(mesh){const g=meshStats();
  $('size').textContent=[g.W,g.H,g.h].map(x=>fix(x/25.4,4)).join(' × ')+'   ('+[g.W,g.H,g.h].map(x=>fix(x,2)).join(' × ')+' mm)';$('area').textContent='—';$('volume').textContent=fix(g.vol/25.4**3,5);
  $('lens').textContent='STL MESH   /   '+mesh.name+'   /   '+mesh.n.toLocaleString()+' TRIANGLES   /   '+(mesh.scale===1?'mm':'inches');$('status').textContent='STL MESH'}
 else if(custom&&current?.brief?.start==='stl'){$('lens').textContent='DERIVED PROFILE · NOT THE PART   /   '+$('lens').textContent;$('status').textContent='DERIVED PROFILE'}
 root.querySelectorAll('[data-out]').forEach(x=>{x.disabled=!m||!!mesh;x.title=mesh?'Exports write the editable profile. Switch the view to it to export.':''});
 for(let k of ['test','full'])$(k).classList.toggle('sel',Math.round(+$('height').value*25.4*1e5)/1e5===(k==='test'?3:12));draw();sync()
}
function change(k){mode=k;zoom=1;rot=-.24;el=1.02;['iso','top','side'].forEach(i=>$(i).classList.toggle('sel',i===k));draw()}
for(let k of ['iso','top','side'])$(k).onclick=()=>change(k);
$('reset').onclick=view.ondblclick=()=>change('iso');const ro=new ResizeObserver(draw); ro.observe(view);
let drag;view.onpointerdown=e=>{view.setPointerCapture(e.pointerId);if(mode!=='iso')change('iso');drag=[e.clientX,e.clientY,rot,el]};
view.onpointermove=e=>{if(!drag)return;rot=drag[2]+(e.clientX-drag[0])*.009;el=Math.min(1.565,Math.max(.025,drag[3]+(e.clientY-drag[1])*.008));draw()};
view.onpointercancel=view.onpointerup=()=>drag=null;view.onwheel=e=>{e.preventDefault();zoom=Math.max(.35,Math.min(4,zoom*Math.exp(-e.deltaY*.001)));draw()};
for(const k of fields)$(k).oninput=()=>{if(mesh)viewProfile();update()};
$('test').onclick=()=>{$('height').value=(3/25.4).toFixed(7);update()};$('full').onclick=()=>{$('height').value=(12/25.4).toFixed(7);update()};
function setCustom(c){custom=c;for(let k of ['clip','adj'])$(k).hidden=!!c;$('back').hidden=!c;$('title').textContent=c?'Profile extrusion':'Four-probe rack';$('params').textContent=c?'Profile settings':'Fit dimensions';
 $('sub').textContent=c?'Single contour in inches. Change the extrusion height to rebuild the solid.':'One right upright. Four independent jaws facing the chair. Pull each probe straight forward.';
 $('advice').textContent=c?'Check the envelope and extrusion height against your drawing.':'CAD uses inches. STL uses millimeters for slicing. Print the thin PETG test flat at 100% scale.';update();change('iso')}
$('back').onclick=()=>newRack();
$('file').onchange=async e=>{let f=e.target.files[0];if(!f)return;try{if(!discard()||busy)return;if(f.size>4e6)throw Error('Use a DXF under 4 MB.');let before=snapshot(),c=parse(await f.text());if(busy||before!==snapshot())return;geom(c,val('height'));endStart();setCustom(c);current=null;$('name').value=f.name.replace(/\.dxf$/i,'').replace(/[^A-Za-z0-9 _-]/g,'').trim().slice(0,60);resetThread();tab(false);dirty()}catch(e){$('msg').textContent='Import failed. '+e.message+' Current part unchanged.'}finally{$('file').value=''}};
root.querySelectorAll('[data-out]').forEach(b=>b.onclick=()=>{if(!m)return;let ext=b.dataset.out,fn={dxf,stl,step}[ext],link=document.createElement('a'),url=URL.createObjectURL(new Blob([fn(m)],{type:'application/octet-stream'}));link.href=url;link.download=($('name').value.trim().replace(/[^\w-]/g,'_')||'part')+(current&&clean===snapshot()?'-r'+current.rev:'-draft')+'-'+(custom?'DXF-part':'PrinterPart-'+$('pipe').value+'-'+$('probe').value)+(custom?'':'-P'+$('span').value)+'-H'+fix(m.h/25.4,5)+'in.'+ext;link.click();setTimeout(()=>URL.revokeObjectURL(url),15000)});

 const defaults=fields.map(k=>$(k).value);
 function snapshot(){
   return JSON.stringify({name:$('name').value.trim(),inches:Object.fromEntries(fields.map(k=>[k,Number($(k).value)])),profile_mm:custom?.pts||null});
 }
 function note(t,bad=false){$('notice').textContent=t;$('notice').classList.toggle('warn',bad)}
 function dirty(){
   sync();if(busy)return;
   note((current?current.name+' / R'+current.rev:'New model')+(snapshot()===clean?'':' · unsaved changes'));
 }
 function discard(){return !busy&&(snapshot()===clean||confirm('Discard unsaved changes to this model?'))&&(!forge?.isDirty()||confirm('Discard the unsaved design in the FORGE editor?'))}
 function lock(state){
   busy=state;
   root.querySelectorAll('input,select,textarea,#model,#load,#new,#newProject,#pCreate,#save,#test,#full,#back,#exit').forEach(el=>el.disabled=state);
   if(waiting)$('exit').disabled=false;
   if(!state)$('load').disabled=!entries.length;
   for(let k of ['sketch','build','dismiss','revert'])$(k).disabled=state;
   sync();
 }
 async function request(suffix='',body,target=api){
   const headers={'Accept':'application/json'};
   if(body){
     headers['Content-Type']='application/json';
     const tok=window.__HERMES_CONFIG__?.csrfToken;
     if(tok)headers['X-Hermes-CSRF-Token']=tok;
   }
   const resp=await fetch(target+suffix,{method:body?'POST':'GET',credentials:'same-origin',cache:'no-store',headers,body:body?JSON.stringify(body):undefined,signal:AbortSignal.timeout(body&&target===endpoint?150000:60000)});
   const data=await resp.json().catch(()=>({error:'Printer storage did not return model data.'}));
   if(!resp.ok||data.error)throw Error(data.error||'Printer storage error '+resp.status);
   return data;
 }
 function versions(){
   let h=entries.find(x=>x.name===$('models').value)?.head||0;
   $('revs').replaceChildren();
   for(let i=h;i>0;i--)$('revs').add(new Option('R'+i,i));
 }
 function list(rows,name){
   entries=rows;
   $('models').replaceChildren(...rows.map(x=>new Option(x.name,x.name)));
   if(rows.some(x=>x.name===name))$('models').value=name;
   versions();
 }
 function opening(name){const m=root.querySelector('main');if(name){m.dataset.opening='Opening '+name+'…';m.classList.add('opening')}else m.classList.remove('opening')}
 async function readModel(){
   opening($('models').value);try{await readModelNow()}finally{opening(null)}
 }
 async function readModelNow(){
   const row=await request('?name='+encodeURIComponent($('models').value)+'&rev='+$('revs').value);
   const old=fields.map(k=>$(k).value);
   try{
     fields.forEach(k=>$(k).value=row.inches[k]);
     const c=row.profile_mm?{pts:row.profile_mm}:null;
     geom(c||makeClip(),val('height'));
     setCustom(c);
   }catch(e){fields.forEach((k,i)=>$(k).value=old[i]);update();throw e}
   current=row;$('name').value=row.name;clean=snapshot();endStart();const shown=showProject(row);await Promise.all([shown,history()]);
   note(row.name+' / R'+row.rev+' · '+row.created.slice(0,10)+' · loaded from Printer Projects');
 }
 async function run(fn){
   if(busy)return;lock(true);
   try{await fn()}catch(e){note(e.message,true)}finally{lock(false)}
 }
 function newRack(){
   if(!discard())return;
   current=null;fields.forEach((k,i)=>$(k).value=defaults[i]);
   endStart();$('name').value='';setCustom(null);clean=snapshot();resetThread();tab(false);note('New rack · name the model or open a DXF.');
   $('name').focus();
 }
 $('new').onclick=newRack;
 $('name').oninput=dirty;

 $('models').onchange=versions;
 $('load').onclick=()=>{if(discard())run(readModel)};
 $('save').onclick=()=>run(async()=>{
   update();
   if(!m)throw Error('Correct the dimensions before saving.');
   const payload=JSON.parse(snapshot());
   if(!/^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$/.test(payload.name))throw Error('Enter a model name using letters, numbers, dash, underscore or spaces.');
   payload.base=payload.name===current?.name?current.rev:0;
   if(current?.brief)payload.brief=current.brief;   // the project's brief stays with every revision
   const row=await request('',payload);
   current=row;clean=snapshot();showProject(row);await history();tab(true);
   list([...entries.filter(x=>x.name!==row.name),{name:row.name,head:row.rev}],row.name);
   note(row.name+' / R'+row.rev+' · saved to Printer Projects');
 });

 let armed=null,previous=null,waiting=false,epoch=0;
 const endpoint='/api/biggy/printer/review';
 const labels={pipe:'Upright OD',probe:'Probe OD',span:'Centers',height:'Height',pa:'Upright adjustment',ba:'Barrel adjustment',reach:'Reach',mouth:'Opening'};
 function synced(){return !!current&&!!m&&snapshot()===clean}
 function tab(talk){
   $('review').hidden=!talk;$('dimensions').hidden=talk;
   $('talk').classList.toggle('sel',talk);$('editDims').classList.toggle('sel',!talk);
   if(!talk)unarm();
   else $('thread').scrollTop=$('thread').scrollHeight;
 }
 $('talk').onclick=()=>tab(true);$('editDims').onclick=()=>tab(false);
 function unarm(){
   if(armed&&window.__biggyCreate3d===armed)window.__biggyCreate3d=previous;
   armed=null;$('voice').setAttribute('aria-pressed','false');$('voice').classList.remove('sel');
 }
 function sync(){
   const ready=synced();
   if(!ready&&armed)unarm();
   $('revert').hidden=!current||snapshot()===clean;
   $('filesBox').hidden=!current;$('conv').hidden=!custom;
   $('revLabel').textContent=current?'DIALOG / R'+current.rev:'DIALOG / DRAFT';
   $('send').disabled=!ready||waiting||busy||!$('question').value.trim();
   $('voice').disabled=!ready||busy||waiting;
   $('question').disabled=!ready||waiting||busy;
   $('thread').querySelectorAll('button').forEach(b=>b.disabled=!ready||waiting||busy);
   $('chatStatus').textContent=waiting?'Waiting for '+reviewerName($('model').value)+'…':!ready?'Save the design to discuss this revision.':armed?'Voice armed · use Biggy push-to-talk':$('model').value==='claude'?'Send shares this model and recent discussion with Claude.':$('model').value==='gpt'?'Send shares this model and recent discussion with GPT.':'Strata review · Enter sends, Shift+Enter adds a line.';
   const g=mesh?meshStats():m,fits=g&&g.W<=220&&g.H<=220&&g.h<=300;
   $('fit').textContent=(mesh?'STL: ':'')+(!g?'Check geometry.':fits?'Within Ender build dimensions · fit untested':'Exceeds Ender build dimensions in this orientation (220 × 220 × 300 mm)');
   $('fit').classList.toggle('warn',!fits);
 }
 function resetThread(){
   ++epoch;unarm();waiting=false;
   $('thread').replaceChildren();$('question').value='';$('model').value='local';
   $('focus').replaceChildren(...(custom?['Profile']:['Entire part','Upright','Rail','CH 1','CH 2','CH 3','CH 4']).map(x=>new Option(x,x)));
   $('shape').hidden=true;sync();
 }
 function display(items){
   const thread=$('thread');thread.replaceChildren();
   function line(tag,txt,cls=''){const e=document.createElement(tag);e.className=cls;e.textContent=txt;thread.append(e);return e}
   if(!items.length){
     line('small','REVIEW THIS REVISION');
     line('p',custom?'Ask about the contour or change the extrusion height.':'Select a feature, then ask about its fit or propose a change.');
     for(const s of (custom?['What is the size of this part?','Set the height to 0.25 in.']:['How much clearance do the jaws have?','Increase spacing to 1.125 in.'])){
       line('button',s,'proposal').onclick=()=>{$('question').value=s;sync();$('question').focus()};
     }
   }
   for(const it of items){
     line('small','YOU  /  '+it.focus+'  ·  '+it.view.toUpperCase(),'byMe');line('p',it.question);
     line('small',reviewerName(it.model)+'  /  '+new Date(it.at).toLocaleTimeString());line('p',it.answer);
     const edits=Object.entries(it.changes);
     if(edits.length&&edits.every(([k,v])=>fields.includes(k)&&Number.isFinite(v)&&(!custom||k==='height'))){
       const b=line('button','Preview change\n'+edits.map(([k,v])=>labels[k]+'   '+current.inches[k]+' → '+v+(k==='mouth'?'%':' in')).join('\n'),'proposal');
       b.onclick=()=>{
         if(!synced()||busy||waiting)return;
         for(const [k,v] of edits)$(k).value=v;
         update();
         if(!m){let reason=$('msg').textContent;revert();note('Cannot preview. '+reason,true);return}
         note('Preview only · save as a revision or revert to R'+current.rev);
       };
     }
   }
   sync();thread.scrollTop=thread.scrollHeight;
 }
 async function history(){
   resetThread();const id=epoch;
   $('thread').textContent='Reading discussion…';
   try{
     const res=await request('?name='+encodeURIComponent(current.name)+'&rev='+current.rev,null,endpoint);
     if(epoch===id)display(res.items);
   }catch(e){if(epoch===id)$('thread').textContent=e.message}
 }
 function revert(){
   if(!current||busy||waiting)return;
   for(const k of fields)$(k).value=current.inches[k];
   $('name').value=current.name;
   if(current.profile_mm&&JSON.stringify(custom?.pts)!==JSON.stringify(current.profile_mm)){setCustom({pts:current.profile_mm});if(current.brief)showProject(current)}
   else update();
 }
 $('revert').onclick=revert;
 async function send(){
   const question=$('question').value.trim();
   if(!question||!synced()||waiting||busy)return;
   const id=epoch;
   const body={name:current.name,rev:current.rev,model:$('model').value,focus:$('focus').value,view:mode,question,
     envelope:(mesh?(g=>[g.W,g.H,g.h])(meshStats()):[m.W,m.H,m.h]).map(v=>v/25.4),volume:mesh?meshStats().vol/25.4**3:m.area*m.h/25.4**3};
   waiting=true;lock(true);
   let problem='';
   try{
     const res=await request('',body,endpoint);
     if(epoch===id){$('question').value='';display(res.items)}
   }catch(e){problem=e.message}
   finally{if(epoch===id){waiting=false;lock(false);if(problem)$('chatStatus').textContent=problem;$('question').focus()}}
 }
 $('send').onclick=send;$('question').oninput=sync;
 $('question').onkeydown=e=>{if(e.key==='Enter'&&!e.shiftKey&&!e.isComposing){e.preventDefault();send()}};
 $('focus').onchange=()=>{if(!custom&&$('focus').value!=='Entire part')change('top');else draw()};
 $('model').onchange=()=>{unarm();sync()};
 $('voice').onclick=()=>{
   if(armed){unarm();sync();return}
   previous=window.__biggyCreate3d;
   if(previous?.armed?.()){$('chatStatus').textContent='Disarm the other review first.';return}
   armed={armed:()=>dialog.open&&!document.hidden&&!$('review').hidden&&synced()&&!busy&&!$('review').hidden,
     say:text=>{
       if(!armed?.armed()||!text?.trim()||$('question').value.trim())return {ok:false,detail:'Review unavailable or question already entered.'};
       $('question').value=text.slice(0,3000);sync();send();return {ok:true,detail:'Sent for model review.'};
     }};
   window.__biggyCreate3d=armed;$('voice').classList.add('sel');$('voice').setAttribute('aria-pressed','true');sync();
 };
 $('sketch').onclick=()=>{endStart();$('shape').hidden=false};
 $('dismiss').onclick=()=>{$('shape').hidden=true};
 $('kind').onchange=()=>{const circle=$('kind').value==='Circle';$('wy').hidden=circle;$('wx').textContent=circle?'Diameter':'Width'};
 $('build').onclick=()=>{
   if(!discard())return;
   try{
     const w=val('sx'),circle=$('kind').value==='Circle',d=circle?w:val('sy'),k=Math.SQRT2-1;
     const c={pts:circle?[[w/2,0,k],[w,w/2,k],[w/2,w,k],[0,w/2,k]]:[[0,0,0],[w,0,0],[w,d,0],[0,d,0]]};
     geom(c,val('height'));current=null;$('name').value='';setCustom(c);resetThread();tab(false);dirty();$('name').focus();
   }catch(e){note(e.message,true)}
 };
 // ---------- STL start (Rick 2026-12-17 05:33 CST): the mid-height cross-section, extruded to the STL's height ----------
 // Reads an STL and tries to turn it into an editable extrusion. Only an unreadable file throws: a part that
 // cannot be profiled still comes back (pts:null, why) so the project is created anyway (Rick 2026-12-17 05:40 CST).
 function fromSTL(buf){
   if(buf.byteLength>25e6)throw Error('Use an STL under 25 MB.');
   const dv=new DataView(buf);let T=[];
   const n=buf.byteLength>=84?dv.getUint32(80,true):-1;
   if(n>=0&&buf.byteLength===84+50*n){for(let i=0;i<n;i++){const o=84+50*i+12,t=[];for(let k=0;k<9;k++)t.push(dv.getFloat32(o+4*k,true));T.push(t)}}
   else{const v=[...new TextDecoder().decode(buf).matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)].map(m=>[+m[1],+m[2],+m[3]]);
     for(let i=0;i+2<v.length;i+=3)T.push([...v[i],...v[i+1],...v[i+2]])}
   if(!T.length)throw Error('No triangles found.');
   if(T.some(t=>t.some(x=>!Number.isFinite(x))))throw Error('The file has bad numbers.');
   let lo=[1/0,1/0,1/0],hi=[-1/0,-1/0,-1/0];
   for(const t of T)for(let k=0;k<9;k++){const a=k%3;lo[a]=Math.min(lo[a],t[k]);hi[a]=Math.max(hi[a],t[k])}
   // STL carries no units; it is imported in its native numbers, read as millimetres (the STL convention).
   // Units are converted in the active project after it is created (Rick 2026-12-17 05:52 CST).
   let vol=0;for(const t of T)vol+=(t[0]*(t[4]*t[8]-t[5]*t[7])-t[1]*(t[3]*t[8]-t[5]*t[6])+t[2]*(t[3]*t[7]-t[4]*t[6]))/6;
   const W=hi[0]-lo[0],D=hi[1]-lo[1],h=hi[2]-lo[2],ins=v=>fix(v/25.4,3);
   const base={h,W,D,fits:W<=220&&D<=220&&h<=300,
     native:fix(W,2)+' × '+fix(D,2)+' × '+fix(h,2)+' mm  ('+ins(W)+' × '+ins(D)+' × '+ins(h)+' in)  ·  '+T.length+' triangles',
     summary:T.length+' triangles, native '+fix(W,2)+' × '+fix(D,2)+' × '+fix(h,2)+' mm ('+ins(W)+' × '+ins(D)+' × '+ins(h)+' in), volume '+fix(Math.abs(vol),1)+' mm³'};
   const none=why=>Object.assign(base,{pts:null,why});
   if(!(h>0))return none('the STL is flat');
   // slice at mid-height (nudged off any vertex level) into segments, then chain the segments into loops
   let z=lo[2]+h/2;const lv=new Set(T.flatMap(t=>[t[2],t[5],t[8]]));while(lv.has(z))z+=h*1e-6;
   const segs=[];
   for(const t of T){const p=[[t[0],t[1],t[2]],[t[3],t[4],t[5]],[t[6],t[7],t[8]]],cut=[];
     for(let i=0;i<3;i++){const a=p[i],b=p[(i+1)%3];if((a[2]<z)!==(b[2]<z)){const u=(z-a[2])/(b[2]-a[2]);cut.push([a[0]+u*(b[0]-a[0]),a[1]+u*(b[1]-a[1])])}}
     if(cut.length===2)segs.push(cut)}
   if(!segs.length)return none('nothing to cut at half height');
   const key=q=>Math.round(q[0]*1e4)+','+Math.round(q[1]*1e4),adj=new Map();
   segs.forEach((s,i)=>s.forEach(q=>{const k=key(q);if(!adj.has(k))adj.set(k,[]);adj.get(k).push(i)}));
   const used=new Uint8Array(segs.length),loops=[];
   for(let i=0;i<segs.length;i++){if(used[i])continue;used[i]=1;const loop=[segs[i][0],segs[i][1]];
     for(let guard=0;guard<segs.length;guard++){const end=loop[loop.length-1],nx=(adj.get(key(end))||[]).find(j=>!used[j]);if(nx===undefined)break;used[nx]=1;
       const s=segs[nx],q=key(s[0])===key(end)?s[1]:s[0];if(key(q)===key(loop[0]))break;loop.push(q)}
     if(loop.length>=3)loops.push(loop)}
   const area=P=>P.reduce((s,q,i)=>{const r=P[(i+1)%P.length];return s+q[0]*r[1]-r[0]*q[1]},0)/2;
   loops.sort((a,b)=>Math.abs(area(b))-Math.abs(area(a)));
   let P=loops[0];if(!P||Math.abs(area(P))<1e-3)return none('the half-height cut has no closed outline');
   if(area(P)<0)P=P.slice().reverse();
   const off=(a,b,c)=>{const dx=c[0]-a[0],dy=c[1]-a[1],L=Math.hypot(dx,dy)||1;return Math.abs(dx*(a[1]-b[1])-dy*(a[0]-b[0]))/L};
   for(let tol=.002;;tol*=2){const Q=[];for(let i=0;i<P.length;i++){const a=Q.length?Q[Q.length-1]:P[P.length-1],c=P[(i+1)%P.length];if(off(a,P[i],c)>tol)Q.push(P[i])}
     if(Q.length<=700||tol>2){P=Q;break}}
   if(P.length<3||P.length>700)return none('the outline is too detailed to edit');
   const x0=Math.min(...P.map(q=>q[0])),y0=Math.min(...P.map(q=>q[1])),pts=P.map(q=>[Math.round((q[0]-x0)*1e5)/1e5,Math.round((q[1]-y0)*1e5)/1e5,0]);
   const ratio=Math.abs(vol)/(Math.abs(area(P))*h),holes=loops.length-1,exact=Math.abs(ratio-1)<.02&&!holes;
   return Object.assign(base,{pts,verdict:exact?'STL is a straight extrusion: profile matches it':'APPROXIMATION: the profile is the half-height outline'+(holes?' ('+holes+' other loop'+(holes>1?'s':'')+' dropped)':'')+'; the STL volume is '+Math.round(ratio*100)+'% of the extrusion'});
 }
 // The geometry a new STL project starts with: the derived profile if it builds, else a box the STL's size, marked as not derived.
 function stlGeometry(info){
   const hmm=Math.min(1000,Math.max(.0254,info?.h||12.7));
   if(info?.pts){try{geom({pts:info.pts},hmm);return {c:{pts:info.pts},hmm,verdict:info.verdict}}catch(e){info.why='its outline does not build ('+e.message.replace(/\.$/,'')+')'}}
   const W=Math.max(1,info?.W||50.8),D=Math.max(1,info?.D||25.4);
   return {c:{pts:[[0,0,0],[W,0,0],[W,D,0],[0,D,0]]},hmm,placeholder:true,
     verdict:'PROFILE NOT DERIVED: '+(info?.why||'the STL could not be read')+'. Placeholder box '+(info?.W?'the size of the STL':'2 × 1 in')+'; the STL is kept as a reference'};
 }
 // ---------- Start a project (Rick 2026-12-17 05:08 CST) ----------
 let picked=[];const SAFE=/^[A-Za-z0-9][A-Za-z0-9 ._()+,-]{0,149}$/,FILE_MAX=25e6,FILE_COUNT=80;
 const kb=n=>n<1e6?Math.max(1,Math.round(n/1e3))+' KB':(n/1e6).toFixed(1)+' MB';
 // A file's name inside the project: its path below the chosen folder, flattened and cleaned.
 function fileName(f){
   const parts=(f.webkitRelativePath||f.name).split('/');if(parts.length>1)parts.shift();
   let n=parts.join(' - ').replace(/[^A-Za-z0-9 ._()+,-]/g,'_').replace(/\.\.+/g,'.').replace(/^[^A-Za-z0-9]+/,'').slice(-150);
   return SAFE.test(n)?n:null;
 }
 function pick(list){   // the files of a chosen folder that can be imported, and why the rest cannot
   const keep=[],skipped=[];
   for(const f of list){
     const parts=(f.webkitRelativePath||f.name).split('/');
     if(parts.some(x=>x.startsWith('.')))continue;   // hidden files and folders (.DS_Store, .git)
     const n=fileName(f);
     if(!n)skipped.push(f.name+' (name)');else if(f.size>FILE_MAX)skipped.push(f.name+' (over 25 MB)');else if(!f.size)skipped.push(f.name+' (empty)');
     else if(keep.some(x=>x.name.toLowerCase()===n.toLowerCase()))skipped.push(f.name+' (same name)');else keep.push({file:f,name:n});
   }
   while(keep.length>FILE_COUNT)skipped.push(keep.pop().file.name+' (over 80 files)');
   return {keep,skipped,folder:(list[0]?.webkitRelativePath||'').split('/')[0]};
 }
 async function upload(name,items,say){   // one at a time; the server never overwrites a different file
   const bad=[];let added=0,same=0;
   for(let i=0;i<items.length;i++){
     say('Importing starting files · '+(i+1)+' of '+items.length);
     try{
       const tok=window.__HERMES_CONFIG__?.csrfToken;
       const r=await fetch(api+'?part=files&name='+encodeURIComponent(name)+'&file='+encodeURIComponent(items[i].name),{method:'POST',credentials:'same-origin',cache:'no-store',
         headers:{'Content-Type':'application/octet-stream','Accept':'application/json',...(tok?{'X-Hermes-CSRF-Token':tok}:{})},body:items[i].file,signal:AbortSignal.timeout(120000)});
       const d=await r.json().catch(()=>({error:'No answer'}));
       if(!r.ok||d.error)bad.push(items[i].name+': '+(d.error||r.status));else d.status==='same'?same++:added++;
     }catch(e){bad.push(items[i].name+': '+(e.name==='TimeoutError'?'timed out':'not sent'))}
   }
   return {added,same,bad};
 }
 async function listFiles(retry){
   if(!current)return;const name=current.name;
   try{const d=await request('?part=files&name='+encodeURIComponent(name));if(current?.name!==name)return;
     $('filesList').textContent=d.files.length?'STARTING FILES · '+d.files.length+'  ·  '+d.files.map(f=>f.name+' ('+kb(f.size)+')').join('  ·  '):'STARTING FILES · none';
     viewChoices(d.files.filter(f=>/\.stl$/i.test(f.name)).map(f=>f.name));
   }catch(e){if(current?.name!==name)return;
     if(!retry){$('filesList').textContent='Starting files: the DATA share is slow, trying again…';return listFiles(true)}
     $('filesList').textContent='Starting files unavailable: '+e.message+'. The DATA share did not answer; press Open to try again.'}
 }
 // VULCAN FORGE editor (Rick 2026-12-17 06:10 CST): the default workspace for projects with a brief.
 let forge=null,forgeFor=null,forgeLoading=null,ws=null;
 function subText(row){const b=row?.brief;if(b)$('sub').textContent=b.purpose+'  ·  '+b.material+(b.folder?'  ·  files from '+b.folder:'')+(b.source?'  ·  started from '+(ws==='forge'?String(b.source).split(' · ')[0]:b.source):'')}
 async function workspace(w){
   const stl=current?.brief?.start==='stl';if(stl)w='forge';   // STL projects are edited as meshes; the flat profile tool does not apply
   $('wsProfile').hidden=stl;
   ws=w;subText(current);const on=w==='forge';root.querySelector('main').classList.toggle('forge',on);root.querySelector('main').classList.toggle('full',on);$('forgeHost').hidden=!on;
   $('wsForge').classList.toggle('sel',on);$('wsProfile').classList.toggle('sel',!on);
   if(on&&!$('talk').classList.contains('sel'))tab(true);
   if(!on){draw();return}
   if(!forge){forgeLoading??=import('/static/vulcan-forge.js?v=20261217-forge9').then(mod=>{forge=$('forgeHost').forge=mod.mountForge($('forgeHost'),{project:()=>current?.name||null,brief:()=>current?.brief,page:()=>{root.querySelector('main').classList.remove('full');$('title').scrollIntoView({block:'start'})},close:()=>close()})});
     try{await forgeLoading}catch(e){forgeLoading=null;$('notice').textContent='The FORGE editor did not load: '+e.message;return}}
   if(forgeFor!==(current?.name||null)){forgeFor=current?.name||null;await forge.open()}
 }
 $('wsForge').onclick=()=>workspace('forge');$('wsProfile').onclick=()=>{if(forge?.isDirty()&&!confirm('The FORGE editor has unsaved changes. They stay in the editor until you leave this project. Switch to the profile tool?'))return;workspace('profile')};
 function showProject(row){
   let shown;if(row&&row.name!==forgeFor)shown=workspace(ws==='profile'&&!row.brief?'profile':row.brief?'forge':(ws||'profile'));
   const b=row?.brief;
   if(b){$('title').textContent=row.name;subText(row)}
   $('filesBox').hidden=!row;viewProfile(true);listFiles();return shown;
 }
 // What the 3D view shows: the editable profile, or one of the project's STL starting files as the real mesh.
 const meshCache=new Map();let meshSeq=0;
 function viewChoices(stls){
   const box=$('viewSrc'),keep=mesh?.name,src=current?.brief?.start==='stl'?String(current.brief.source||'').split(' · ')[0]:'';
   box.replaceChildren(new Option(src?'Derived profile (editable, not the part)':'Editable profile','')),stls.forEach(n=>box.add(new Option('STL · '+n,n)));
   box.hidden=!stls.length;$('meshUnit').hidden=!stls.length||!mesh;
   const want=keep&&stls.includes(keep)?keep:stls.includes(src)?src:'';
   if(want){box.value=want;if(want!==keep)showMesh(want)}else if(mesh)viewProfile();
 }
 function viewProfile(drop){mesh=null;++meshSeq;$('viewSrc').value='';$('meshUnit').hidden=true;if(drop){$('viewSrc').replaceChildren();$('viewSrc').hidden=true}update()}
 function parseSTL(buf,name){
   const dv=new DataView(buf),n=buf.byteLength>=84?dv.getUint32(80,true):0;let tris;
   if(n&&84+n*50===buf.byteLength){tris=new Float32Array(n*9);for(let i=0;i<n;i++)for(let j=0;j<9;j++)tris[i*9+j]=dv.getFloat32(84+i*50+12+j*4,true)}
   else{const t=new TextDecoder().decode(buf),v=[...t.matchAll(/vertex\s+(\S+)\s+(\S+)\s+(\S+)/g)].flatMap(x=>[+x[1],+x[2],+x[3]]);
     if(!v.length||v.length%9||v.some(x=>!isFinite(x)))throw Error(name+' is not a readable STL.');tris=Float32Array.from(v)}
   const lo=[1/0,1/0,1/0],hi=[-1/0,-1/0,-1/0];let vol=0;
   for(let i=0;i<tris.length;i+=3)for(let a=0;a<3;a++){const x=tris[i+a];if(x<lo[a])lo[a]=x;if(x>hi[a])hi[a]=x}
   for(let i=0;i<tris.length;i+=9){const[a,b,c,d,e,f,g,h,k]=tris.subarray(i,i+9);vol+=(a*(e*k-f*h)-b*(d*k-f*g)+c*(d*h-e*g))/6}
   if(!isFinite(lo[0])||tris.length/9>2000000)throw Error(name+' has no usable triangles.');
   return {name,tris,n:tris.length/9,lo,hi,vol:Math.abs(vol)};
 }
 async function showMesh(fn){
   const name=current?.name,seq=++meshSeq;if(!name)return;
   $('status').textContent='LOADING STL';
   try{let g=meshCache.get(name+'/'+fn);
     if(!g){const r=await fetch(api+'?part=files&raw=1&name='+encodeURIComponent(name)+'&file='+encodeURIComponent(fn),{credentials:'same-origin'});
       if(!r.ok)throw Error('Could not read '+fn+' ('+r.status+').');g=parseSTL(await r.arrayBuffer(),fn);meshCache.set(name+'/'+fn,g)}
     if(seq!==meshSeq||current?.name!==name)return;
     mesh={...g,scale:+$('meshUnit').value||1};$('meshUnit').hidden=false;$('viewSrc').value=fn;update();
   }catch(e){if(seq===meshSeq){viewProfile();$('fit').textContent=e.message}}
 }
 $('viewSrc').onchange=()=>$('viewSrc').value?showMesh($('viewSrc').value):viewProfile();
 $('meshUnit').onchange=()=>{if(mesh){mesh.scale=+$('meshUnit').value;update()}};
 function endStart(){$('start').hidden=true;root.querySelector('main').classList.remove('starting')}
 function startPanel(first){
   if(!first&&!discard())return;
   $('start').hidden=false;$('shape').hidden=true;root.querySelector('main').classList.add('starting');picked=[];$('pDir').value='';$('pName').value='';$('pPurpose').value='';$('pMsg').textContent='';
   $('pDirNote').textContent='Optional. Every file in the folder is imported for discussion.';startKind();
   $('start').scrollIntoView({block:'nearest'});$('pName').focus();
 }
 function startKind(){
   const dxf=$('pStart').value==='dxf',stl=$('pStart').value==='stl',prof=$('pStart').value==='profile',circle=$('pKind').value==='Circle';
   $('pProf').hidden=!prof;$('pDxfRow').hidden=!dxf;$('pStlRow').hidden=$('pStlNote').hidden=!stl;
   const st=picked.filter(x=>/\.stl$/i.test(x.name));
   const keep=$('pStl').value;
   $('pStl').replaceChildren(...(st.length?st.map(x=>new Option(x.name,x.name)):[new Option('No STL in the chosen folder','')]));
   if(st.some(x=>x.name===keep))$('pStl').value=keep;
   stlSize();$('pDl').hidden=circle;$('pWl').textContent=circle?'Diameter':'Width';
   const dx=picked.filter(x=>/\.dxf$/i.test(x.name));
   $('pDxf').replaceChildren(...(dx.length?dx.map(x=>new Option(x.name,x.name)):[new Option('No DXF in the chosen folder','')]));
 }
 $('newProject').onclick=()=>startPanel();
 $('pCancel').onclick=()=>{$('start').hidden=true;root.querySelector('main').classList.remove('starting');note(current?current.name+' / R'+current.rev:'New model')};
 $('pStart').onchange=$('pKind').onchange=startKind;
 let sizeSeq=0;
 async function stlSize(){   // the picked STL's native size, read in the browser before anything is saved
   const id=++sizeSeq,f=picked.find(x=>x.name===$('pStl').value);$('pStlSize').textContent='';
   if($('pStart').value!=='stl'||!f)return;$('pStlSize').textContent='Reading…';
   try{const i=fromSTL(await f.file.arrayBuffer());if(id===sizeSeq)$('pStlSize').textContent='Native '+i.native+(i.fits?'':'  ·  larger than the Ender bed (220 × 220 × 300 mm)')}
   catch(e){if(id===sizeSeq)$('pStlSize').textContent='Cannot read this STL ('+e.message.replace(/\.$/,'')+'). The project can still be created with a placeholder.'}
 }
 $('pStl').onchange=stlSize;
 // Unit conversion in the active project (Rick 2026-12-17 05:52 CST): scales the profile and height together.
 // The result is an unsaved change; Save revision keeps it as a new revision.
 function convert(k){
   if(!custom||busy||waiting)return;
   const h=val('height')*k,old=$('height').value,oldC=custom,dir=k>1?'in → mm (× 25.4)':'mm → in (÷ 25.4)';
   if(h<.0254-1e-9||h>1000+1e-9){note('Not converted: '+dir+' would make the part '+fix(h,4)+' mm high. The tool takes 0.0254 to 1000 mm.',true);return}
   const pts=custom.pts.map(([x,y,b])=>[Math.round(x*k*1e5)/1e5,Math.round(y*k*1e5)/1e5,b]);
   try{$('height').value=(h/25.4).toFixed(7);geom({pts},val('height'))}
   catch(e){$('height').value=old;note('Not converted: '+dir+'. '+e.message,true);return}
   setCustom({pts});if(current?.brief)showProject(current);
   note('Converted '+dir+' · unsaved: Save revision to keep it, or Revert to saved');
 }
 $('toMm').onclick=()=>convert(25.4);$('toIn').onclick=()=>convert(1/25.4);
 $('pDir').onchange=e=>{
   const r=pick([...e.target.files]);picked=r.keep;picked.folder=r.folder;
   $('pDirNote').textContent=picked.length?r.folder+' · '+picked.length+' file'+(picked.length>1?'s':'')+' to import'+(r.skipped.length?' · skipped '+r.skipped.join(', '):''):'No files to import'+(r.skipped.length?' · skipped '+r.skipped.join(', '):'');
   if($('pStart').value==='profile'){if(picked.some(x=>/\.dxf$/i.test(x.name)))$('pStart').value='dxf';else if(picked.some(x=>/\.stl$/i.test(x.name)))$('pStart').value='stl'}
   startKind();
 };
 $('pCreate').onclick=()=>run(async()=>{
   $('pMsg').textContent='';let stlInfo=null,srcName='';
   const name=$('pName').value.trim(),purpose=$('pPurpose').value.trim(),start=$('pStart').value;
   const fail=t=>{$('pMsg').textContent=t;throw Error(t)};
   if(!/^[A-Za-z0-9][A-Za-z0-9 _-]{0,59}$/.test(name))fail('Enter a project name using letters, numbers, dash, underscore or spaces.');
   if(entries.some(x=>x.name.toLowerCase()===name.toLowerCase()))fail(name+' already exists. Open it from Models, or choose another name.');
   if(!purpose)fail('Say what the project is for. It goes to every reviewer with the design.');
   let c=null;
   if(start==='profile'){const w=val('pW'),circle=$('pKind').value==='Circle',d=circle?w:val('pD'),k=Math.SQRT2-1;
     c={pts:circle?[[w/2,0,k],[w,w/2,k],[w/2,w,k],[0,w/2,k]]:[[0,0,0],[w,0,0],[w,d,0],[0,d,0]]}}
   else if(start==='dxf'){const f=picked.find(x=>x.name===$('pDxf').value);if(!f)fail('Choose a folder with a DXF, or start from a profile.');
     let why='';try{if(f.file.size>4e6)throw Error('it is over 4 MB');c=parse(await f.file.text());geom(c,val('height'))}
     catch(e){why=e.message;c={pts:[[0,0,0],[50.8,0,0],[50.8,25.4,0],[0,25.4,0]]}}
     srcName=f.name;stlInfo={summary:'',verdict:why?'PROFILE NOT DERIVED: the DXF could not be used ('+why.replace(/\.$/,'')+'). Placeholder box 2 × 1 in; the DXF is kept as a reference':'DXF outline imported'}}
   else if(start==='stl'){const f=picked.find(x=>x.name===$('pStl').value);if(!f)fail('Choose a folder with an STL, or start from a profile.');
     let info=null,why='';try{info=fromSTL(await f.file.arrayBuffer())}catch(e){why=e.message}
     const g=stlGeometry(info||{why:'the STL could not be read ('+why.replace(/\.$/,'')+')'});
     c=g.c;stlInfo={summary:info?info.summary:'unreadable',verdict:g.verdict+(info&&!info.fits?' · LARGER THAN THE ENDER BED (220 × 220 × 300 mm)':'')};
     const oldH=$('height').value;$('height').value=(g.hmm/25.4).toFixed(7);
     try{geom(c,val('height'))}catch(e){$('height').value=oldH;fail('The starting shape could not be built. '+e.message)}
     srcName=f.name}
   else fields.forEach((k,i)=>$(k).value=defaults[i]);
   if(start!=='stl')try{geom(c||makeClip(),val('height'))}catch(e){fail(e.message)}
   setCustom(c);$('name').value=name;
   const payload=JSON.parse(snapshot());payload.base=0;payload.brief={purpose,material:$('pMat').value,start,folder:picked.length?picked.folder:''};
   if(stlInfo)payload.brief.source=(srcName+' · '+(stlInfo.summary?stlInfo.summary+' · ':'')+stlInfo.verdict).slice(0,300);
   const row=await request('',payload);
   current=row;clean=snapshot();list([...entries.filter(x=>x.name!==row.name),{name:row.name,head:row.rev}],row.name);
   $('start').hidden=true;root.querySelector('main').classList.remove('starting');showProject(row);
   let msg=row.name+' / R'+row.rev+' · project created'+(stlInfo?' · '+stlInfo.verdict:'');
   if(picked.length){const r=await upload(row.name,picked,note);msg+=' · '+r.added+' starting file'+(r.added===1?'':'s')+' imported'+(r.bad.length?' · not imported: '+r.bad.join('; '):'');listFiles()}
   await history();tab(true);note(msg,false);
 });
 $('addDir').onchange=e=>{
   const items=pick([...e.target.files]).keep;$('addDir').value='';
   if(!current||!items.length)return;const name=current.name;
   run(async()=>{const r=await upload(name,items,note);await listFiles();
     note(r.added+' added'+(r.same?' · '+r.same+' already there':'')+(r.bad.length?' · not imported: '+r.bad.join('; '):''),!!r.bad.length)});
 };
 function close(){if(waiting||discard())leave(current?.name)}
 $('exit').onclick=close;
 dialog.oncancel=e=>{e.preventDefault();close()};
 update();clean=snapshot();resetThread();tab(!!initial);if(initial)opening(initial);   // a project opened from VULCAN shows nothing until its own workspace is ready
 run(async()=>{
   note('Reading Printer Projects.');
   list((await request()).models,initial);
   if(initial){
     if($('models').value!==initial){opening(null);throw Error('Requested model missing. Refresh the project list.')}
     $('revs').value=revision;
     await readModel();
   }else{$('name').value='';clean=snapshot();startPanel(true);note('Start a project, or open a saved one from Models.')}
 });
 return ()=>{++epoch;unarm();ro.disconnect();root.replaceChildren()};
}