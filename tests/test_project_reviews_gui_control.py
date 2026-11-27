"""Finite Project Reviews navigation; native module exercised in isolated Chromium."""
import functools
import http.server
import re
import threading
from pathlib import Path

import pytest

from api import biggy_gui_control as control

ROOT = Path(__file__).resolve().parents[1]


def test_project_reviews_contract():
    for action in control.PROJECT_REVIEW_ACTIONS:
        args = control.validate_owner_action({'action': action, 'operation_id': '11111111-1111-4111-8111-111111111111'}, 'Open Smedley project reviews')
        assert control.screen_detail(args) == {'module': 'project_reviews', 'panel': 'projects'}
        assert 'Smedley Project Reviews' in control.screen_reply(args, 'committed', True)
        with pytest.raises(ValueError, match='gui_query_not_applicable'):
            control.validate_owner_action({'action': action, 'operation_id': '11111111-1111-4111-8111-111111111111', 'query': 'anything'}, '')
    assert control.screen_detail({'action': 'planner_reviews_open'})['module'] == 'personal'



def test_voice_page_command_review_identity_and_arguments():
    from api.voicemodule_proxy import page_command
    for module, family in [('project_review', 'project_reviews'), ('project_reviews', 'project_reviews'), ('planner_reviews', 'planner_reviews'), ('weather', 'weather'), ('travel', 'travel')]:
        for verb in ['open', 'close']:
            command=page_command({'module': module, 'action': verb})
            assert command['executor_action'] == family+'_'+verb
            assert command['detail'] == control.screen_detail({'action': family+'_'+verb})
            assert 'refused' not in command
    for module in ['project_review','project_reviews','weather','travel']:
        command=page_command({'module':module,'action':'open','query':'unbounded target'})
        assert command['refused'] == 'this pane navigation takes no query'
        assert 'executor_action' not in command


def test_native_project_reviews_executor(tmp_path):
    from playwright.sync_api import sync_playwright

    brand = (ROOT / 'static/biggy-brand.js').read_text()
    adapter = brand.split('  // Navigation only. Project data, review execution and owner decisions remain native.')[1].split('  function appendBiggyProjectsLauncher(body)')[0]
    page_html = '''<!doctype html><html><body><div class="layout"></div><section id="otherPane">Resources remains open</section>
<script>window.owner={session_id:'isolated',generation:1,request_id:'review-test',profile:'biggy'};</script>
<script src="/static/biggy-gui-executor.js"></script><script>''' + adapter + '''
window.executor=BiggyGuiExecutor.create({scope:()=>owner,confirm:async()=>({ok:true}),ack:async()=>({ok:true}),state:()=>({dirty:false,pending:false,voice:false,capture:false})});
window.run=async(action,detail={module:'project_reviews',panel:'projects'},ownerOverride=owner)=>executor.execute({action,detail,owner:ownerOverride,command_id:crypto.randomUUID().replaceAll('-',''),expires_at:Date.now()+5000});
</script></body></html>'''

    class Handler(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path == '/':
                body = page_html.encode()
                self.send_response(200); self.send_header('Content-type', 'text/html'); self.end_headers(); self.wfile.write(body)
            elif self.path == '/api/biggy/projects/list':
                self.send_response(200); self.send_header('Content-type', 'application/json'); self.end_headers(); self.wfile.write(b'{"projects":[]}')
            else:
                super().do_GET()

        def log_message(self, *_args):
            pass

    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), functools.partial(Handler, directory=str(ROOT)))
    thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(headless=True)
            page = browser.new_page(viewport={'width': 1440, 'height': 1000})
            page.goto(f'http://127.0.0.1:{server.server_port}/')
            # Native manual module entry, then the same native close control.
            page.evaluate("async url=>{const m=await import(url);await m.openProjectReviews()}", re.search(r"/static/biggy-projects\.js\?v=[^'\"]+",brand).group())
            assert page.locator('#biggyProjectsV2').is_visible()
            page.get_by_role('button', name='Close project reviews', exact=True).click()
            assert not page.locator('#biggyProjectsV2').is_visible()
            assert page.evaluate("run('project_reviews_open',{module:'personal',panel:'reviews'})")['reason'] == 'project_reviews_detail_invalid'
            for _ in range(2):
                assert page.evaluate("run('project_reviews_open')")['state'] == 'committed'
                assert page.locator('#biggyProjectsV2').is_visible()
                assert page.locator('#otherPane').is_visible()
                assert page.evaluate("run('project_reviews_open')")['state'] == 'committed'
                page.get_by_role('button', name='NEW PROJECT', exact=True).click()
                assert page.evaluate("run('project_reviews_open')")['state'] == 'committed'
                assert page.locator('.bp-modal').is_visible()
                assert page.evaluate("run('project_reviews_close')")['reason'] == 'project_reviews_editor_preserved'
                assert page.locator('#biggyProjectsV2').is_visible()
                page.locator('.bp-modal [data-act="close-modal"]').first.click()
                assert page.evaluate("run('project_reviews_close')")['state'] == 'committed'
                assert not page.locator('#biggyProjectsV2').is_visible()
                assert page.evaluate("run('project_reviews_close')")['state'] == 'committed'
            page.route('**/api/biggy/projects/list', lambda route: route.fulfill(status=503, content_type='application/json', body='{}'))
            assert page.evaluate("run('project_reviews_open')")['reason'] == 'project_reviews_not_ready'
            assert page.locator('#biggyProjectsV2 .bp-status.is-error').is_visible()
            assert page.evaluate("run('project_reviews_close')")['state'] == 'committed'
            page.unroute('**/api/biggy/projects/list')
            assert page.evaluate("run('project_reviews_open')")['state'] == 'committed'
            assert page.evaluate("run('project_reviews_close')")['state'] == 'committed'
            assert page.evaluate("run('project_reviews_open',undefined,{...owner,session_id:'stale'})")['reason'] == 'stale_scope'
            browser.close()
    finally:
        server.shutdown(); server.server_close(); thread.join()
