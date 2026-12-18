// VULCAN: VulcanPrint inside the Biggy GUI. Loaded on the LAB VULCAN button or Biggy's LAB door (window.BiggyLab).
// Rick 2026-12-14: OctoPrint interface in the GUI (10:06) as VulcanPrint (10:08), GPT's Vulcan Orb graphics (11:10),
// OctoPrint controls absorbed (11:22) in OctoPrint's layout (11:28), styled as the Biggy design side, larger GCode
// Viewer with all renderer options, and a Settings menu of our own (11:55).
// Layout follows VulcanPrint: Connection, State, Files on the left; Temperature, Control, GCode Viewer, Terminal,
// Timelapse tabs on the right. Full page in the shared #biggyFleetDesktop slot; Close returns to Home.
// Every call goes through /api/biggy/printer/vulcan, which holds the key and enforces the machine-control locks.
export function openPrinter(trigger) {
 const dialog=document.createElement('dialog');
 dialog.id='biggyFleetDesktop';dialog.className='biggy-fleet-desktop vulcan';
 dialog.setAttribute('aria-label','VULCAN · VulcanPrint');
 dialog.style.cssText='position:fixed;inset:0;width:100vw;height:100vh;max-width:none;max-height:none;margin:0;padding:0;border:0;border-radius:0;background:#0b1118;color-scheme:dark;overflow:auto;display:block;z-index:140';
 const host=document.createElement('div'),root=host.attachShadow({mode:'open'});
 root.innerHTML=`<style>
*{box-sizing:border-box}:host{display:block;min-height:100vh;background:#0b1118;color:#e8f1f8;font:15px system-ui,sans-serif}
a{color:#7cdecf;cursor:pointer;text-decoration:none}b{font-weight:600}
small,.mono{font:12px/1.6 Consolas,monospace;letter-spacing:.05em;color:#9ab0c4}
header{position:sticky;top:0;z-index:6;display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:10px 1.6vw;background:#0b1118;border-bottom:1px solid #2a3947}
.brand{display:flex;align-items:center;gap:10px;margin-right:auto;font:15px Consolas,monospace;letter-spacing:.14em;color:#72e6cb}.brand img{width:26px;height:26px;border-radius:50%}
.brand span{color:#9ab0c4;letter-spacing:.06em;font-size:12px}
.tag{font:12px/1.6 Consolas,monospace;color:#ffcf77;border:1px solid #715a36;background:#2e261b;padding:3px 10px;border-radius:4px}
button,.btn{font:600 13px system-ui;color:#c9dbe9;background:#192a39;border:1px solid #34495d;padding:8px 13px;border-radius:5px;cursor:pointer;text-align:center}
button:hover,button.sel,button[aria-pressed=true]{background:#1c4043;border-color:#4eafa0;color:#84f7da}button.prime{color:#092923;background:#75e6cb;border-color:#75e6cb}button.danger:hover{background:#3a1e1e;border-color:#ac695c;color:#ffa18d}
button:disabled{opacity:.42;cursor:default}button:disabled:hover{background:#192a39;border-color:#34495d;color:#c9dbe9}
select,input[type=text],input[type=search],input[type=number]{padding:7px 8px;background:#0a151f;border:1px solid #39546a;border-radius:5px;color:#fff;font:14px system-ui}
input[type=number]{font:14px Consolas,monospace}input:disabled,select:disabled{opacity:.55}
.menu{position:relative}.menu>.drop{position:absolute;right:0;top:40px;background:#111c27;border:1px solid #2b3b4a;border-radius:8px;padding:6px;min-width:180px;display:flex;flex-direction:column;gap:4px;z-index:7}
.wrap{display:grid;grid-template-columns:320px minmax(0,1fr);gap:16px;padding:14px 1.6vw;max-width:1680px;margin:0 auto;align-items:stretch}aside{display:flex;flex-direction:column;gap:12px}aside>.box{margin-bottom:0}.grow{flex:1;display:flex;flex-direction:column}.grow>.panel{flex:1;display:flex;flex-direction:column}.grow .files{flex:1 1 0;min-height:120px;max-height:none}main{display:flex;flex-direction:column}main>.pane:not([hidden]){flex:1}
.box{background:#111c27;border:1px solid #2b3b4a;border-radius:10px;overflow:hidden;margin-bottom:12px}
.bar{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:11px 15px;border-bottom:1px solid #273847}.bar h2{margin:0;font-size:15px}.bar a{font-size:13px}
.panel{padding:12px 15px}.panel label{display:block;margin:8px 0 4px;font-size:13px;color:#aabfcf}.panel select,.panel input[type=search]{width:100%}
.chk{display:flex!important;gap:7px;align-items:center;color:#c9dbe9!important}.chk input{margin:0;accent-color:#4eafa0}
.full{width:100%;margin-top:10px}
dl{margin:0}dl>div{display:flex;justify-content:space-between;gap:8px;padding:3px 0;font-size:13px}dt{color:#9ab0c4}dd{margin:0;font:13px Consolas,monospace;color:#87e3d2;text-align:right;overflow-wrap:anywhere}
hr{border:0;border-top:1px solid #293b4c;margin:9px 0}
.progress{height:8px;background:#0a151f;border-radius:4px;overflow:hidden;margin:10px 0}.progress>div{height:100%;width:0;background:#75e6cb;transition:width .6s}
.btns{display:grid;grid-template-columns:1.2fr 1fr 1fr;gap:6px}
.files{max-height:360px;overflow:auto;margin-top:8px}
.file{padding:9px 6px;border-top:1px solid #23344a}.file.sel{background:#14303a}.file b{display:block;font-size:14px;overflow-wrap:anywhere}.file small{display:block}
.file .act{display:flex;gap:5px;margin-top:6px}.file .act button{padding:4px 9px;font-size:12px}
.tabs{display:flex;gap:6px;margin-bottom:12px;flex-wrap:wrap}.tabs button{padding:8px 16px}
.pane{background:#111c27;border:1px solid #2b3b4a;border-radius:10px;padding:16px}
table{width:100%;border-collapse:collapse;margin-top:14px}th,td{border-top:1px solid #273847;padding:9px;text-align:left;font-size:14px}th{color:#9ab0c4;font-weight:500}
.tgt{display:inline-flex;align-items:center;gap:4px}.tgt input{width:82px;text-align:center}.tgt span{color:#9ab0c4}
.chart{background:#000;border-radius:8px;padding:0 0 10px;border:1px solid #1d2b39}.graph{position:relative;margin:0 14px 0 46px;height:clamp(240px,32vh,380px)}.graph svg{width:100%;height:100%;display:block;overflow:visible}
.ytick{position:absolute;right:calc(100% + 6px);transform:translateY(-50%);color:#deebf5;font:11px Consolas,monospace}.xticks{display:flex;justify-content:space-between;margin:6px 14px 0 46px;color:#deebf5;font:11px Consolas,monospace}
.legend{position:absolute;left:8px;top:8px;background:#000c;color:#deebf5;font-size:12px;padding:4px 8px;border-radius:4px;line-height:18px}.legend i{display:inline-block;width:12px;height:9px;margin-right:4px}
.rowf{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-top:12px}
.cam{background:#000;border-radius:8px;overflow:hidden;aspect-ratio:16/9;width:100%;position:relative;border:1px solid #1d2b39}.cam.rot{aspect-ratio:auto;height:clamp(260px,60vh,760px)}.cam img{width:100%;height:100%;object-fit:contain;display:block}.cam small{position:absolute;inset:0;display:grid;place-items:center}
.ctl{display:grid;grid-template-columns:auto auto auto auto minmax(220px,1fr);gap:22px;margin-top:16px;align-items:start}
.grp{display:flex;flex-direction:column;gap:6px}.grp h4{margin:0 0 4px;font-size:13px;color:#9ab0c4;font-weight:500;letter-spacing:.04em}
.pad{display:grid;grid-template-columns:repeat(3,46px);gap:5px}.pad button,.zpad button{height:42px;padding:0}.zpad{display:grid;grid-template-columns:46px;gap:5px}
.steps{display:flex;gap:4px;margin-top:6px}.steps button{padding:4px 9px}
.rate{display:flex;gap:8px;align-items:center}.rate input[type=range]{flex:1;accent-color:#4eafa0}.rate b{font:13px Consolas,monospace;color:#87e3d2;min-width:44px}
.gc{display:grid;grid-template-columns:minmax(0,1fr) 290px;gap:16px;align-items:start}
.bedwrap{background:#000;border-radius:8px;border:1px solid #1d2b39;overflow:hidden}canvas{display:block;width:100%;height:min(72vh,calc(100vw - 760px));min-height:420px;max-height:900px}
.opts{display:flex;flex-direction:column;gap:9px}.opts .chk{font-size:13px}.orbbox{display:flex;justify-content:center;background:#000;border-radius:8px;padding:12px;border:1px solid #1d2b39}
.layernav{display:flex;gap:6px;align-items:center}.layernav input{flex:1;accent-color:#4eafa0}
.term{height:min(60vh,560px);overflow:auto;background:#0a151f;border:1px solid #273847;border-radius:8px;padding:8px 10px;font:12px/16px Menlo,Consolas,monospace;white-space:pre-wrap;color:#c9dbe9}
.send{display:flex;gap:6px;margin-top:8px}.send input{flex:1;font:13px Menlo,monospace}
#feedback{font:13px/1.6 monospace;color:#88dbcc;min-height:21px;margin:8px 2px 0}#feedback.err{color:#ffcf77}
/* Settings (ours) */
.modal{position:fixed;inset:0;z-index:20;background:#0009;display:grid;place-items:center}.sheet{width:min(860px,94vw);max-height:88vh;overflow:auto;background:#111c27;border:1px solid #2b3b4a;border-radius:12px}
.sgrid{display:grid;grid-template-columns:190px 1fr}.snav{display:flex;flex-direction:column;gap:5px;padding:14px;border-right:1px solid #273847}.snav button{text-align:left}
.sbody{padding:16px 20px}.sbody h3{margin:0 0 12px;font-size:16px}.sbody .f{display:grid;grid-template-columns:200px 1fr;gap:10px;align-items:center;margin:8px 0;font-size:14px;color:#aabfcf}
.sfoot{display:flex;justify-content:flex-end;gap:8px;padding:12px 18px;border-top:1px solid #273847}.preset{display:grid;grid-template-columns:1fr 90px 90px auto;gap:6px;margin:6px 0}
/* A.R.G.U.S. orb, from GPT's Vulcan Orb 0.3.0 (Build Docs/Vulcan/OctoPrint-VulcanOrb-0.3.0) */
.vo-mark{--vo-img:url(/static/vulcan-orb.png);position:relative;aspect-ratio:1;flex:none;display:block;overflow:hidden;border-radius:50%;pointer-events:none;isolation:isolate;background:#000;box-shadow:0 0 12px rgba(31,197,245,.12)}
.vo-face,.vo-sweep,.vo-lens,.vo-iris{position:absolute;display:block;border-radius:50%;pointer-events:none}.vo-face,.vo-sweep{inset:0}
.vo-face{background:var(--vo-img) center/100% 100% no-repeat;filter:brightness(1.06);transition:filter .4s}.vo-mark[data-vo=run] .vo-face{filter:brightness(1.25) saturate(1.1)}
.vo-sweep{opacity:0;background:conic-gradient(transparent 0deg 266deg,#39ddff77 339deg,#e8ffff 359deg,transparent 360deg);mask-image:radial-gradient(closest-side,transparent 53%,#000 55% 57%,transparent 60%);-webkit-mask-image:radial-gradient(closest-side,transparent 53%,#000 55% 57%,transparent 60%)}
.vo-mark[data-vo=run] .vo-sweep{opacity:1;animation:vo-spin 6.5s linear infinite}
.vo-lens{inset:32.8%;overflow:hidden;background:radial-gradient(circle,#100004 0%,#03060b 68%,#03202a 100%);box-shadow:0 0 1px #46c6ee}
.vo-iris{width:62%;height:62%;top:19%;left:19%;background:var(--vo-img) 50% 50%/420% 420% no-repeat;box-shadow:0 0 4px 1px #ff1c2370;filter:brightness(1.64) saturate(1.35);transition:transform .45s cubic-bezier(.22,.65,.35,1)}
.vo-mark[data-vo=run] .vo-iris{animation:vo-pulse 2.9s ease-in-out infinite}.vo-mark[data-vo=hold] .vo-iris{filter:brightness(1.38) saturate(1.24)}
@keyframes vo-spin{to{transform:rotate(360deg)}}@keyframes vo-pulse{0%,100%{filter:brightness(1.65) saturate(1.45)}50%{filter:brightness(2.07) saturate(1.65)}}
.vo-thermal{height:138px;display:flex;align-items:center;justify-content:center}.vo-thermal .vo-mark{width:128px}.orbbox .vo-mark{width:120px}
.vo-reading{position:absolute;width:10px;height:10px;transform:translate(-50%,-50%);border:2px solid #fff;border-radius:50%;background:currentColor;box-shadow:0 0 6px 1px currentColor;pointer-events:none}
@media(prefers-reduced-motion:reduce){.vo-mark *{transition:none!important;animation:none!important}.vo-sweep{display:none}}
@media(max-width:1100px){.wrap{grid-template-columns:1fr}.gc{grid-template-columns:1fr}.ctl{grid-template-columns:repeat(2,auto)}canvas{height:70vw}}
[hidden]{display:none!important}
/* Rick 13:40: both columns the same height on every tab, filling the window; camera opening at the stream's 16:9 */
:host{display:block;height:100vh;min-height:760px}#page{display:flex;flex-direction:column;height:100%}header{flex:none}
.wrap{flex:1;min-height:0;width:100%;grid-template-rows:minmax(0,1fr)}
aside{min-height:0;overflow:auto}main{min-height:0}
main>.pane:not([hidden]){flex:1;min-height:0;display:flex;flex-direction:column}
.chart{flex:1;min-height:0;display:flex;flex-direction:column}.graph{flex:1;height:auto;min-height:160px}.vo-thermal{flex:none}
.camwrap{flex:1 1 0;min-height:0;container-type:size;display:flex;align-items:center;justify-content:center}
.cam{flex:none;width:min(100cqw,calc(100cqh * 16 / 9));height:auto;aspect-ratio:16/9;max-width:none}.cam.rot{width:100%;height:100%;aspect-ratio:auto}.ctl{flex:none}
.gc{flex:1;min-height:0;grid-template-rows:minmax(0,1fr);align-items:stretch}.gc>div:first-child{display:flex;flex-direction:column;min-height:0}
.bedwrap{flex:1;min-height:0}canvas{height:100%;min-height:0;max-height:none}.opts{min-height:0;overflow:auto}
.term{flex:1;height:auto;min-height:0}
#connUse{display:block;margin-top:6px}
</style>
<div id="page">
<header><span class="brand"><img src="/static/vulcan-orb.png" alt="">VULCAN <span>/ VULCANPRINT</span></span>
<span class="tag" id="lockbadge" hidden title="Heat, motion, printing and terminal commands are locked until Rick commissions them">Machine controls locked</span>
<select id="proj" aria-label="Printer projects"><option value="">Projects</option></select><button class="prime" id="create">New design</button>
<button id="settingsBtn" title="VULCAN settings">⚙ Settings</button>
<span class="menu"><button id="power" aria-haspopup="true" title="K8 power">⏻ Power</button><div class="drop" id="powerMenu" hidden><button data-host="restart">Restart K8</button><button class="danger" data-host="shutdown">Shut down K8</button></div></span>
<button id="exit">Close</button></header>
<div class="wrap">
<aside>
<div class="box"><div class="bar"><h2>Connection</h2><a id="connRefresh" title="Refresh">⟳</a></div><div class="panel">
<label>Serial Port</label><select id="port"></select><label>Baudrate</label><select id="baud"></select><label>Printer Profile</label><select id="profile"></select>
<label class="chk"><input type="checkbox" id="saveConn"> Set as default connection settings</label><label class="chk"><input type="checkbox" id="autoConn"> Auto-connect on server startup</label>
<button class="full" id="connBtn">Connect</button><small id="connUse"></small></div></div>
<div class="box"><div class="bar"><h2>State</h2><small id="sState">—</small></div><div class="panel">
<dl><div><dt>File</dt><dd id="sFile">-</dd></div><div><dt>Uploaded</dt><dd id="sUp">-</dd></div><div><dt>Timelapse</dt><dd id="sLapse">-</dd></div><div><dt>Approx. total print time</dt><dd id="sEst">-</dd></div></dl><hr>
<dl><div><dt>Print time</dt><dd id="sTime">-</dd></div><div><dt>Print time left</dt><dd id="sLeft">-</dd></div><div><dt>Printed</dt><dd id="sDone">-</dd></div></dl>
<div class="progress"><div id="bar"></div></div>
<div class="btns"><button class="prime" id="printBtn" disabled>Print</button><button id="pauseBtn" disabled>Pause</button><button class="danger" id="cancelBtn" disabled>Cancel</button></div></div></div>
<div class="box grow"><div class="bar"><h2>Files</h2><a id="filesRefresh" title="Refresh">⟳</a></div><div class="panel">
<input type="search" id="fsearch" placeholder="Search…"><div class="files" id="fileList"></div>
<input type="file" id="upFile" accept=".gcode,.gco,.g" hidden><button class="full" id="upBtn">Upload G-code</button><p id="feedback" role="status"></p></div></div>
</aside>
<main>
<div class="tabs" role="tablist"><button data-tab="temp" aria-pressed="true">Temperature</button><button data-tab="control" aria-pressed="false">Control</button><button data-tab="gcode" aria-pressed="false">GCode Viewer</button><button data-tab="term" aria-pressed="false">Terminal</button><button data-tab="lapse" aria-pressed="false">Timelapse</button></div>
<section class="pane" data-pane="temp">
<div class="chart"><div class="vo-thermal"><div class="vo-mark" id="orbT"><span class="vo-face"></span><span class="vo-sweep"></span><span class="vo-lens"><span class="vo-iris"></span></span></div></div>
<div class="graph" id="graph"><svg id="plot" viewBox="0 0 600 300" preserveAspectRatio="none"></svg><div class="legend" id="legend"></div><span class="vo-reading" id="ring" hidden></span></div>
<div class="xticks"><span>-20 min</span><span>-15</span><span>-10</span><span>-5</span><span>now</span></div></div>
<table><thead><tr><th></th><th>Actual</th><th>Target</th></tr></thead><tbody>
<tr><td>Tool</td><td class="mono" id="tA">-</td><td><span class="tgt"><button data-step="tool" data-d="-5">−</button><input id="tT" type="number" min="0" max="260" placeholder="?" data-unk="1"><span>°C</span><button data-step="tool" data-d="5">+</button><button class="prime" data-set="tool">Set</button><button data-set="tool" data-off>Off</button></span></td></tr>
<tr><td>Bed</td><td class="mono" id="bA">-</td><td><span class="tgt"><button data-step="bed" data-d="-5">−</button><input id="bT" type="number" min="0" max="100" placeholder="?" data-unk="1"><span>°C</span><button data-step="bed" data-d="5">+</button><button class="prime" data-set="bed">Set</button><button data-set="bed" data-off>Off</button></span></td></tr>
</tbody></table>
<div class="rowf" id="presetRow"></div></section>
<section class="pane" data-pane="control" hidden>
<div class="camwrap"><div class="cam"><img id="cam" alt="VULCAN camera"><small id="camNote" hidden>Camera unavailable</small></div></div>
<div class="ctl">
<div class="grp"><h4>X / Y</h4><div class="pad"><span></span><button data-jog="y,1">▲</button><span></span><button data-jog="x,-1">◀</button><button data-home="x,y" title="Home X/Y">⌂</button><button data-jog="x,1">▶</button><span></span><button data-jog="y,-1">▼</button><span></span></div>
<div class="steps" id="steps"><button data-stepsize="0.1">0.1</button><button data-stepsize="1">1</button><button data-stepsize="10">10</button><button data-stepsize="100">100</button></div></div>
<div class="grp"><h4>Z</h4><div class="zpad"><button data-jog="z,1">▲</button><button data-home="z" title="Home Z">⌂</button><button data-jog="z,-1">▼</button></div></div>
<div class="grp"><h4>Tool (E)</h4><div class="rate"><input type="number" id="eLen" min="1" max="50" style="width:76px"> <small>mm</small></div><button data-ext="1">Extrude</button><button data-ext="-1">Retract</button></div>
<div class="grp"><h4>General</h4><button data-motors>Motors off</button><button data-fan="1">Fan on</button><button data-fan="0">Fan off</button><button data-home="x,y,z">Home all</button></div>
<div class="grp"><h4>Feed rate</h4><div class="rate"><input type="range" id="feed" min="50" max="200" value="100"><b id="feedV">100%</b></div><button data-rate="feedrate">Set feed rate</button>
<h4 style="margin-top:8px">Flow rate</h4><div class="rate"><input type="range" id="flow" min="75" max="125" value="100"><b id="flowV">100%</b></div><button data-rate="flowrate">Set flow rate</button></div>
</div></section>
<section class="pane" data-pane="gcode" hidden><div class="gc">
<div><div class="bedwrap"><canvas id="bed"></canvas></div>
<div class="layernav" style="margin-top:10px"><button id="lPrev" title="Previous layer">◀</button><input type="range" id="lSlider" min="0" max="0" value="0"><button id="lNext" title="Next layer">▶</button></div></div>
<div class="opts"><div class="orbbox"><div class="vo-mark" id="orbG"><span class="vo-face"></span><span class="vo-sweep"></span><span class="vo-lens"><span class="vo-iris"></span></span></div></div>
<dl><div><dt>Model</dt><dd id="gFile">No file selected</dd></div><div><dt>Layer</dt><dd id="gLayer">-</dd></div><div><dt>Height</dt><dd id="gZ">-</dd></div><div><dt>Nozzle</dt><dd id="gHead">-</dd></div><div><dt>Model size</dt><dd id="gSize">-</dd></div></dl><hr>
<small>RENDERER OPTIONS</small>
<label class="chk"><input type="checkbox" data-vopt="sync"> Sync with job progress</label>
<label class="chk"><input type="checkbox" data-vopt="moves"> Show moves</label>
<label class="chk"><input type="checkbox" data-vopt="retracts"> Show retracts</label>
<label class="chk"><input type="checkbox" data-vopt="prev"> Show previous layer</label>
<label class="chk"><input type="checkbox" data-vopt="center"> Center viewport on model</label>
<label class="chk"><input type="checkbox" data-vopt="zoom"> Zoom in on model</label>
<label class="chk"><input type="checkbox" data-vopt="bbox"> Show bounding box</label>
<label class="chk"><input type="checkbox" data-vopt="lbox"> Show layer bounding box</label>
</div></div></section>
<section class="pane" data-pane="term" hidden><div class="term" id="term"></div>
<div class="rowf"><label class="chk"><input type="checkbox" id="termTemps"> Suppress temperature messages</label><label class="chk"><input type="checkbox" id="termScroll" checked> Autoscroll</label></div>
<div class="send"><input type="text" id="cmd" maxlength="96" placeholder="G-code command, e.g. M115"><button id="cmdSend">Send</button></div></section>
<section class="pane" data-pane="lapse" hidden>
<div class="rowf"><label class="mono">MODE</label><select id="lapseMode" disabled><option value="off">Off</option><option value="zchange">On Z change</option><option value="timed">Timed</option></select>
<label class="mono">FPS</label><input type="number" id="lapseFps" disabled min="1" max="60" style="width:70px"><label class="mono">POST-ROLL s</label><input type="number" id="lapsePost" disabled min="0" max="120" style="width:70px">
<label class="mono" id="lapseIntL">INTERVAL s</label><input type="number" id="lapseInt" disabled min="1" max="600" style="width:70px"><button class="prime" id="lapseSave" disabled title="Loading timelapse settings">Save</button><span class="tag" id="lapseOff" hidden>Capture switched off in VulcanPrint</span></div>
<table><thead><tr><th>Finished timelapses</th><th>Size</th><th></th></tr></thead><tbody id="lapseList"><tr><td colspan="3">-</td></tr></tbody></table></section>
</main></div></div>
<div class="modal" id="settings" hidden><div class="sheet" role="dialog" aria-label="VULCAN settings">
<div class="bar"><h2>VULCAN settings</h2><button id="sClose">Close</button></div>
<div class="sgrid"><nav class="snav"><button data-ssec="printer" aria-pressed="true">Printer</button><button data-ssec="presets" aria-pressed="false">Temperature presets</button><button data-ssec="webcam" aria-pressed="false">Webcam</button><button data-ssec="controls" aria-pressed="false">Controls</button><button data-ssec="viewer" aria-pressed="false">GCode Viewer</button><button data-ssec="terminal" aria-pressed="false">Terminal</button><button data-ssec="server" aria-pressed="false">Print server</button><button data-ssec="lockout" aria-pressed="false">Lockout</button></nav>
<div class="sbody">
<div data-sec="printer"><h3>Printer</h3><div class="f">Name<input type="text" data-s="printer.name" maxlength="24"></div><div class="f">Bed width X (mm)<input type="number" data-s="printer.bedX" min="50" max="500"></div><div class="f">Bed depth Y (mm)<input type="number" data-s="printer.bedY" min="50" max="500"></div><div class="f">Build height Z (mm)<input type="number" data-s="printer.bedZ" min="50" max="600"></div><div class="f">Nozzle (mm)<input type="number" data-s="printer.nozzle" min="0.1" max="1.2" step="0.05"></div>
<div class="f">Home X (mm)<input type="number" data-s="printer.homeX" min="0" max="600" step="1"></div>
<div class="f">Home Y (mm)<input type="number" data-s="printer.homeY" min="0" max="600" step="1"></div></div>
<div data-sec="presets" hidden><h3>Temperature presets</h3><div id="presetEdit"></div><button id="presetAdd">Add preset</button></div>
<div data-sec="webcam" hidden><h3>Webcam</h3><label class="chk"><input type="checkbox" data-s="webcam.flipH"> Flip horizontally</label><label class="chk"><input type="checkbox" data-s="webcam.flipV"> Flip vertically</label><label class="chk"><input type="checkbox" data-s="webcam.rotate90"> Rotate 90° counter-clockwise</label><div class="f">Refresh (ms)<input type="number" data-s="webcam.refreshMs" min="250" max="5000" step="50"></div></div>
<div data-sec="controls" hidden><h3>Controls</h3><div class="f">Default jog step (mm)<select data-s="controls.jogStep"><option value="0.1">0.1</option><option value="1">1</option><option value="10">10</option><option value="100">100</option></select></div><div class="f">Default extrude length (mm)<input type="number" data-s="controls.extrude" min="1" max="50"></div></div>
<div data-sec="viewer" hidden><h3>GCode Viewer defaults</h3><label class="chk"><input type="checkbox" data-s="viewer.sync"> Sync with job progress</label><label class="chk"><input type="checkbox" data-s="viewer.moves"> Show moves</label><label class="chk"><input type="checkbox" data-s="viewer.retracts"> Show retracts</label><label class="chk"><input type="checkbox" data-s="viewer.prev"> Show previous layer</label><label class="chk"><input type="checkbox" data-s="viewer.center"> Center viewport on model</label><label class="chk"><input type="checkbox" data-s="viewer.zoom"> Zoom in on model</label><label class="chk"><input type="checkbox" data-s="viewer.bbox"> Show bounding box</label><label class="chk"><input type="checkbox" data-s="viewer.lbox"> Show layer bounding box</label></div>
<div data-sec="terminal" hidden><h3>Terminal</h3><label class="chk"><input type="checkbox" data-s="terminal.suppressTemps"> Suppress temperature messages by default</label></div>
<div data-sec="server" hidden><h3>Print server</h3><dl><div><dt>Server</dt><dd id="srvAddr">-</dd></div><div><dt>Key</dt><dd id="srvKey">-</dd></div><div><dt>Connection</dt><dd id="srvConn">-</dd></div><div><dt>Machine controls</dt><dd id="srvCom">-</dd></div></dl></div>
<div data-sec="lockout" hidden><h3>Lockout</h3><dl><div><dt>VULCAN</dt><dd id="lkState">-</dd></div></dl><div class="f">PIN<input type="password" id="lkPin" inputmode="numeric" autocomplete="off" maxlength="12" style="width:110px"></div><div><button class="danger" id="lkOn">Lock out</button> <button class="prime" id="lkOff">Enable</button></div><small id="lkMsg"></small></div>
</div></div>
<div class="sfoot"><small id="sMsg"></small><button id="sReset">Reset to defaults</button><button class="prime" id="sSave">Save</button></div></div></div>
<div id="studio" hidden></div>`;
 dialog.append(host);document.body.append(dialog);dialog.show();document.body.classList.add('argus-fleet-desktop-active');
 const $=id=>root.getElementById(id),all=s=>root.querySelectorAll(s);
 const page=$('page'),studio=$('studio');
 // Every close (Close button, Biggy's LAB close) goes through Design & review's unsaved-changes check first.
 // false: Rick kept an unsaved design open, so VULCAN stays and whatever asked to close it must not go on (review 78)
 window.__vulcanClose=()=>{if(!dialog.open)return true;
   if(!studio.hidden&&dialog.oncancel){dialog.oncancel({preventDefault(){}});if(!studio.hidden)return false}
   dialog.close();return true};
 // Escape: closes Settings first; in Design & review returns to VulcanPrint (unsaved check); otherwise closes to Home.
 const onKey=e=>{if(e.key!=='Escape'||!dialog.open||document.querySelector('dialog[open]:modal'))return;e.preventDefault();e.stopImmediatePropagation();
   if(!$('settings').hidden){closeSettings();return}if(!studio.hidden&&dialog.oncancel)dialog.oncancel(e);else dialog.close()};
 window.addEventListener('keydown',onKey,true);

 // ---------- plumbing ----------
 const VAPI='/api/biggy/printer/vulcan',JOBRUN=s=>/^(Printing|Paused|Pausing|Resuming|Cancelling|Starting|Finishing)/.test(s||'');
 const tok=()=>window.__HERMES_CONFIG__?.csrfToken;
 async function getj(part,extra=''){const r=await fetch(VAPI+'?part='+part+extra,{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(part==='toolpath'?60000:10000)});const d=await r.json();if(!r.ok||d.error)throw Object.assign(Error(d.error||'VulcanPrint unavailable.'),{body:d});return d}
 function say(text,bad){$('feedback').textContent=text||'';$('feedback').classList.toggle('err',!!bad)}
 let L=null,liveAt=0,S=null,CFG=null,busyPost=false,uploading=false,lockBusy=false,cutoffSeen=0;
 // review 81: heaters off never waits behind a stalled command (the server lets it straight through too)
 const OFF_LINE=/^(?:N\d+\s*)?M0*(104|109|140|190)(?![\d.])(?:\s*T0)?\s*S\s*0*(?:\.0*)?(?![\d.])(?:\s*T0)?\s*(?:\*\d+)?$/i;   // final check 2
 const isCutoff=b=>(b.op==='temps'&&b.tool===0&&b.bed===0)||(b.op==='temp'&&b.value===0&&(b.heater==='tool'||b.heater==='bed'))||(b.op==='gcode'&&OFF_LINE.test(String(b.command||'').split(';')[0].trim()));
 let cutoffBusy=0,Lloc=null;   // review 82: a count, never a gate: one heater's cutoff in flight never holds back another
 // returns {done,said}: its own message, never the shared feedback line another cutoff may have written (review 83)
 async function cutoffPost(body,quiet){cutoffBusy++;if(!busyPost)say('Sending heaters off…');let done=false,msg='';
   try{const r=await fetch(VAPI,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:JSON.stringify({...body,confirm:true}),signal:AbortSignal.timeout(45000)});   // review 95: longer than the server's own cutoff work
     const d=await r.json().catch(()=>({}));done=r.ok&&!!d.accepted;msg=done?(d.note||'Heaters off.'):(d.error||'No answer from VULCAN on heaters off. Check VULCAN now.');say(msg,!done)}
   catch{msg='No answer from VULCAN on heaters off. Check VULCAN now.';say(msg,true)}
   finally{cutoffBusy--;await pollLive()}
   return {done,said:msg}}
 // review 84: postFull returns its own {done,said}, so a voice receipt never reads another action's message
 async function post(body,ok,quiet){return (await postFull(body,ok,quiet)).done}
 async function postFull(body,ok,quiet){if(isCutoff(body))return await cutoffPost(body,quiet);const sn=++setReq;   // orders a settings reply among settings answers
   if(busyPost){if(!quiet)say('Busy with the last command. Try again.',true);return {done:false,said:'VULCAN is busy with the last command.'}}busyPost=true;paint();say('Sending…');let done=false,msg='';
   try{const r=await fetch(VAPI,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:JSON.stringify({_asked:Date.now()/1000+srvOff,...body,confirm:true}),signal:AbortSignal.timeout(20000)});   // final check 2: when it was asked
     const d=await r.json().catch(()=>({}));done=r.ok&&!!d.accepted;msg=done?(d.note||ok||'Sent.'):(d.error||'No answer from VULCAN; the command may have gone through. Check VULCAN before sending it again.');say(msg,!done);if(done&&d.settings){lastSavedVer=d.settings._ver??null;offerSettings(d.settings,sn)}}
   catch{msg='No answer from VULCAN; the command may have gone through. Check VULCAN before sending it again.';say(msg,true)}
   finally{busyPost=false;pollLive();if(['connect','disconnect','select','delete','timelapse_config','timelapse_delete','print'].includes(body.op))pollSetup();}
   return {done,said:msg};
 }
 const fmtT=s=>{if(!Number.isFinite(s))return '-';s=Math.round(s);const h=Math.floor(s/3600),m=Math.floor(s%3600/60);return h?h+'h '+m+'m':m?m+'m '+(s%60)+'s':s+'s'};
 const fmtB=b=>!Number.isFinite(b)?'-':b>1048576?(b/1048576).toFixed(1)+' MB':b>1024?(b/1024).toFixed(1)+' KB':b+' B';
 const fmtD=t=>Number.isFinite(t)?new Date(t*1000).toLocaleString():'-';
 const linked=()=>!!L&&!/^(Closed|Offline|Unknown|Error|Detecting)/.test(L.connection.state)&&!/Error/.test(L.connection.state);
 const mk=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n};

 // ---------- paint ----------
 function paint(){
   const up=linked(),st=L?.state||'Unavailable',busy=JOBRUN(st),com=!!L?.commissioned,envCom=!!L?.commissionedEnv;
   $('lockbadge').hidden=!L||com;$('lockbadge').title=envCom?'VULCAN is locked out. Rick enables it in Settings > Lockout.':'Heat, motion, printing and terminal commands are locked until Rick commissions them';paintLock();
   $('connBtn').textContent=up?'Disconnect':'Connect';$('connBtn').disabled=busyPost||!L||busy;
   ['port','baud','profile','saveConn'].forEach(id=>$(id).disabled=up);$('autoConn').disabled=up||!$('saveConn').checked;
   $('sState').textContent=st;
   const f=L?.file||{};$('sFile').textContent=f.name||'-';$('sUp').textContent=f.date?fmtD(f.date):'-';
   $('sLapse').textContent=S?.timelapse?.type?(({off:'Off',zchange:'On Z change',timed:'Timed'}[S.timelapse.type]||S.timelapse.type)+(S.timelapse.pending?' (not recording)':'')):'-';
   $('sEst').textContent=fmtT(L?.estimated);const p=L?.progress||{};
   $('sTime').textContent=fmtT(p.printTime);$('sLeft').textContent=fmtT(p.printTimeLeft);
   $('sDone').textContent=Number.isFinite(p.filepos)&&f.size?fmtB(p.filepos)+' / '+fmtB(f.size):'-';
   $('bar').style.width=(p.completion||0).toFixed(1)+'%';
   const ready=st==='Operational'&&!!f.path&&f.origin==='local',lockT=com?'':lockMsg();
   $('printBtn').disabled=busyPost||!com||!ready;$('printBtn').title=lockT;
   const paused=/^Paused/.test(st),running=/^(Printing|Paused)/.test(st);
   $('pauseBtn').textContent=paused?'Resume':'Pause';$('pauseBtn').disabled=busyPost||!running||(paused?!com:!envCom);$('cancelBtn').disabled=busyPost||!envCom||!running;
   const lock=busyPost||!com||busy||!up;
   all('[data-set],[data-step],[data-preset],[data-jog],[data-home],[data-ext],[data-motors],[data-fan]').forEach(b=>{b.disabled=lock;b.title=lockT});
   // Heater cutoff (Off, Cool down) is a safety action: always allowed while VULCAN is connected (Rick 06:14), then verified.
   all('[data-off],[data-preset="0,0"]').forEach(b=>{b.disabled=false;b.title='Heaters off: always allowed, then checked'});
   const co=(L||Lloc)?.cutoff;if(co&&co.checked&&co.checked!==cutoffSeen){cutoffSeen=co.checked;
     say(co.cooling===true?'Heater cutoff verified: VULCAN is cooling.':co.cooling===false?'Heater cutoff check: VULCAN is NOT cooling as expected. Check it now.'
       :'Heater cutoff could not be verified: no fresh temperature reading. Check VULCAN.',co.cooling!==true)}
   all('[data-rate]').forEach(b=>b.disabled=busyPost||!com||!up);
   // final check 3: a heater-off line can always be typed and sent (it goes as a cutoff); anything else waits
   {const offLine=isCutoff({op:'gcode',command:$('cmd').value});$('cmd').disabled=false;
    $('cmdSend').disabled=!offLine&&(busyPost||!com||busy||!up||termLocked);}$('cmd').placeholder=com?'G-code command, e.g. M115':lockMsg();
   const t=L?.temps||{},old=L&&!L.tempFresh,c=v=>Number.isFinite(v?.actual)?v.actual.toFixed(1)+' °C'+(old?' (no new reading)':''):'-';
   $('tA').textContent=c(t.tool);$('bA').textContent=c(t.bed);
   for(const [k,id] of [['tool','tT'],['bed','bT']]){const tv=t[k]?.target,known=Number.isFinite(tv);
     $(id).placeholder=!known?'?':tv?String(Math.round(tv)):'off';   // a cleared field still shows the real target$(id).title=known?'':'Target unknown: no answer from VULCAN';     // lost contact is not off
     const f=$(id);if(known)delete f.dataset.unk;else f.dataset.unk='1';   // kept current even while Rick types
     if(f.dataset.dirty)continue;                         // only Rick's typing (dirty) holds a value
     f.value=known&&tv?Math.round(tv):''}                 // an untouched field always tracks the target, focused or not
   $('upBtn').disabled=uploading;
   {const c=L?.connection,on=c&&!/^(Closed|Offline|Unknown)/.test(c.state||'');
    $('connUse').textContent=on&&c.port?'In use: '+c.port+(c.baudrate?' @ '+c.baudrate:''):'';}
   const mode=/^(Printing|Starting|Finishing|Resuming)/.test(st)?'run':/^(Paused|Pausing)/.test(st)?'hold':'idle';
   $('orbT').dataset.vo=$('orbG').dataset.vo=mode;
   paintFiles();
 }
 let filesKey='';
 function paintFiles(){
   const files=S?.files,q=$('fsearch').value.trim().toLowerCase(),cur=L?.file?.origin==='local'?L.file.path:null,busy=JOBRUN(L?.state);
   const key=JSON.stringify([files,q,cur,busy,busyPost,!!L?.commissioned,L?.state==='Operational']);
   if(key===filesKey)return;filesKey=key;
   if(files==null){$('fileList').textContent='Files unavailable';return}
   const rows=files.filter(f=>!q||f.name.toLowerCase().includes(q));
   $('fileList').replaceChildren(...(rows.length?rows:[null]).map(f=>{
     if(!f)return mk('div',files.length?'No match':'No files yet. Upload G-code below.','file');
     const d=mk('div',null,'file'+(f.path===cur?' sel':''));
     const a=mk('div',null,'act');
     const btn=(label,fn,dis,title,cls)=>{const b=mk('button',label,cls);b.disabled=dis;if(title)b.title=title;b.onclick=fn;a.append(b)};
     btn('Load',()=>post({op:'select',path:f.path,sig:f.sig},'Loaded '+f.path+'.'),busyPost||busy);
     btn('Load & print',()=>{if(confirm('Print '+f.path+' on VULCAN?'))post({op:'print',path:f.path,origin:'local',sig:f.sig},'Printing '+f.path+'.')},busyPost||busy||!L?.commissioned||L?.state!=='Operational',L?.commissioned?'':lockMsg());
     btn('Delete',()=>{if(confirm('Delete '+f.path+' from VulcanPrint?'))post({op:'delete',path:f.path,sig:f.sig},'Deleted '+f.path+'.')},busyPost||busy,'','danger');
     d.append(mk('b',f.path===f.name?f.name:f.path),mk('small',fmtD(f.date)+' · '+fmtB(f.size)+(f.estimated?' · '+fmtT(f.estimated):'')),a);return d}));
 }
 function paintSetup(){
   if(!S)return;
   const fill=(sel,vals,pref,label)=>{const keep=sel.value;sel.replaceChildren(...vals.map(v=>new Option(label?label(v):String(v),typeof v==='object'?v.id:v)));const has=v=>v!=null&&[...sel.options].some(o=>o.value===String(v));sel.value=has(keep)?keep:has(pref)?String(pref):sel.options[0]?.value};
   fill($('port'),S.ports,S.portPreference||'AUTO');
   fill($('baud'),S.baudrates,String(S.baudratePreference||'AUTO'));
   fill($('profile'),S.profiles,L?.connection?.profile||S.profilePreference,p=>p.name);
   if(!$('autoConn').dataset.dirty)$('autoConn').checked=!!S.autoconnect;
   const tl=S.timelapse||{};
   const tlNo=tl.type==null||tl.settingsKnown===false;
   $('lapseSave').disabled=tlNo;$('lapseSave').title=tl.type==null?'Timelapse settings unavailable':tl.settingsKnown===false?'Saved timelapse settings could not be read':'';
   ['lapseMode','lapseFps','lapsePost','lapseInt'].forEach(id=>$(id).disabled=tlNo);
   if(tlNo){delete $('lapseMode').dataset.dirty;      // locked: nothing unconfirmed shown; the next readable answer refills every field
     $('lapseMode').selectedIndex=-1;$('lapseFps').value=$('lapsePost').value=$('lapseInt').value=''}
   $('lapseOff').hidden=tl.enabled!==false&&!tl.pending;
   $('lapseOff').textContent=tl.enabled===false?'Capture switched off in VulcanPrint':'Saved, not recording yet (webcam snapshot / FFmpeg)';
   if(!$('lapseMode').dataset.dirty&&tl.type!=null&&tl.settingsKnown!==false){$('lapseMode').value=tl.type||'off';$('lapseFps').value=tl.fps??25;$('lapsePost').value=tl.postRoll??0;$('lapseInt').value=tl.interval??10}
   $('lapseInt').hidden=$('lapseIntL').hidden=$('lapseMode').value!=='timed';
   $('lapseList').replaceChildren(...(!tl.files?[['Timelapses unavailable']]:tl.files.length?tl.files:[['No timelapses yet']]).map(x=>{
     const tr=document.createElement('tr');
     if(Array.isArray(x)){const td=mk('td',x[0]);td.colSpan=3;tr.append(td);return tr}
     const c=document.createElement('td');const dl=mk('a','Download');dl.href=VAPI+'?part=timelapse_file&name='+encodeURIComponent(x.name);
     const del=mk('button','Delete','danger');del.style.marginLeft='10px';del.onclick=()=>{if(confirm('Delete '+x.name+'?'))post({op:'timelapse_delete',name:x.name},'Deleted.')};
     c.append(dl,del);tr.append(mk('td',x.name),mk('td',fmtB(x.size)),c);return tr}));
   $('srvAddr').textContent=S.server?.address||'-';$('srvKey').textContent=S.server?.key?'saved (owner-only file)':'not saved';
   paint();
 }

 // ---------- settings (ours) ----------
 // Settings come only from settings requests (reads and saves), and those go one at a time: each answer arrives in the
 // order it was asked, so the latest answer is the file as it is now (restored, removed or saved alike).
 let setReq=0,setQ=Promise.resolve(),setLoads=0,stepPicked=false;
 const setQueue=f=>(setQ=setQ.then(f,f));
 function offerSettings(c){if(c&&(!CFG||c._ver!==CFG._ver||c._ctime!==CFG._ctime))applySettings(c)}
 function applySettings(cfg){
   const wasOk=!!CFG&&CFG._ok!==false;
   if(wasOk&&cfg._ok===false)say('Saved VULCAN settings can no longer be read; defaults shown. Pick a jog step and extrude length.',true);
   const first=!CFG||CFG._ok===false;const upgraded=!!CFG&&CFG._ok===false&&cfg._ok!==false;CFG=cfg;
   if(upgraded&&!$('settings').hidden&&!savingSettings){paneStale=true;$('sMsg').textContent='Your saved settings are readable again: close and reopen Settings to load them. Save is held until then.'}
   $('presetRow').replaceChildren(mk('small','PRESETS'),...cfg.presets.map(p=>{const b=mk('button',p.name+' '+p.tool+'/'+p.bed);b.dataset.preset=p.tool+','+p.bed;b.onclick=presetClick;return b}),(()=>{const b=mk('button','Cool down');b.dataset.preset='0,0';b.onclick=presetClick;return b})());
   const w=cfg.webcam,tf=[w.rotate90?'rotate(-90deg)':'',w.flipH?'scaleX(-1)':'',w.flipV?'scaleY(-1)':''].join(' ');$('cam').style.transform=tf;$('cam').parentNode.classList.toggle('rot',!!w.rotate90);
   if(first){const mine=cfg._ok!==false;      // false: the saved file was unreadable and these are only defaults
     if(!mine)say('Saved VULCAN settings could not be read; defaults shown. Pick a jog step and extrude length.',true);
     $('termTemps').checked=cfg.terminal.suppressTemps;all('[data-vopt]').forEach(c=>c.checked=!!cfg.viewer[c.dataset.vopt]);}
   if(cfg._ok!==false){                 // the motion controls follow his saved values unless he chose others on the page
     if(!stepPicked){step=cfg.controls.jogStep;all('[data-stepsize]').forEach(x=>x.setAttribute('aria-pressed',String(Number(x.dataset.stepsize)===step)))}
     if(!$('eLen').dataset.dirty)$('eLen').value=cfg.controls.extrude}
   else{                               // unreadable now: values that came from the file are no longer trusted
     if(!stepPicked){step=null;all('[data-stepsize]').forEach(x=>x.setAttribute('aria-pressed','false'))}
     if(!$('eLen').dataset.dirty)$('eLen').value=''}
   paint();drawBed();
 }
 let paneStale=false,paneDefaults=false,paneVer=null,savingSettings=false,lastSavedVer=null,paneSeq=0;   // paneSeq: which opening of the pane   // paneDefaults: filled from stand-in defaults; paneVer: the file version it was filled from
 // While Settings is open, everything behind it is inert: no focus, no clicks, no keys reach the printer controls.
 // The walk continues past VULCAN's shadow root through the Biggy page around it, and undoes only what it set.
 let inerted=[];
 function settingsInert(on){
   if(!on){inerted.forEach(c=>c.inert=false);inerted=[];return}
   let n=$('settings');
   while(n&&n!==document.body&&n!==document.documentElement){
     const p=n.parentNode instanceof ShadowRoot?n.parentNode:n.parentNode;if(!p)break;
     [...p.children].forEach(c=>{if(c!==n&&c.tagName!=='STYLE'&&c.tagName!=='SCRIPT'&&c.tagName!=='LINK'&&!c.inert){c.inert=true;inerted.push(c)}});
     n=p instanceof ShadowRoot?p.host:p}}
 function closeSettings(){$('settings').hidden=true;settingsInert(false)}
 function openSettings(){if(!CFG)return;$('settings').hidden=false;settingsInert(true);setTimeout(()=>$('settings').querySelector('input,select,button')?.focus(),0);paneStale=false;paneSeq++;paneDefaults=CFG._ok===false;paneVer=CFG._ver??null;
   $('sMsg').textContent=CFG._ok===false?'Saved settings could not be read: these are defaults, and Save replaces the saved file with them.':'';fillSettings(CFG);
   $('srvConn').textContent=L?.connection?.state||'-';$('srvCom').textContent=!L?.commissionedEnv?'not commissioned':L?.lockout?.engaged?'locked out':'enabled';$('lkMsg').textContent='';paintLock()}
 function lockMsg(){return L?.commissionedEnv?'Locked out':'Locked until commissioned'}
 function paintLock(){const LL=L||Lloc;if(!LL){$('lkState').textContent='Unknown (no answer from VULCAN)';$('lkOn').disabled=false;$('lkOff').disabled=true;return}   /* review 97: never a stale label; Lock out always offered */const lk=LL.lockout||{engaged:true};$('lkState').textContent=(lk.engaged?'Locked out':'Enabled')+(LL.commissionedEnv?'':' (not commissioned)');
   $('lkOn').disabled=lk.engaged&&!lockBusy;/* review 96: Lock out stays available while an Enable is pending */$('lkOff').disabled=lockBusy||!lk.engaged||!lk.pinSet||lk.blockedFor>0;$('lkPin').disabled=!lk.engaged||!lk.pinSet;
   if(!lk.pinSet&&!$('lkMsg').textContent)$('lkMsg').textContent='No PIN yet. Run vulcan-lockout-pin on Smedley.'}
 async function lockPost(engage){if(lockBusy&&!engage)return;const pin=$('lkPin').value;$('lkPin').value='';if(!engage&&!/^\d{4,12}$/.test(pin)){$('lkMsg').textContent='Enter your PIN.';return}
   lockBusy=true;paintLock();$('lkMsg').textContent='Sending…';
   try{const r=await fetch(VAPI,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:JSON.stringify(engage?{op:'lockout',engage:true,confirm:true}:{op:'lockout',engage:false,pin,confirm:true}),signal:AbortSignal.timeout(20000)});
     const d=await r.json().catch(()=>({}));$('lkMsg').textContent=r.ok&&d.accepted?(engage?'Locked out.':'Enabled.'):(d.error||'No answer. Check the state before trying again.')}
   catch{$('lkMsg').textContent='No answer. Check the state before trying again.'}
   finally{lockBusy=false;await pollLive();paintLock()}}
 function fillSettings(cfg){
   all('[data-s]').forEach(i=>{const [a,b]=i.dataset.s.split('.'),v=cfg[a][b];if(i.type==='checkbox')i.checked=!!v;else i.value=v});
   $('presetEdit').replaceChildren(...cfg.presets.map(presetRow));
 }
 function presetRow(p){const r=mk('div',null,'preset');const n=mk('input');n.type='text';n.maxLength=16;n.value=p.name;n.placeholder='Name';
   const t=mk('input');t.type='number';t.min=0;t.max=260;t.value=p.tool;t.title='Nozzle °C';const b=mk('input');b.type='number';b.min=0;b.max=100;b.value=p.bed;b.title='Bed °C';
   const x=mk('button','Remove','danger');x.onclick=()=>r.remove();r.append(n,t,b,x);return r}
 function readSettings(){
   const out=JSON.parse(JSON.stringify(CFG));delete out._ok;delete out._ver;delete out._ctime;   // the form, not the file's details
   all('[data-s]').forEach(i=>{const [a,b]=i.dataset.s.split('.');out[a][b]=i.type==='checkbox'?i.checked:i.type==='text'?i.value.trim():i.value.trim()===''?null:Number(i.value)});   // empty is refused, never 0
   out.presets=[...$('presetEdit').children].map(r=>{const [n,t,b]=r.querySelectorAll('input');const num=e=>e.value.trim()===''?null:Number(e.value);return {name:n.value.trim(),tool:num(t),bed:num(b)}});
   return out;
 }
 all('[data-ssec]').forEach(b=>b.onclick=()=>{all('[data-ssec]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)));all('[data-sec]').forEach(s=>s.hidden=s.dataset.sec!==b.dataset.ssec)});
 $('settingsBtn').onclick=openSettings;$('sClose').onclick=closeSettings;$('lkOn').onclick=()=>lockPost(true);$('lkOff').onclick=()=>lockPost(false);$('lkPin').onkeydown=e=>{if(e.key==='Enter')lockPost(false)};
 $('presetAdd').onclick=()=>{if($('presetEdit').children.length<8)$('presetEdit').append(presetRow({name:'',tool:200,bed:60}))};
 $('sReset').onclick=()=>{if(confirm('Reset VULCAN settings to defaults?')){{fillSettings({printer:{name:'VULCAN',bedX:220,bedY:220,bedZ:300,nozzle:0.4,homeX:220,homeY:220},presets:[{name:'PLA',tool:200,bed:60},{name:'PETG',tool:235,bed:80}],webcam:{flipH:false,flipV:false,rotate90:false,refreshMs:700},controls:{jogStep:10,extrude:5},viewer:{sync:true,moves:false,retracts:false,prev:true,center:false,zoom:false,bbox:false,lbox:false},terminal:{suppressTemps:true}});$('sMsg').textContent='Defaults loaded. Save to keep.'}}};
 $('sSave').onclick=async()=>{if(paneStale){$('sMsg').textContent='Close and reopen Settings first: your saved settings loaded while this pane showed defaults.';return}const seq=paneSeq,sent=readSettings(),sentJ=JSON.stringify(sent),basis=paneVer,fromDefaults=paneDefaults;   // all as at the click
   savingSettings=true;let ok;try{ok=await setQueue(()=>post({op:'settings',settings:sent,fromDefaults,basis},'Settings saved.'))}finally{savingSettings=false}
   // Saved: the pane now matches the version this save wrote (not whatever a refresh brought meanwhile).
   // Refused: fetch the current file so reopening shows it.
   if(ok){if(seq===paneSeq){paneStale=false;paneDefaults=false;paneVer=lastSavedVer}}else await loadSettings();
   if(seq===paneSeq)$('sMsg').textContent=!ok?$('feedback').textContent:JSON.stringify(readSettings())===sentJ?'Saved.':
     'Saved the form as it was when you pressed Save. Your later edits are not saved yet.';   // reopened meanwhile: that pane keeps its own state
   if(ok){all('[data-vopt]').forEach(c=>c.checked=!!CFG.viewer[c.dataset.vopt]);if(vopt('sync'))manual=null;$('termTemps').checked=CFG.terminal.suppressTemps;paintTerm();tp.tag=null;pollToolpath()}};

 // ---------- polling ----------
 let hist=[],fetching=false,lastTempAt=null,srvOff=0;
 async function pollLive(){
   if(fetching)return;fetching=true;
   try{L=await getj('live');liveAt=Date.now();Lloc=null;if(Number.isFinite(L?.at))srvOff=L.at-Date.now()/1000;   // final check 3: Smedley's clockconst t=L.temps||{};   // review 93: a good read retires the local record
     // plotted at VulcanPrint's own sample time; a repeated sample (telemetry stalled) is not a new reading
     if(Number.isFinite(L.tempAt)&&L.tempFresh&&L.tempAt!==lastTempAt&&Array.isArray(L.tempPoint)&&(Number.isFinite(L.tempPoint[1])||Number.isFinite(L.tempPoint[3]))){lastTempAt=L.tempAt;hist.push(L.tempPoint)}   // review 106: a row with either reading is kept
     {const ref=Number.isFinite(L.tempAt)?L.tempAt:(hist.length?hist[hist.length-1][0]:0);hist=hist.filter(h=>h[0]>ref-1200);}}   // review 97: the K8's own sample clock
   catch(err){L=null;$('sState').textContent='Offline';
     // review 90/91: the K8 is down, but Lockout and the cutoff record are Smedley's: taken from that same 502
     const d=err?.body;Lloc=(d&&('lockout' in d||'cutoff' in d))?{lockout:d.lockout,cutoff:d.cutoff,commissioned:d.commissioned,commissionedEnv:d.commissionedEnv}:null}   // review 93: never an older one
   finally{fetching=false;paint();if(tab==='temp')drawGraph()}
 }
 let setupSeq=0;
 async function pollSetup(){const n=++setupSeq,sn=++setReq;let d=null;try{d=await getj('setup')}catch{}if(d)d._sn=sn;
   if(n!==setupSeq)return;                         // a newer refresh was started: its answer wins
   S=d;if(!S){$('lapseSave').disabled=true;$('lapseSave').title='Timelapse settings unavailable';
     ['lapseMode','lapseFps','lapsePost','lapseInt'].forEach(id=>$(id).disabled=true);delete $('lapseMode').dataset.dirty;   // refilled from the next answer
     $('lapseMode').selectedIndex=-1;$('lapseFps').value=$('lapsePost').value=$('lapseInt').value='';
     $('lapseList').replaceChildren(Object.assign(document.createElement('tr'),{innerHTML:'<td colspan="3">Unavailable: VulcanPrint did not answer</td>'}))}
   paintSetup()}
 async function loadHistory(){try{const h=await getj('history');hist=h.history.filter(x=>Number.isFinite(x[1])||Number.isFinite(x[3]))   /* review 107: bed-only rows too */;drawGraph()}catch{}}

 // ---------- Temperature graph + orb (GPT Vulcan Orb: eye on the newest nozzle, then bed reading) ----------
 const W=600,H=300,TMAX=300,SPAN=1200;let focus=0;
 function drawGraph(){
   const now=Number.isFinite(L?.tempAt)?L.tempAt:(hist.length?hist[hist.length-1][0]:Date.now()/1000),X=t=>W-(now-t)/SPAN*W,Y=v=>H-v/TMAX*H;   /* review 98: the K8's sample clock */
   const line=(i,dash,color)=>{const pts=hist.filter(h=>Number.isFinite(h[i])&&h[0]>=now-SPAN).map(h=>X(h[0]).toFixed(1)+','+Y(h[i]).toFixed(1));return pts.length>1?`<polyline points="${pts.join(' ')}" fill="none" stroke="${color}" stroke-width="${dash?1.5:2.4}" ${dash?'stroke-dasharray="6 5" opacity=".85"':''} vector-effect="non-scaling-stroke"/>`:''};
   let grid='';for(let v=0;v<=TMAX;v+=50)grid+=`<line x1="0" x2="${W}" y1="${Y(v)}" y2="${Y(v)}" stroke="#253142" vector-effect="non-scaling-stroke"/>`;
   for(let m=0;m<=20;m+=5)grid+=`<line y1="0" y2="${H}" x1="${W-m/20*W}" x2="${W-m/20*W}" stroke="#253142" vector-effect="non-scaling-stroke"/>`;
   $('plot').innerHTML=grid+line(2,1,'#ff9b93')+line(4,1,'#9ec3ff')+line(1,0,'#ff5142')+line(3,0,'#479aff');
   const g=$('graph');g.querySelectorAll('.ytick').forEach(n=>n.remove());
   for(let v=0;v<=TMAX;v+=50){const s=mk('span',v+'°','ytick');s.style.top=(Y(v)/H*100)+'%';g.append(s)}
   const last=L&&L.tempFresh&&hist.length&&hist[hist.length-1][0]===L.tempAt?hist[hist.length-1]:null   /* review 106: only the current sample */,tv=v=>!Number.isFinite(v)?'?':v>0?v.toFixed(0)+'°C':'off';
   $('legend').innerHTML=last?`<div><i style="background:#ff5142"></i>Actual T: ${Number.isFinite(last[1])?last[1].toFixed(1)+'°C':'-'} &nbsp;<i style="background:#ff9b93"></i>Target T: ${tv(L?.temps?.tool?.target)}</div><div><i style="background:#479aff"></i>Actual Bed: ${Number.isFinite(last[3])?last[3].toFixed(1)+'°C':'-'} &nbsp;<i style="background:#9ec3ff"></i>Target Bed: ${tv(L?.temps?.bed?.target)}</div>`:'No readings';
   aimTemp();
 }
 function aim(orb,px,py){const iris=orb.querySelector('.vo-iris');if(px==null){iris.style.transform='translate(0,0)';return}
   const a=orb.getBoundingClientRect(),dx=px-(a.left+a.width/2),dy=py-(a.top+a.height/2),k=28/Math.max(Math.hypot(dx,dy),a.width*.59,1);
   iris.style.transform='translate('+(dx*k).toFixed(2)+'%,'+(dy*k).toFixed(2)+'%)'}
 function aimTemp(){
   const last=hist[hist.length-1],fresh=last&&L?.tempFresh===true&&Number.isFinite(L?.tempAt)&&last[0]===L.tempAt&&linked(),ring=$('ring');   // review 109: the current sample only
   if(!fresh){ring.hidden=true;aim($('orbT'));return}
   // review 108: the orb marks only a heater that has a reading in this sample
   let i=focus%2?3:1;if(!Number.isFinite(last[i]))i=i===1?3:1;if(!Number.isFinite(last[i])){ring.hidden=true;aim($('orbT'));return}
   const v=last[i],g=$('graph').getBoundingClientRect(),x=g.width,y=g.height-v/TMAX*g.height;
   ring.hidden=false;ring.style.left=x+'px';ring.style.top=y+'px';ring.style.color=i===1?'#ff5142':'#479aff';
   aim($('orbT'),g.left+x,g.top+y);
 }
 const focusTick=setInterval(()=>{focus++;if(tab==='temp')aimTemp()},3000);

 // ---------- GCode Viewer: current layer on the bed, renderer options, layer slider, orb on the nozzle ----------
 let tp={path:null,tag:null,key:null,index:0,layers:0,segs:[],travel:[],retracts:[],prev:[],head:null,box:null,lbox:null,z:null},tpBusy=false,manual=null,manualFor=null;
 const vopt=k=>!!root.querySelector(`[data-vopt="${k}"]`)?.checked;
 async function pollToolpath(){
   const f=L?.file;let again=false;
   if(tp.path&&(tp.path!==f?.path||tp.sig!==f?.sig))clearViewer(f?.path?'Reading '+(f.name||f.path)+'…':'No file selected');   // even while a request is out
   if(tpBusy)return;
   if(!f?.path||f.origin!=='local'||!/\.(gcode|gco|g)$/i.test(f.path)){clearViewer(f?.path?'Only local G-code is shown':'No file selected');return}
   tpBusy=true;
   try{const sync=vopt('sync');
     if(tp.path!==f.path||tp.sig!==f.sig){clearViewer('Reading '+f.name+'…');$('gFile').textContent=f.name+' (reading…)';
       const fk=f.path+'|'+f.sig;if(fk!==manualFor){manualFor=fk;manual=sync?null:0}}   // same file after an error: keep Rick's layer
     const gen=tpGen;
     if(!sync&&manual==null)manual=tp.index||0;
     const layer=sync?'':manual,wantPrev=vopt('prev');
     const d=await getj('toolpath','&path='+encodeURIComponent(f.path)+'&pos='+(L.progress?.filepos||0)+'&layer='+layer+'&prev='+(vopt('prev')?1:0)+'&sig='+encodeURIComponent(f.sig||'')+'&have='+encodeURIComponent(tp.path===f.path&&tp.tag?tp.tag:''));
     if(gen!==tpGen||L?.file?.path!==f.path||L?.file?.origin!=='local'||L?.file?.sig!==f.sig||d.sig!==f.sig)return;   // cleared or changed while reading
     // The reply must answer what is wanted now: same sync mode, same manual layer (kept in range), and full data
     // unless it is the drawing already shown. Otherwise ask again at once, once the page is still open.
     if(!sync&&d.layers&&manual!=null&&manual>d.layers-1)manual=d.layers-1;
     if(vopt('sync')!==sync||vopt('prev')!==wantPrev||(!sync&&manual!==layer&&manual!==(d.index||0))||(!d.segs&&d.tag!==tp.tag)){again=true;return}
     if(d.segs){tp.segs=d.segs;tp.travel=d.travel||[];tp.retracts=d.retracts||[];tp.prev=d.prev||[]}
     Object.assign(tp,{path:f.path,sig:f.sig,tag:d.tag||null,key:d.key,index:d.index||0,layers:d.layers,head:d.head,box:d.box,lbox:d.lbox,z:d.z,headLayer:d.headLayer});
     $('gFile').textContent=f.name;$('gLayer').textContent=(d.layers?(d.index+1)+' of '+d.layers:'no extrusion')+(d.partial?' · partial (file too large to draw whole)':'')+(d.thinned?' · thinned (layer too dense to draw every move)':'');$('gZ').textContent=d.z!=null?d.z+' mm':'-';
     $('gHead').textContent=d.head?'X '+d.head[0].toFixed(1)+'  Y '+d.head[1].toFixed(1):'-';
     $('gSize').textContent=d.box?(d.box[2]-d.box[0]).toFixed(1)+' × '+(d.box[3]-d.box[1]).toFixed(1)+' mm':'-';
     $('lSlider').max=Math.max(0,(d.layers||1)-1);$('lSlider').value=d.index||0;
     drawBed();

   }catch(e){if(L?.file?.path===f.path&&L?.file?.origin===f.origin&&L?.file?.sig===f.sig)clearViewer((f.name||'')+' · '+e.message)}
   finally{tpBusy=false;if(again&&host.isConnected)setTimeout(pollToolpath,0)}
 }
 let tpGen=0;
 function clearViewer(msg){tpGen++;tp={path:null,sig:null,tag:null,key:null,index:0,layers:0,segs:[],travel:[],retracts:[],prev:[],head:null,box:null,lbox:null,z:null};
   $('gFile').textContent=msg;['gLayer','gZ','gHead','gSize'].forEach(id=>$(id).textContent='-');$('lSlider').max=0;drawBed()}
 function drawBed(){
   const c=$('bed'),r=c.getBoundingClientRect(),dpr=window.devicePixelRatio||1;if(!r.width)return;
   c.width=Math.round(r.width*dpr);c.height=Math.round(r.height*dpr);
   const x=c.getContext('2d'),bx=CFG?.printer?.bedX||220,by=CFG?.printer?.bedY||220;
   // view window in mm: the bed, or the model (zoom), or the bed centred on the model (center)
   let v=[0,0,bx,by];const box=tp.box;
   if(box&&vopt('zoom')){const m=Math.max(box[2]-box[0],box[3]-box[1])*.08+2;v=[box[0]-m,box[1]-m,box[2]+m,box[3]+m]}
   else if(box&&vopt('center')){const cx=(box[0]+box[2])/2,cy=(box[1]+box[3])/2;v=[cx-bx/2,cy-by/2,cx+bx/2,cy+by/2]}
   const s=Math.min(c.width/(v[2]-v[0]),c.height/(v[3]-v[1])),ox=(c.width-(v[2]-v[0])*s)/2,oy=(c.height-(v[3]-v[1])*s)/2;
   const P=(mx,my)=>[ox+(mx-v[0])*s,c.height-oy-(my-v[1])*s];
   x.fillStyle='#000';x.fillRect(0,0,c.width,c.height);
   const [b0x,b0y]=P(0,0),[b1x,b1y]=P(bx,by);x.fillStyle='#050d13';x.fillRect(b0x,b1y,b1x-b0x,b0y-b1y);
   x.strokeStyle='#14303d';x.lineWidth=1;const gstep=s*10>18?10:50;
   for(let g=0;g<=bx;g+=gstep){const [a1,a2]=P(g,0),[,a3]=P(g,by);x.beginPath();x.moveTo(a1,a2);x.lineTo(a1,a3);x.stroke()}
   for(let g=0;g<=by;g+=gstep){const [a1,a2]=P(0,g),[a3]=P(bx,g);x.beginPath();x.moveTo(a1,a2);x.lineTo(a3,a2);x.stroke()}
   x.strokeStyle='#2c4a5a';x.strokeRect(b0x,b1y,b1x-b0x,b0y-b1y);
   const lines=(arr,color,w,dash)=>{if(!arr?.length)return;x.strokeStyle=color;x.lineWidth=w*dpr;x.setLineDash(dash||[]);x.beginPath();
     for(let i=0;i+3<arr.length;i+=4){const [a1,a2]=P(arr[i],arr[i+1]),[a3,a4]=P(arr[i+2],arr[i+3]);x.moveTo(a1,a2);x.lineTo(a3,a4)}x.stroke();x.setLineDash([])};
   if(vopt('prev'))lines(tp.prev,'#2a5566',1.2);
   if(vopt('moves'))lines(tp.travel,'#3f6dcc',1,[4*dpr,4*dpr]);
   lines(tp.segs,'#5fd8ff',1.6);
   if(vopt('retracts')&&tp.retracts?.length){x.fillStyle='#ffcf77';for(let i=0;i+1<tp.retracts.length;i+=2){const [a1,a2]=P(tp.retracts[i],tp.retracts[i+1]);x.beginPath();x.arc(a1,a2,2.6*dpr,0,7);x.fill()}}
   const rect=(b,color)=>{if(!b)return;const [a1,a2]=P(b[0],b[1]),[a3,a4]=P(b[2],b[3]);x.strokeStyle=color;x.lineWidth=1.2*dpr;x.setLineDash([6*dpr,4*dpr]);x.strokeRect(a1,a4,a3-a1,a2-a4);x.setLineDash([])};
   if(vopt('bbox'))rect(tp.box,'#ffcf77');if(vopt('lbox'))rect(tp.lbox,'#84f7da');
   const show=tp.head&&JOBRUN(L?.state)&&(tp.headLayer==null||tp.headLayer===tp.index),orb=$('orbG');
   if(show){const [hx,hy]=P(tp.head[0],tp.head[1]);x.fillStyle='#ff7a2f';x.beginPath();x.arc(hx,hy,7*dpr,0,7);x.fill();
     aim(orb,r.left+hx/dpr,r.top+hy/dpr)}else aim(orb);
 }
 all('[data-vopt]').forEach(c=>c.onchange=()=>{if(c.dataset.vopt==='sync')manual=c.checked?null:tp.index;if(c.dataset.vopt==='prev')tp.tag=null;c.dataset.vopt==='sync'||c.dataset.vopt==='prev'?pollToolpath():drawBed()});
 const goLayer=i=>{if(!tp.layers)return;manual=Math.max(0,Math.min(tp.layers-1,i));const s=root.querySelector('[data-vopt="sync"]');if(s.checked)s.checked=false;tp.tag=null;pollToolpath()};
 $('lSlider').oninput=()=>goLayer(Number($('lSlider').value));const curLayer=()=>vopt('sync')||manual==null?tp.index:manual;
 $('lPrev').onclick=()=>goLayer(curLayer()-1);$('lNext').onclick=()=>goLayer(curLayer()+1);
 const ro=new ResizeObserver(()=>{if(tab==='gcode')drawBed()});ro.observe($('bed'));

 // ---------- Terminal ----------
 let termSeq=0,termLines=[],termBusy=false,termBoot=null,termDown='';var termLocked=false;   // var: read by the state painter above
 async function pollTerm(){
   if(termBusy)return;termBusy=true;
   try{let d=await getj('terminal','&since='+termSeq);
     if(d.boot!==termBoot||d.seq<termSeq){termLines=[];termSeq=0;termBoot=d.boot;d=await getj('terminal','&since=0')}   // new bridge: read from the start
     termLocked=!!d.locked;if(termLocked)$('cmdSend').disabled=!isCutoff({op:'gcode',command:$('cmd').value});   // final check 3: heater-off still goes
     termDown=d.locked||d.connected?'':'— terminal link down; reconnecting —';
     if(d.locked){$('term').textContent=d.locked;return}
     termDown=d.connected?'':'— terminal link down; reconnecting —';
     termLines.push(...d.lines.filter(l=>l[0]>termSeq).map(l=>l[1]));termSeq=d.seq;termLines=termLines.slice(-400);paintTerm()}
   catch{termDown='— no answer from Biggy; terminal paused —';paintTerm()}
   finally{termBusy=false}
 }
 function paintTerm(){const hide=$('termTemps').checked,re=/(^(Recv|<<<):?\s*(ok\s*)?T:)|(^(Send|>>>):?\s*M105)/i,t=$('term');
   t.textContent=termLines.filter(l=>!hide||!re.test(l)).concat(termDown?[termDown]:[]).join('\n');if($('termScroll').checked)t.scrollTop=t.scrollHeight}

 // ---------- Camera ----------
 function camNext(){
   if(!dialog.open)return;const wait=CFG?.webcam?.refreshMs||700;
   if(tab!=='control'||document.hidden||!studio.hidden){setTimeout(camNext,1500);return}
   const img=$('cam');img.onload=()=>{$('camNote').hidden=true;setTimeout(camNext,wait)};img.onerror=()=>{$('camNote').hidden=false;setTimeout(camNext,5000)};
   img.src='/api/biggy/printer/camera?t='+Date.now();
 }

 // ---------- tabs and controls ----------
 let tab='temp',step=null;              // the saved jog step; jog waits until it is known or Rick picks one
 all('[data-tab]').forEach(a=>a.onclick=()=>{tab=a.dataset.tab;all('[data-tab]').forEach(x=>x.setAttribute('aria-pressed',String(x===a)));all('[data-pane]').forEach(p=>p.hidden=p.dataset.pane!==tab);
   if(tab==='temp')drawGraph();if(tab==='gcode'){drawBed();pollToolpath()}if(tab==='term')pollTerm();if(tab==='lapse')pollSetup()});
 $('autoConn').onchange=()=>$('autoConn').dataset.dirty='1';$('saveConn').onchange=paint;$('connRefresh').onclick=pollSetup;$('filesRefresh').onclick=pollSetup;$('fsearch').oninput=paintFiles;
 $('connBtn').onclick=()=>{if(linked()){if(confirm('Disconnect VULCAN from VulcanPrint?'))post({op:'disconnect'},'Disconnected.')}
   else{const b=$('baud').value;delete $('autoConn').dataset.dirty;post({op:'connect',port:$('port').value,baudrate:b==='AUTO'?'AUTO':Number(b),profile:$('profile').value,save:$('saveConn').checked,autoconnect:$('autoConn').checked},'Connecting…')}};
 $('printBtn').onclick=()=>{const f=L?.file;if(!f?.sig){say('Selected file unknown. Refresh before printing.',true);return}
   if(f.path&&f.origin==='local'&&confirm('Print '+f.path+' on VULCAN?'))post({op:'print',path:f.path,origin:'local',sig:f.sig},'Print started.')};
 const jobId=()=>({origin:L?.file?.origin??null,path:L?.file?.path??null,date:L?.file?.date??null,printTime:L?.progress?.printTime??null,seenAt:L?.at??null,run:L?.run??null});
 $('pauseBtn').onclick=()=>{const p=/^Paused/.test(L?.state||'');post({op:'job',action:p?'resume':'pause',...jobId()},p?'Resuming.':'Pausing.')};
 $('cancelBtn').onclick=()=>{if(confirm('Cancel the print of '+(L?.file?.path||'the current job')+' on VULCAN?'))post({op:'job',action:'cancel',...jobId()},'Cancelling.')};
 all('[data-step]').forEach(b=>b.onclick=()=>{const i=$(b.dataset.step==='tool'?'tT':'bT');
   if(String(i.value).trim()===''&&(i.dataset.unk||i.dataset.dirty)){say('Type a temperature first.',true);return}   // blank counts as 0 only when the target is known off
   i.dataset.dirty='1';i.value=Math.max(0,Math.min(Number(i.max),(Number(i.value)||0)+Number(b.dataset.d)))});
 all('[data-set]').forEach(b=>b.onclick=()=>{const heater=b.dataset.set,i=$(heater==='tool'?'tT':'bT'),off=b.hasAttribute('data-off'),raw=String(i.value).trim(),v0=off?0:Number(raw);
   if(!off&&(raw===''||!Number.isFinite(v0)||v0<1)){say('Enter a target temperature, or use Off.',true);return}
   const v=off?0:Math.round(v0);        // whole degrees, as sent and as VulcanPrint gets them
   if(v>0&&!confirm('Heat the '+(heater==='tool'?'nozzle':'bed')+' to '+v+' °C?'))return;delete i.dataset.dirty;post({op:'temp',heater,value:v},(heater==='tool'?'Tool':'Bed')+' target '+(v?v+' °C':'off')+'.')});
 ['tT','bT'].forEach(id=>$(id).oninput=()=>$(id).dataset.dirty='1');
 // Presets and Cool down set both heaters in one request, so neither can be dropped.
 function presetClick(e){const [t,bd]=e.currentTarget.dataset.preset.split(',').map(Number);if((t>0||bd>0)&&!confirm('Set nozzle '+(t||'off')+(t?' °C':'')+' and bed '+(bd||'off')+(bd?' °C':'')+'?'))return;
   ['tT','bT'].forEach(id=>delete $(id).dataset.dirty);post({op:'temps',tool:t,bed:bd},t||bd?'Targets: nozzle '+(t?t+' °C':'off')+', bed '+(bd?bd+' °C':'off')+'.':'Heaters off.')}
 all('[data-stepsize]').forEach(b=>b.onclick=()=>{step=Number(b.dataset.stepsize);stepPicked=true;all('[data-stepsize]').forEach(x=>x.setAttribute('aria-pressed',String(x===b)))});
 all('[data-jog]').forEach(b=>b.onclick=()=>{if(step==null){say('Settings still loading. Pick a step size or wait.',true);return}const [axis,sign]=b.dataset.jog.split(','),d=(axis==='z'?Math.min(step,10):step)*Number(sign);post({op:'jog',axis,distance:d},axis.toUpperCase()+' '+(d>0?'+':'')+d+' mm.')});
 all('[data-home]').forEach(b=>b.onclick=()=>post({op:'home',axes:b.dataset.home.split(',')},'Homing '+b.dataset.home.toUpperCase().replace(/,/g,'')+'.'));
 all('[data-ext]').forEach(b=>b.onclick=()=>{const n=Number($('eLen').value);if(!Number.isFinite(n)||n<1||n>50){say('Extrusion length must be 1 to 50 mm.',true);return}const v=n*Number(b.dataset.ext);post({op:'extrude',amount:v},(v>0?'Extrude ':'Retract ')+Math.abs(v)+' mm.')});
 root.querySelector('[data-motors]').onclick=()=>post({op:'motors_off'},'Motors off.');
 all('[data-fan]').forEach(b=>b.onclick=()=>post({op:'fan',on:b.dataset.fan==='1'},b.textContent+'.'));
 $('feed').oninput=()=>$('feedV').textContent=$('feed').value+'%';$('flow').oninput=()=>$('flowV').textContent=$('flow').value+'%';
 all('[data-rate]').forEach(b=>b.onclick=()=>{const op=b.dataset.rate,v=Number($(op==='feedrate'?'feed':'flow').value);post({op,factor:v,job:JOBRUN(L?.state)?jobId():null},(op==='feedrate'?'Feed':'Flow')+' rate '+v+'%.')});
 const sendCmd=()=>{const c=$('cmd').value.trim();if(!c)return;post({op:'gcode',command:c},'Sent '+c+'.').then(ok=>{if(ok)$('cmd').value='';pollTerm()})};
 $('cmdSend').onclick=sendCmd;$('cmd').onkeydown=e=>{if(e.key==='Enter')sendCmd()};$('cmd').oninput=()=>paint();$('termTemps').onchange=paintTerm;
 $('lapseMode').selectedIndex=-1;                 // no mode shown until VulcanPrint's answer
 $('eLen').value='';$('eLen').addEventListener('input',()=>$('eLen').dataset.dirty='1');   // filled from the saved settings
 const lnum=id=>{const v=String($(id).value).trim();return v===''?null:Number(v)};   // empty is refused by the server, never 0
 let lapseEdit=0;['lapseMode','lapseFps','lapsePost','lapseInt'].forEach(id=>$(id).oninput=()=>{lapseEdit++;$('lapseMode').dataset.dirty='1';$('lapseInt').hidden=$('lapseIntL').hidden=$('lapseMode').value!=='timed'});
 $('lapseSave').onclick=async()=>{const seen=lapseEdit;if(await post({op:'timelapse_config',type:$('lapseMode').value,fps:lnum('lapseFps'),postRoll:lnum('lapsePost'),interval:lnum('lapseInt')},'Timelapse settings saved.')&&seen===lapseEdit)delete $('lapseMode').dataset.dirty};
 $('upBtn').onclick=()=>$('upFile').click();
 $('upFile').onchange=async()=>{const f=$('upFile').files[0];$('upFile').value='';if(!f)return;
   if(!/\.(gcode|gco|g)$/i.test(f.name)){say('G-code files only (.gcode, .gco, .g).',true);return}
   uploading=true;$('upBtn').disabled=true;say('Uploading '+f.name+'…');
   try{const r=await fetch(VAPI+'/upload?name='+encodeURIComponent(f.name),{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/octet-stream',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:f,signal:AbortSignal.timeout(300000)});
     const d=await r.json().catch(()=>null);if(!d){say('No readable answer from VulcanPrint; the upload may have finished. Check the file list.',true);return}
     say(r.ok&&d.accepted?'Uploaded '+(d.name||f.name)+'.':(d.error||'Upload failed.'),!(r.ok&&d.accepted))}
   catch{say('No answer from VulcanPrint; the upload may have finished. Check the file list.',true)}finally{uploading=false;$('upBtn').disabled=false;pollSetup()}};

 // K8 power (Rick 11:04): the K8 is headless. The server refuses while a job runs.
 $('power').onclick=e=>{e.stopPropagation();$('powerMenu').hidden=!$('powerMenu').hidden};
 root.addEventListener('click',()=>{$('powerMenu').hidden=true});
 all('[data-host]').forEach(b=>b.onclick=async()=>{
   const action=b.dataset.host,label=action==='shutdown'?'Shut down':'Restart';
   if(JOBRUN(L?.state)){say('VULCAN is busy. Finish or cancel the job first.',true);return}
   if(!confirm(label+' the K8 (VulcanPrint and camera)?'+(action==='shutdown'?'\nIt stays off until its power button is pressed.':'')))return;
   say(label+' sent…');
   const flags={force:false,force_heat:false};
   const send=()=>fetch('/api/biggy/printer/host',{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:JSON.stringify({action,confirm:true,...flags}),signal:AbortSignal.timeout(25000)});
   try{let r=await send(),d=await r.json().catch(()=>({}));
     for(let i=0;i<2&&r.status===409&&d.needs_force;i++){   // each unknown is confirmed on its own
       const k=d.needs_force==='heat'?'force_heat':'force';if(flags[k])break;
       if(!confirm((d.error||'The state is unknown.')+'\n'+label+' the K8 anyway?')){say('Nothing was sent.');return}
       flags[k]=true;r=await send();d=await r.json().catch(()=>({}))}
     say(r.ok&&d.accepted?(action==='shutdown'?'K8 shutting down.':'K8 restarting. Back in about two minutes.'):(d.error||'K8 did not answer.'),!(r.ok&&d.accepted))}
   catch{say('K8 did not answer.',true)}});

 // ---------- projects → Design & review (Rick 11:12: pulldown + New design; design comes before printing) ----------
 const MODELS='/api/biggy/printer/models';let heads={},dispose=null,opening=false;
 async function reloadProjects(){const box=$('proj');
   try{const r=await fetch(MODELS,{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(10000)});if(!r.ok)throw 0;const rows=(await r.json()).models;heads={};
     box.replaceChildren(new Option(rows.length?'Projects':'No projects yet',''),...rows.map(x=>{heads[x.name]=x.head;return new Option(x.name+'  ·  R'+x.head,x.name)}))}
   catch{box.replaceChildren(new Option('Projects unavailable',''))}box.value=''}
 async function enter(name='',revision=0){
   if(opening)return;opening=true;
   function leave(){dispose?.();dispose=null;studio.hidden=true;page.hidden=false;dialog.oncancel=null;reloadProjects();pollLive();dialog.scrollTop=0;$('create').focus()}
   try{const {mountDesign}=await import('/static/ender-design.js?v=20261217-forge9');if(!dialog.open)return;
     page.hidden=true;studio.hidden=false;dialog.scrollTop=0;dispose=mountDesign(studio,dialog,name,revision,leave)}
   catch(e){leave();say('Design pane unavailable. '+e.message,true)}finally{opening=false}
 }
 $('proj').onchange=()=>{const n=$('proj').value;if(n)enter(n,heads[n]||0)};$('create').onclick=()=>enter();
 $('exit').onclick=()=>window.__vulcanClose?.();

 // ---------- run ----------
 const ticks=[setInterval(()=>{if(!document.hidden&&studio.hidden)pollLive()},2000),
   setInterval(()=>{if(!document.hidden&&studio.hidden)pollSetup()},15000),
   setInterval(()=>{if(!document.hidden&&tab==='term'&&studio.hidden)pollTerm()},1500),
   setInterval(()=>{if(!document.hidden&&tab==='gcode'&&studio.hidden)pollToolpath()},3000),focusTick];
 // Biggy works the page through window.BiggyVulcan while it is open (voice tool vulcan, Rick 2026-12-15 05:29). Every
 // action goes through post(), the same request the buttons send, so the server's gates (commissioning, Lockout, idle,
 // ranges) decide it. Biggy can lock VULCAN out but never enable it: that is Rick's PIN, at the panel.
 const ACTS=['connect','disconnect','select','print','job','temps','temp','home','jog','extrude','fan','motors_off','feedrate','flowrate'];
 const base=x=>String(x).toLowerCase().split('/').pop().replace(/\.(gcode|gco|g)$/,'');
 // A file Rick named, resolved on the page against the whole list (review 79): exact path or name, else every word.
 const findFile=q=>{const files=S?.files||[];const s=String(q||'').toLowerCase().trim().replace(/\.(gcode|gco|g)$/,'');if(!s)return {why:'Which file?'};
   let hits=[];
   if(!/\.(gcode|gco|g)\s*$/i.test(String(q||''))){hits=files.filter(f=>f.path.toLowerCase()===s||base(f.path)===s);if(hits.length===1)return {f:hits[0],exact:true}}   // review 108: never for a name with an extension
   // review 106/107: a name given with its extension is exact (path or file name, extension included): a missing file is
   // never replaced by a near match or by the same name with another extension
   if(/\.(gcode|gco|g)\s*$/i.test(String(q||''))){const e=String(q).toLowerCase().trim();
     const ex=files.filter(f=>f.path.toLowerCase()===e||f.path.toLowerCase().split('/').pop()===e);
     if(ex.length===1)return {f:ex[0],exact:true};if(!ex.length)return {why:"I don't see "+String(q).trim()+' on VulcanPrint.'};
     return {why:'More than one file is named '+String(q).trim()+': '+ex.slice(0,4).map(f=>f.path).join(', ')+'. Which one?'}}
   const words=s.split(/[\s_\-./]+/).filter(Boolean);if(!words.length)return {why:'Which file?'};hits=files.filter(f=>words.every(w=>f.path.toLowerCase().includes(w)));
   if(hits.length===1)return {f:hits[0]};if(!hits.length)return {why:"I don't see a file like "+q+' on VulcanPrint.'};
   return {why:'More than one file fits: '+hits.slice(0,4).map(f=>f.path.split('/').pop()).join(', ')+'. Which one?'}};
 let readyP=null,jobSeq=0;const jobMap=new Map();
 // a short token for the print Biggy read (review 80: the full identity made requests too long for the voice door)
 const jobNonce=Math.random().toString(36).slice(2,7);   // review 101: tokens are this opening's own
 const jobToken=()=>{const t='j'+jobNonce+(++jobSeq);jobMap.set(t,jobId());while(jobMap.size>20)jobMap.delete(jobMap.keys().next().value);return t};
 window.BiggyVulcan={
   // Compact on purpose: the voice door carries at most 2,000 characters back (review 79). Files come only from files().
   // review 92: a failed read is not Offline: VULCAN may still be printing. Unreachable says only that it can't be read.
   state:()=>(!L&&!Lloc)?{state:'Unreachable',unreachable:true}:(!L&&Lloc)?{state:'Unreachable',unreachable:true,lockout:Lloc.lockout,cutoff:Lloc.cutoff,commissioned:!!Lloc.commissioned,commissionedEnv:!!Lloc.commissionedEnv}:L&&{state:L.state,connection:L.connection.state,file:L.file?.name||null,progress:L.progress,estimated:L.estimated,
     // review 92: live polling stops while Design & Review is open; a reading older than 6 s is not current
     temps:L.temps,tempFresh:!!L.tempFresh&&Date.now()-liveAt<=6000,readingAge:Math.round((Date.now()-liveAt)/1000),commissioned:L.commissioned,commissionedEnv:L.commissionedEnv,lockout:L.lockout?{engaged:L.lockout.engaged}:null,
     cutoff:L.cutoff||null,job:JOBRUN(L.state)?jobToken():null,fileCount:S?.files?S.files.length:null,
     presets:(CFG?.presets||[]).map(p=>({name:p.name,tool:p.tool,bed:p.bed})),busy:busyPost},
   files:(room=900)=>{if(!S?.files)return null;const out=[];let n=0;for(const f of S.files){const b=f.path.split('/').pop();if(n+b.length+2>room)break;out.push(b);n+=b.length+2}return {names:out,total:S.files.length}},
   ready:()=>readyP||(readyP=new Promise(done=>{const t0=Date.now(),tick=()=>{if((L&&S)||Date.now()-t0>10000||!dialog.open)return done();setTimeout(tick,250)};tick()})),
   async act(body){
     body=Object.assign({},body);const op=String(body.op||''),asked=body._asked;   // final check: kept through every rebuild below
     if(op==='lockout'){if(body.engage!==true)return {done:false,said:'Only Rick enables VULCAN, with his PIN in Settings > Lockout.'};
       const r=await fetch(VAPI,{method:'POST',credentials:'same-origin',headers:{'Content-Type':'application/json',...(tok()?{'X-Hermes-CSRF-Token':tok()}:{})},body:JSON.stringify({op:'lockout',engage:true,confirm:true}),signal:AbortSignal.timeout(20000)}).catch(()=>null);
       const d=r?await r.json().catch(()=>({})):{};pollLive();return {done:!!(r&&r.ok&&d.accepted),said:r&&r.ok&&d.accepted?'Locked out.':(d.error||'No answer from VULCAN.')}}
     if(!ACTS.includes(op))return {done:false,said:'That is not a VULCAN action.'};
     if(isCutoff(body))return await cutoffPost(body,true);
     if(busyPost)return {done:false,said:'VULCAN is busy with the last command.'};
     if(op==='select'||op==='print'){if(!S?.files)return {done:false,said:'The file list is still loading.'};const m=findFile(body.query);if(!m.f)return {done:false,said:m.why};
       if(op==='print'&&!m.exact)return {done:false,said:'Do you mean '+m.f.path.split('/').pop()+'? Say its full name and I will print it.'};   // final check 3
       body={op,path:m.f.path,sig:m.f.sig,...(op==='print'?{origin:'local'}:{})}}
     // job control acts on the print Biggy read, never one that took its place since (review 79)
     if(op==='job'){const id=jobMap.get(String(body.ident||''));if(!id)return {done:false,said:'Read the print first.'};
       body={op,action:body.action,...id}}
     // rates bind to the print Biggy read too (review 80); none read means he asked while VULCAN was idle
     if(op==='feedrate'||op==='flowrate'){const id=body.ident?jobMap.get(String(body.ident)):null;if(body.ident&&!id)return {done:false,said:'Read the print first.'};
       body={op,factor:body.factor,job:id||null}}
     if(Number.isFinite(asked))body._asked=asked;
     return await postFull(body,'',true)}};
 dialog.onclose=()=>{settingsInert(false);ticks.forEach(clearInterval);ro.disconnect();window.removeEventListener('keydown',onKey,true);dispose?.();dialog.remove();window.BiggyVulcan=null;
   if(window.__vulcanClose&&!document.getElementById('biggyFleetDesktop'))document.body.classList.remove('argus-fleet-desktop-active');
   window.__vulcanClose=null;trigger?.focus?.()};
 const loadSettings=()=>{if(setLoads)return setQ;setLoads++;     // one read waiting is enough
   return setQueue(()=>fetch(VAPI+'?part=settings',{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(8000)}).then(r=>r.ok?r.json():null).then(c=>{if(c){distrustSaid=false;offerSettings(c)}else distrustSettings()}).catch(distrustSettings).finally(()=>setLoads--))};
 // No answer about the file: values that came from it stop counting until a read succeeds again.
 let distrustSaid=false;               // said once per run of failed reads, so a command's result is not overwritten
 function distrustSettings(){let cleared=false;if(CFG)CFG._ctime=-1;   // the next good read is applied again
   if(!stepPicked&&step!=null){step=null;all('[data-stepsize]').forEach(x=>x.setAttribute('aria-pressed','false'));cleared=true}
   if(!$('eLen').dataset.dirty&&$('eLen').value!==''){$('eLen').value='';cleared=true}
   if(cleared||(!CFG&&!distrustSaid))distrustSaid=true,say('VULCAN settings could not be read'+(CFG?'. Pick a jog step and extrude length.':'; retrying every 15 s. Pick a jog step and extrude length to move now.'),true)}
 loadSettings();ticks.push(setInterval(()=>{if(!document.hidden)loadSettings()},15000));   // Smedley's own file: no K8 needed
 pollLive().then(pollSetup);loadHistory();reloadProjects();camNext();
}
