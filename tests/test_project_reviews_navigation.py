"""Bounded read-only native Project Reviews navigation and exact identity."""
import threading
import time
import uuid

import pytest

from api import biggy_gui_control as control
from api import biggy_projects as projects
from api.voicemodule_proxy import page_command
from api.olympus_control import Receiver

OP = '11111111-1111-4111-8111-111111111111'


def args(view, **extra):
    return {'action': 'project_reviews_navigate', 'operation_id': OP, 'view': view, **extra}


def test_navigation_schema_is_typed_and_bounded():
    for view in ['list','system']:
        assert control.validate_owner_action(args(view), '') == args(view)
        with pytest.raises(ValueError):
            control.validate_owner_action(args(view, project='26BR-058'), '')
    for view in ['project','context','memory']:
        assert control.validate_owner_action(args(view, project='26BR-058'), '')['project'] == '26BR-058'
        with pytest.raises(ValueError):
            control.validate_owner_action(args(view), '')
    for bad in [args('approve'),args('list',query='something'),args('memory',project='x',authorized=True)]:
        with pytest.raises(ValueError):
            control.validate_owner_action(bad, '')


def test_catalog_exact_unique_configured_identity(monkeypatch):
    rows=[{'rel':'Projects - 2026/A','number':'A','folder':'A','title':'Pump upgrade','setup':True},
          {'rel':'Projects - 2026/B','number':'B','folder':'B','title':'Pump upgrade','setup':True},
          {'rel':'Projects - 2026/C','number':'C','folder':'C','title':'Not set up','setup':False}]
    monkeypatch.setattr(projects, 'list_projects', lambda:{'projects':rows})
    for target in ['A','a','Projects - 2026/A']:
        assert control.screen_detail(args('project',project=target))['project_rel']=='Projects - 2026/A'
    for target, code in [('Pump upgrade','ambiguous'),('Pump','not_found'),('../A','not_found'),('C','not_configured')]:
        with pytest.raises(control.ScreenRefused,match='project_reviews_project_'+code):
            control.screen_detail(args('project',project=target))
    expanded=page_command({'id':'1'*32,'module':'project_review','action':'navigate','payload':{'view':'context','project':'A'}})
    assert expanded['executor_action']=='project_reviews_navigate'
    assert expanded['detail']['view']=='context'
    assert expanded['detail']['project_rel']=='Projects - 2026/A'
    assert 'refused' in page_command({'id':'1'*32,'module':'project_reviews','action':'navigate','query':'A','payload':{'view':'project','project':'A'}})
    assert 'refused' in page_command({'id':'1'*32,'module':'project_review','action':'navigate','payload':{'view':'system','accept':True}})


def test_system_read_does_not_create_directory(tmp_path,monkeypatch):
    root=tmp_path/'missing-review-system'
    monkeypatch.setattr(projects,'SYSTEM',root)
    assert projects.system()=={'knowledge':[],'proposed':[],'changelog':''}
    assert not root.exists()


def test_navigation_ack_requires_exact_correlated_receipt():
    commands=control.GuiCommands()
    receiver=Receiver('isolated-session',str(uuid.uuid4()),'isolated-client')
    commands.poll(receiver)
    detail=control.screen_detail(args('list'))
    command={'action':'project_reviews_navigate','request_id':'isolated-request','detail':detail}
    results=[]
    thread=threading.Thread(target=lambda:results.append(commands.execute(receiver,'isolated-request',command)))
    thread.start()
    until=time.monotonic()+2
    while time.monotonic()<until:
        pending=commands.poll(receiver)
        if pending.get('command_id'):break
        time.sleep(.01)
    try:
        cid=pending['command_id']
        assert commands.confirm(receiver,cid)['ok']
        receipt={'schema':'biggy.project-reviews.view.v1',**detail,'session_id':receiver.sid,'generation':receiver.generation,'request_id':'isolated-request','client_id':receiver.client_id}
        for key in ['operation_id','view','project_rel','session_id','generation','request_id','client_id']:
            wrong={**receipt,key:'wrong'}
            assert not commands.ack(receiver,cid,True,wrong)
        assert not commands.ack(receiver,cid,True,None)
        assert commands.ack(receiver,cid,True,receipt)
        thread.join(2)
        assert results[0]['state']=='committed'
        assert results[0]['view']==receipt
    finally:
        commands.revoke(receiver);thread.join(2)


def test_owner_close_invalidates_pending_native_read(tmp_path):
    import functools
    import http.server
    import json
    from pathlib import Path
    from playwright.sync_api import sync_playwright

    root=Path(__file__).resolve().parents[1]
    project={'rel':'Projects - 2026/TEST','setup':True,'meta':{'title':'Test project'},'recents':[],'outputs':[],'context':[],'memory':[],'generators':[]}
    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path=='/':
                self.send_response(200);self.send_header('Content-Type','text/html');self.end_headers();self.wfile.write(b'<!doctype html><body><div class="layout"></div></body>')
            elif self.path.startswith('/api/biggy/projects/'):
                body={'projects':[]}
                if '/project?' in self.path:
                    time.sleep(.3);body=project
                self.send_response(200);self.send_header('Content-Type','application/json');self.end_headers();self.wfile.write(json.dumps(body).encode())
            else:super().do_GET()
        def log_message(self,*_args):pass
    server=http.server.ThreadingHTTPServer(('127.0.0.1',0),functools.partial(Handler,directory=str(root)))
    thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
    try:
        with sync_playwright() as p:
            browser=p.chromium.launch(headless=True);page=browser.new_page()
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            outcome=page.evaluate("""async()=>{
              const m=await import('/static/biggy-projects.js');await m.openProjectReviews();
              const pending=BiggyProjects.openProject('Projects - 2026/TEST').then(()=>'',e=>e.message);
              setTimeout(()=>BiggyProjects.close(),30);return await pending;
            }""")
            assert outcome=='project_reviews_scope_changed'
            assert not page.locator('#biggyProjectsV2').is_visible()
            assert page.locator('.bp-proj').count()==0
            browser.close()
    finally:server.shutdown();server.server_close();thread.join()
