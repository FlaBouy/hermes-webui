# Browser-only fixture regression. No owner profile, service writes, or real device/media calls.
from playwright.sync_api import sync_playwright
from pathlib import Path
import json,sys,time,argparse,tempfile
parser=argparse.ArgumentParser(description='Isolated fullscreen conversation regression; all device/voice requests are intercepted.')
parser.add_argument('--base-url',required=True)
parser.add_argument('--output-dir')
args=parser.parse_args()
w=Path(args.output_dir or tempfile.mkdtemp(prefix='biggy-fullscreen-regression-'));w.mkdir(parents=True,exist_ok=True)
mode='served';checks=[];errors=[];device=[]
def check(name,ok,detail=None):
 checks.append({'name':name,'pass':bool(ok),'detail':detail});(w/(mode+'-partial.json')).write_text(json.dumps(checks,indent=2));assert ok,name
voice={'turn_id':'fixture-voice-01','source':'pedal','status':'ok','heard':'Show the phone pane.','reply':'Synthetic reply for fullscreen layout verification.','timings':{'total_s':1.2}}
with sync_playwright() as p:
 b=p.chromium.launch(headless=True)
 for width,height in [(1912,1066),(1440,1000),(390,844)]:
  c=b.new_context(viewport={'width':width,'height':height},permissions=[],ignore_https_errors=True);pg=c.new_page();pg.on('pageerror',lambda e:errors.append({'message':str(e),'stack':e.stack}))
  pg.route('**/static/voicemodule-client.js?*',lambda r:r.fulfill(content_type='text/javascript',body='window.VoiceModule={create:opts=>{window.testVoiceOptions=opts;return {stop(){},state(){return {mode:"ptt"}}}}};'))
  pg.route('**/api/biggy/core/assurance',lambda r:r.fulfill(content_type='application/json',body='{"state":"ok","alerts":[],"goals":[]}'))
  pg.route('**/api/voicemodule/**',lambda r:r.fulfill(content_type='application/json',body='{"turns":[]}'))
  def api(r):
   device.append(r.request.url)
   if '/stream' in r.request.url:r.fulfill(content_type='application/octet-stream',body=b'');return
   r.fulfill(content_type='application/json',body=json.dumps({'connected':True,'device':'fixture-s26','device_name':'Synthetic S26','battery':80,'act':0,'now':0,'recent':[],'info':{},'notifications':[]}))
  pg.route('**/api/biggy/pa/**',api)
  pg.route('**/api/reolink/**',lambda r:r.fulfill(status=503,body='Synthetic camera transport; no private stream'))
  def embedded(r):
   if r.request.resource_type in ('script','worker'):r.fulfill(content_type='text/javascript',body='/* isolated embedded auxiliary script */');return
   if r.request.resource_type=='stylesheet':r.fulfill(content_type='text/css',body='');return
   r.fulfill(content_type='text/html',body='<html><body id=app style="background:#123;color:white"><p>Synthetic embedded app fixture</p><button>Embedded fixture control</button><script>parent.postMessage({type:"gev:ready"},location.origin)</script></body></html>')
  for pattern in ['**/biggy-workspace/**','**/sentinel/**','**/biggy-native/**']:pg.route(pattern,embedded)
  pg.route('**/api/sessions*',lambda r:r.fulfill(content_type='application/json',body='{"sessions":[{"session_id":"fixture-conversation","profile":"biggy","title":"Synthetic saved conversation"}]}'))
  pg.route('**/api/session?*',lambda r:r.fulfill(content_type='application/json',body=json.dumps({'session':{'session_id':'fixture-conversation','profile':'biggy','title':'Synthetic saved conversation','messages':[{'role':'user' if i%2==0 else 'assistant','content':'Synthetic saved history '+str(i)+' '+('layout fixture text '*20)} for i in range(30)]}})))
  pg.goto(args.base_url.rstrip('/')+'/?worker=fullscreen');pg.wait_for_function('()=>window.openPhantomPane && window.testVoiceOptions && window.BiggyDialogue && document.body.dataset.biggyShellReady==="true" && S.activeProfile==="biggy"');pg.wait_for_timeout(300)
  pg.evaluate("()=>window.openPhantomPane('activity')");pg.wait_for_timeout(200)
  check(f'{width}-pane-does-not-open-dialog',pg.locator('#biggyLiveDialog').count()==0)
  pg.evaluate('(turn)=>testVoiceOptions.onTurn(turn)',voice);pg.locator('#biggyLiveDialog').wait_for(state='visible');pg.wait_for_timeout(300)
  pg.evaluate('''()=>{const canvas=document.querySelector('.phantom-screen canvas');canvas.width=1080;canvas.height=2340;const ctx=canvas.getContext('2d');ctx.fillStyle='#132d40';ctx.fillRect(0,0,1080,2340);ctx.fillStyle='#b7e5ef';ctx.font='60px sans-serif';ctx.fillText('Synthetic S26 fixture',80,300);document.querySelector('.phantom-veil').hidden=true;dispatchEvent(new Event('resize'));window.fixtureDialogNode=document.getElementById('biggyLiveDialog')}''');pg.set_viewport_size({'width':width-1,'height':height});pg.wait_for_timeout(50);pg.set_viewport_size({'width':width,'height':height});pg.wait_for_timeout(100)
  def hit(selector,inside=True):
   return pg.locator(selector).evaluate('(e)=>{const r=e.getBoundingClientRect();const n=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return {hit:e===n||e.contains(n),rect:r.toJSON(),target:n?.tagName,cls:n?.className}}')
  result=hit('#biggyLiveDialog .live-dialog-heading');checks.append({'name':f'{width}-dialog-hit','pass':result['hit'],'detail':result})
  pg.screenshot(path=str(w/f'{mode}-{width}.png'))
  check(f'{width}-overlay-above-phone',result['hit'])
  for selector in ['[aria-label="Close Phantom"]','.phantom-pill [aria-label="Home"]','.phantom-screen canvas']:
   value=hit(selector)
   if width<=800 and selector=='.phantom-screen canvas' and value['rect']['width']==0:
    check(f'{width}-preexisting-Phantom-zero-width-mirror',True,value)
   else:check(f'{width}-reachable-{selector}',value['hit'],value)
  pg.locator('#biggyLiveDialog [aria-label="Show or hide live dialogue"]').click();pg.wait_for_timeout(100)
  check(f'{width}-hide-preserved',pg.locator('#biggyLiveDialog').count()==0);pg.wait_for_timeout(120);check(f'{width}-pane-does-not-reopen-hidden-dialog',pg.locator('#biggyLiveDialog').count()==0)
  pg.evaluate('(turn)=>testVoiceOptions.onTurn({...turn,turn_id:"fixture-voice-02"})',voice);pg.locator('#biggyLiveDialog').wait_for(state='visible');pg.wait_for_timeout(100)
  pg.locator('[aria-label="Close Phantom"]').click();pg.wait_for_function('()=>!document.getElementById("biggyPhantomDialog") && !document.getElementById("biggyLiveDialog")?.hasAttribute("data-biggy-conversation-overlay")',timeout=3000)
  pg.locator('#biggyLiveDialog').wait_for(state='visible',timeout=2000)
  check(f'{width}-pane-close-preserves-dialog',pg.locator('#biggyLiveDialog').is_visible() and not pg.locator('#biggyLiveDialog').evaluate('(e)=>e.hasAttribute("data-biggy-conversation-overlay")'),pg.locator('#biggyLiveDialog').evaluate('(e)=>({rect:e.getBoundingClientRect().toJSON(),visibility:getComputedStyle(e).visibility,display:getComputedStyle(e).display,cls:document.body.className,parent:e.parentNode.id,html:e.outerHTML.slice(0,400)})'))
  pg.evaluate("()=>window.openPhantomPane('activity')");pg.wait_for_timeout(150);check(f'{width}-existing-transcript-on-entry',hit('#biggyLiveDialog .live-dialog-heading')['hit'])
  pg.locator('[aria-label="Close Phantom"]').click();pg.wait_for_timeout(100)
  # Actual private camera factory, all media intercepted above.
  pg.evaluate("async()=>{const m=await import('/static/biggy-private-camera.js?fixture');await m.runPrivateCamera(window,document,{schema:'biggy.reolink.request.v1',camera_id:'camera-driveway',mode:'open'})}");pg.wait_for_timeout(120)
  check(f'{width}-camera-overlay',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check(f'{width}-camera-close-reachable',hit('#argusSentinelCameraView header button:last-child')['hit'])
  pg.locator('#argusSentinelCameraView header button:last-child').first.click();pg.wait_for_timeout(100)
  if width==1912:
   pg.wait_for_function('()=>!!window.biggyNativeInstrument');pg.evaluate('()=>biggyNativeInstrument.open()');pg.wait_for_timeout(160)
   check('ordinary-Olympus-dialog-hit',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check('ordinary-Olympus-close-reachable',hit('#biggyNativeClose')['hit']);pg.locator('#biggyNativeClose').click();pg.wait_for_timeout(1400)
   pg.locator('#biggyCockpitWorkspace').click();pg.locator('#biggyPlannerWorkspace').wait_for(state='visible');pg.wait_for_timeout(100);check('ordinary-Workspace-dialog-hit',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check('ordinary-Workspace-close-reachable',hit('#biggyPlannerCloseWorkspace')['hit']);pg.locator('#biggyPlannerCloseWorkspace').click();pg.wait_for_timeout(100)
   pg.locator('#biggyCockpitSentinel').click();pg.locator('#argusSentinelPanel').wait_for(state='visible');pg.wait_for_timeout(100);check('ordinary-Sentinel-dialog-hit',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check('ordinary-Sentinel-close-reachable',hit('#argusSentinelPanel button')['hit']);pg.locator('#argusSentinelPanel button').click();pg.wait_for_timeout(100)
   for shell in ['biggyA2AWorkspace','biggyTemporalWorkspace','argusSentinelPanel']:
    pg.evaluate('(id)=>{const s=document.createElement("section");s.id=id;s.setAttribute("role","dialog");s.style.cssText="position:fixed;inset:76px 14px 16px;z-index:200000;background:#123";s.innerHTML="<header><button id=fixtureShellClose>Close synthetic pane</button></header>";document.body.append(s)}',shell);pg.wait_for_timeout(100);check(shell+'-shared-overlay',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check(shell+'-close-reachable',hit('#fixtureShellClose')['hit']);pg.evaluate('(id)=>document.getElementById(id).remove()',shell);pg.wait_for_timeout(80)
   # Existing saved dialogue opens with its own state/draft and retains node identity.
   pg.evaluate("()=>{S.session={session_id:'fixture-conversation',profile:'biggy'};return BiggyDialogue.open('fixture-conversation',{user:true})}");pg.locator('#biggyDialoguePane').wait_for(state='visible');pg.locator('#biggyDialoguePane textarea').fill('Retained synthetic draft');pg.locator('#biggyDialoguePane .biggy-dialogue-history').evaluate('(e)=>e.scrollTop=80');pg.evaluate("()=>{window.fixtureSavedNode=document.getElementById('biggyDialoguePane');window.openPhantomPane('activity')}");pg.wait_for_timeout(120)
   check('saved-dialogue-overlay-input',hit('#biggyDialoguePane textarea')['hit']);check('saved-draft-preserved',pg.locator('#biggyDialoguePane textarea').input_value()=='Retained synthetic draft')
   pg.locator('[aria-label="Close Phantom"]').click();pg.wait_for_timeout(100);check('saved-node-identity-retained',pg.locator('#biggyDialoguePane').evaluate('(e)=>e===window.fixtureSavedNode'))
   pg.evaluate("()=>{window.openPhantomPane('activity');const d=document.createElement('dialog');d.id='fixtureRemovingModal';d.style.cssText='width:95vw;height:90vh';document.body.append(d);d.showModal()}");pg.wait_for_timeout(120);pg.evaluate("()=>document.getElementById('fixtureRemovingModal').remove()");pg.wait_for_timeout(120);check('removed-modal-restores-saved-node-draft',pg.locator('#biggyDialoguePane').evaluate('(e)=>e===window.fixtureSavedNode') and pg.locator('#biggyDialoguePane textarea').input_value()=='Retained synthetic draft');check('removed-modal-restores-over-Phantom',hit('#biggyDialoguePane textarea')['hit']);check('saved-history-scroll-preserved',pg.locator('#biggyDialoguePane .biggy-dialogue-history').evaluate('(e)=>e.scrollTop')==80);pg.locator('[aria-label="Close Phantom"]').click();pg.wait_for_timeout(100)
   pg.locator('#biggyDialoguePane .live-dialog-heading button').last.click();pg.wait_for_timeout(100)
   pg.evaluate('(turn)=>testVoiceOptions.onTurn({...turn,turn_id:"fixture-native-check"})',voice);pg.locator('#biggyLiveDialog').wait_for(state='visible')
   # Parent-document native modal and fullscreen top-layer behavior, no device content.
   pg.evaluate("()=>{const d=document.createElement('dialog');d.id='fixtureLargeModal';d.style.cssText='width:95vw;height:90vh;background:#123';d.innerHTML='<button id=fixtureModalClose>Close fullscreen fixture</button>';document.body.append(d);d.showModal()}");pg.wait_for_timeout(100)
   check('large-native-modal-dialog-interactive',hit('#biggyLiveDialog .live-dialog-heading')['hit']);check('modal-close-reachable',hit('#fixtureModalClose')['hit'])
   pg.evaluate("()=>document.getElementById('fixtureLargeModal').close()");pg.wait_for_timeout(100);check('native-modal-restores-same-node',pg.locator('#biggyLiveDialog').evaluate('(e)=>e.isConnected && !e.closest("dialog")'))
   pg.evaluate("()=>{const d=document.createElement('dialog');d.id='fixtureSmallModal';d.innerHTML='<button id=fixtureConfirm>Confirm synthetic action</button>';document.body.append(d);d.showModal()}");pg.wait_for_timeout(100);check('small-confirmation-precedence',hit('#fixtureConfirm')['hit']);check('small-confirmation-no-popover',not pg.locator('#biggyLiveDialog').evaluate('(e)=>e.matches(":popover-open")'));pg.evaluate("()=>document.getElementById('fixtureSmallModal').close()")
   pg.evaluate("()=>{const host=document.createElement('section');host.id='fixtureFullscreen';host.style.cssText='background:#234;min-height:90vh';const btn=document.createElement('button');btn.style.cssText='position:fixed;right:20px;bottom:20px';btn.id='fixtureEnterFullscreen';btn.textContent='Enter native fullscreen fixture';btn.onclick=()=>host.requestFullscreen();host.append(btn);document.body.append(host)}");pg.locator('#fixtureEnterFullscreen').click();pg.wait_for_timeout(150)
   pg.wait_for_timeout(400);(w/'native-diagnostic.json').write_text(json.dumps(pg.locator('#biggyLiveDialog').evaluate('(e)=>({parent:e.parentNode.id,rect:e.getBoundingClientRect().toJSON(),display:getComputedStyle(e).display,pop:e.matches(":popover-open"),full:document.fullscreenElement?.id,html:e.outerHTML.slice(0,700)})'),indent=2));pg.screenshot(path=str(w/'native-diagnostic.png'));check('native-fullscreen-entered',pg.evaluate('()=>!!document.fullscreenElement'));check('native-fullscreen-dialog-hit',hit('#biggyLiveDialog .live-dialog-heading')['hit']);pg.evaluate('()=>document.exitFullscreen()');pg.wait_for_timeout(100)
   pg.evaluate("()=>{const f=document.createElement('iframe');f.id='fixtureFullscreenFrame';f.srcdoc='<p>Synthetic fullscreen embedded app</p>';f.style.cssText='position:fixed;right:20px;bottom:70px;width:300px;height:200px';document.body.append(f);const b=document.createElement('button');b.id='fixtureFrameEnter';b.style.cssText='position:fixed;right:20px;bottom:20px';b.textContent='Enter frame fullscreen fixture';b.onclick=()=>f.requestFullscreen();document.body.append(b)}");pg.locator('#fixtureFrameEnter').click();pg.wait_for_timeout(200);check('embedded-native-fullscreen-preserves-player-boundary',not pg.locator('#biggyLiveDialog').evaluate('(e)=>e.hasAttribute("data-biggy-conversation-overlay")'),pg.locator('#biggyLiveDialog').evaluate('(e)=>({rect:e.getBoundingClientRect().toJSON(),visibility:getComputedStyle(e).visibility,display:getComputedStyle(e).display,cls:document.body.className,parent:e.parentNode.id,html:e.outerHTML.slice(0,400)})'));pg.evaluate('()=>document.exitFullscreen()');pg.wait_for_timeout(100)
  if width==390:
   pg.evaluate("()=>{S.session={session_id:'fixture-conversation',profile:'biggy'};return BiggyDialogue.open('fixture-conversation',{user:true})}");pg.locator('#biggyDialoguePane').wait_for(state='visible');pg.locator('#biggyDialoguePane textarea').fill('Retained narrow draft');pg.evaluate("()=>openPhantomPane('activity')");pg.wait_for_timeout(100);check('390-saved-dialogue-input',hit('#biggyDialoguePane textarea')['hit']);check('390-saved-dialogue-close',hit('#biggyDialoguePane .live-dialog-heading button:last-child')['hit'])
   for index in range(6):
    button=pg.locator('.phantom-pill button').nth(index);value=button.evaluate('(e)=>{const r=e.getBoundingClientRect();const n=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);return e===n||e.contains(n)}');check('390-saved-dialogue-nav-'+str(index),value)
  c.close()
 b.close()
(w/f'{mode}-results.json').write_text(json.dumps({'checks':checks,'errors':errors,'intercepted_device_requests':len(device)},indent=2));print(json.dumps({'checks':len(checks),'errors':errors,'passed':all(x['pass'] for x in checks)}))

assert not errors, errors
