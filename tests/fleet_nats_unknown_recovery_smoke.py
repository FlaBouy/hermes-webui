"""Isolated headless component proof; never contacts owner browser or live fleet."""
import argparse
import copy
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from api.fleet_nats import runtime

parser=argparse.ArgumentParser()
parser.add_argument('--baseline-source',type=Path,required=True)
parser.add_argument('--css',type=Path,required=True)
parser.add_argument('--source',type=Path,default=ROOT/'static/fleet-nats-status.js')
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args()
OUTPUT=args.output;OUTPUT.mkdir(parents=True,exist_ok=True)
MACHINES=[dict(id=r,label={'HAL9000':'HAL','THUNDERDOME':'TD'}.get(r,r),transport='ssh' if r=='PLATO' else 'nats') for r in ['SMEDLEY','HAL9000','PLATO','THUNDERDOME','PROMETHEUS']]
runtime.registered_machines=lambda:(MACHINES,'test-registry')
RID='b4d8bb53-cec7-47cc-bbf9-5da84dcab734'
with tempfile.TemporaryDirectory() as tmp,sync_playwright() as p:
 r=runtime.StatusRuntime(dict(receipt_root=tmp,expected_node='SMEDLEY',source_sha256='test'))
 key='batch:test-owner:'+RID
 intent=dict(key=key,principal='test-owner',request_id=RID,issued_at=time.time()-30,correlations={m['id']:'original-'+m['id'] for m in MACHINES})
 r.batches.reserve(key,intent);r.batches.finish(key,dict(state='unknown',reason='TimeoutExpired',observations=[]))
 t='trace:'+str(uuid.uuid4());r.traces.reserve(t,dict(key=t,batch_key=key,principal='test-owner',request_id=RID,observed_at=time.time()-10));r.traces.finish(t,dict(state='unknown',reason='RuntimeError',observations=[]))
 initial=r.snapshot('test-owner')
 browser=p.chromium.launch(headless=True)
 posts=[];errors=[];layouts=[]
 def setup(source,snapshot=None):
  page=browser.new_page(viewport={'width':1440,'height':900})
  page.on('pageerror',lambda e:errors.append(str(e)))
  page.route('https://fleet.test/',lambda route:route.fulfill(status=200,content_type='text/html',body='<body data-biggy-shell-ready="true" class="biggy-brand" style="background:#080f14;font:13px system-ui"><main class="main showing-settings"><div id="biggySettingsSessionControls"><div class="biggy-settings-session-control-row"></div></div></main></body>'))
  def api(route):
   if route.request.method=='POST':
    body=route.request.post_data_json;posts.append(body)
    if body['mode']=='abandon_unknown':
     code,value=r.abandon_unknown('test-owner',body['request_id'],body['recovery_token'])
     route.abort('failed');return  # decision persisted but response was lost
    else:
     assert body['mode']=='refresh' and body['request_id']!=RID
     # No helper dispatch: prove the client requires a separate fresh identity/click.
     code=202;value=copy.deepcopy(r.snapshot('test-owner'));value.update(request_id=body['request_id'],state='pending',running=True,can_refresh=False)
    route.fulfill(status=code,content_type='application/json',body=json.dumps(value))
   else:route.fulfill(status=200,content_type='application/json',body=json.dumps(snapshot if snapshot is not None else r.snapshot('test-owner')))
  page.route('https://fleet.test/api/biggy/fleet-nats/**',api)
  page.goto('https://fleet.test/')
  page.add_style_tag(path=str(args.css))
  page.add_style_tag(content='#biggySettingsSessionControls{display:block!important}main.main{display:block!important}#biggySettingsSessionControls .biggy-settings-session-control-row{display:flex!important}')
  page.evaluate("""() => {window.S={activeProfile:'biggy'};window.__HERMES_CONFIG__={csrfToken:'test-only'};window.__fleetStreams=[];window.EventSource=class{constructor(){this.listeners={};window.__fleetStreams.push(this)}addEventListener(n,f){this.listeners[n]=f}close(){}emit(v){this.listeners.fleet_status?.({data:JSON.stringify(v)})}};}""")
  page.add_script_tag(path=str(source));page.locator('#fleetNatsStatusToggle').click();page.wait_for_function("document.querySelectorAll('#fleetNatsStatusPanel li').length===5")
  return page
 before=setup(args.baseline_source)
 for w,h in [(1440,900),(390,844)]:
  before.set_viewport_size({'width':w,'height':h});before.locator('#fleetNatsStatusPanel').screenshot(path=str(OUTPUT/f'before-{w}.png'))
 assert posts==[];before.close()
 # Only an eligible retained trace for this owner may offer disposition.
 for overrides in [dict(can_abandon_unknown=False),dict(recovery_token=None),dict(running=True,can_abandon_unknown=False),dict(owner_recovery_hold=True),dict(unknown_hold=False,can_abandon_unknown=False)]:
  value=copy.deepcopy(initial);value.update(overrides)
  held=setup(args.source,value)
  assert held.locator('#fleetNatsStatusAbandon').is_hidden(), overrides
  held.get_by_role('button',name='Close',exact=True).click()
  assert held.locator('#fleetNatsStatusPanel').is_hidden()
  held.close()
 assert posts==[]
 page=setup(args.source);panel=page.locator('#fleetNatsStatusPanel')
 # An older feed cannot revoke/replace the reviewed snapshot.
 stale=copy.deepcopy(initial);stale.update(snapshot_at=initial['snapshot_at']-10,can_abandon_unknown=False)
 page.evaluate('v=>window.__fleetStreams.at(-1).emit(v)',stale)
 assert page.get_by_role('button',name='Close unresolved check',exact=True).is_visible()
 for w,h in [(1440,900),(390,844),(320,568)]:
  page.set_viewport_size({'width':w,'height':h})
  geometry=panel.evaluate('''n=>{const list=n.querySelector('ul'),b=list.getBoundingClientRect();return {overflow:n.scrollWidth>n.clientWidth,right:n.getBoundingClientRect().right,x:n.getBoundingClientRect().x,allRowsVisible:[...list.children].every(r=>{const a=r.getBoundingClientRect();return a.top>=b.top-1&&a.bottom<=b.bottom+1})}}''')
  assert not geometry['overflow'] and geometry['x']>=0 and geometry['right']<=w and geometry['allRowsVisible']
  assert page.get_by_role('button',name='Close unresolved check',exact=True).is_visible()
  assert panel.locator('li[data-state="verified"]').count()==0
  if w!=320:panel.screenshot(path=str(OUTPUT/f'after-{w}.png'))
  layouts.append({'width':w,**geometry})
 assert posts==[]
 page.once('dialog',lambda dialog:dialog.dismiss())
 page.get_by_role('button',name='Close unresolved check',exact=True).click();assert posts==[]
 page.once('dialog',lambda dialog:dialog.accept())
 page.get_by_role('button',name='Close unresolved check',exact=True).click()
 page.get_by_text('Recovery response lost. Reopen this panel to read the saved decision.',exact=True).wait_for()
 assert len(posts)==1
 # SSE is observation-only and must not unlock a lost decision response.
 page.evaluate('v=>window.__fleetStreams.at(-1).emit(v)',r.snapshot('test-owner'))
 assert page.get_by_role('button',name='Check fleet now',exact=True).is_disabled()
 assert len(posts)==1
 page.get_by_role('button',name='Close',exact=True).click()
 page.locator('#fleetNatsStatusToggle').click()
 page.get_by_text('Previous check closed with outcome unknown. Check fleet now starts a separate check.',exact=True).wait_for()
 assert len(posts)==1 and posts[0]['request_id']==RID and posts[0]['mode']=='abandon_unknown'
 assert panel.locator('li[data-state="verified"]').count()==0
 assert r.batches.read(key)['outcome']['state']=='unknown'
 page.get_by_role('button',name='Check fleet now',exact=True).click()
 page.wait_for_function("document.querySelector('#fleetNatsStatusRefresh').disabled")
 assert len(posts)==2 and posts[1]['mode']=='refresh' and posts[1]['request_id']!=RID
 assert not errors,errors
 browser.close()
 (OUTPUT/'verification.json').write_text(json.dumps(dict(layouts=layouts,posts=posts,errors=errors,owner_cancel_no_post=True,close_no_dispatch=True,new_check_separate_click=True,old_unknown_preserved=True,lost_response_readback_no_resend=True),indent=2))
 print('PASS: desktop/narrow/mobile, cancel, explicit close, separate new click, original evidence unchanged')
