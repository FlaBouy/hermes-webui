"""No-focus component checks. Uses saved status input; never submits to a live service.

Run with an installed Playwright Chromium runtime. SOURCE and FIXTURE are explicit
so the same observable checks can run against the baseline and installed client.
"""
import argparse
import copy
import json
from pathlib import Path
import re

from playwright.sync_api import sync_playwright


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--fixture', type=Path, required=True)
    parser.add_argument('--css', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    args.output.mkdir(parents=True, exist_ok=True)
    value = json.loads(args.fixture.read_text())
    original = copy.deepcopy(value)
    posts = []
    errors = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        page.on('pageerror', lambda error: errors.append(str(error)))
        page.route('https://fleet.test/', lambda route: route.fulfill(status=200, content_type='text/html', body='''
            <body data-biggy-shell-ready="true" class="biggy-brand" style="background:#080f14;font:13px system-ui">
            <main class="main showing-settings"><div id="biggySettingsSessionControls">
            <div class="biggy-settings-session-control-row"></div></div></main></body>'''))
        def api(route):
            if route.request.method == 'POST':
                posts.append(route.request.post_data_json)
            route.fulfill(status=200, content_type='application/json', body=json.dumps(value))
        page.route('https://fleet.test/api/biggy/fleet-nats/**', api)
        page.goto('https://fleet.test/')
        page.add_style_tag(path=str(args.css))
        page.add_style_tag(content='#biggySettingsSessionControls{display:block!important}main.main{display:block!important}#biggySettingsSessionControls .biggy-settings-session-control-row{display:flex!important}')
        page.evaluate('''() => {
            window.S={activeProfile:'biggy'};window.__HERMES_CONFIG__={csrfToken:'test-only'};
            window.__fleetStreams=[];
            window.EventSource=class {
                constructor(){this.closed=false;this.listeners={};window.__fleetStreams.push(this);setTimeout(()=>this.onopen?.(),0)}
                addEventListener(name,fn){this.listeners[name]=fn}
                close(){this.closed=true}
                emit(value){this.listeners.fleet_status?.({data:JSON.stringify(value)})}
            };
        }''')
        page.add_script_tag(path=str(args.source))
        page.locator('#fleetNatsStatusToggle').click()
        page.wait_for_function("document.querySelectorAll('#fleetNatsStatusPanel li').length===5")
        panel = page.locator('#fleetNatsStatusPanel')
        text = panel.inner_text()
        assert not re.search(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f-]{20,}', text), 'Raw request/receipt identifiers visible'
        assert not re.search(r'\d{4}-\d{2}-\d{2}T', text), 'Raw timestamps visible'
        assert 'BIGGY-STATUS' not in text and 'Evidence read' not in text and 'Transport check' not in text
        assert 'NAS · SSH' in text and 'PLATO' in text
        assert page.locator('li[data-machine="THUNDERDOME"]').count() == 1
        assert page.locator('#fleetNatsStatusPanel li[data-state="verified"]').count() == 0, 'Stale result shown green'
        assert page.locator('.fleet-status-timing').count() == 5
        assert len(text) < 600, 'Normal pane still verbose'
        layouts = []
        for width, height in [(1905,1045),(1440,900),(390,844),(320,568)]:
            page.set_viewport_size({'width':width,'height':height})
            layout = panel.evaluate('''n => {
                const list=n.querySelector('ul'),a=n.getBoundingClientRect(),b=list.getBoundingClientRect();
                const rows=[...list.children].map(x=>x.getBoundingClientRect());
                return {x:a.x,right:a.right,height:a.height,overflow:n.scrollWidth>n.clientWidth,
                    listOverflow:list.scrollWidth>list.clientWidth,allRowsVisible:rows.every(r=>r.top>=b.top-1&&r.bottom<=b.bottom+1),
                    rowHeights:rows.map(r=>r.height)};
            }''')
            assert layout['x'] >= 0 and layout['right'] <= width
            assert not layout['overflow'] and not layout['listOverflow'], f'Horizontal overflow at {width}'
            assert layout['allRowsVisible'], f'Five rows do not fit at {width}'
            assert max(layout['rowHeights']) <= 72
            assert page.locator('li[data-machine="PROMETHEUS"] strong').evaluate('(n)=>n.scrollWidth<=n.clientWidth'), 'Machine name clipped'
            assert page.get_by_role('button',name='Check fleet now',exact=True).is_visible()
            assert page.get_by_role('button',name='Close',exact=True).is_visible()
            layouts.append(dict(viewport_width=width,viewport_height=height,**layout))
            if width in (1440,390):
                panel.screenshot(path=str(args.output/('compact-desktop.png' if width==1440 else 'compact-narrow.png')))
        assert posts == [], 'Opening panel sent a status check'
        for _ in range(3):
            page.get_by_role('button',name='Close',exact=True).click()
            assert panel.is_hidden()
            assert page.evaluate('window.__fleetStreams.every(s=>s.closed)')
            page.locator('#fleetNatsStatusToggle').click()
            page.wait_for_function("document.querySelectorAll('#fleetNatsStatusPanel li').length===5")
            assert page.locator('#fleetNatsStatusPanel').count() == 1
        assert posts == []
        # Explicit fresh/error fixtures verify presentation branches without live I/O.
        fresh = copy.deepcopy(original)
        for row in fresh['observations']:
            row.update(state='completed',freshness='recent',age_ms=3000,acknowledged=row['role']!='PLATO')
        fresh['snapshot_at'] += 1
        page.evaluate('v=>window.__fleetStreams.at(-1).emit(v)',fresh)
        assert page.locator('#fleetNatsStatusPanel li[data-state="verified"]').count() == 5
        mixed = copy.deepcopy(original)
        mixed.update(snapshot_at=fresh['snapshot_at']+1,state='unknown',unknown_hold=True,can_refresh=False,can_trace=True)
        rows={row['role']:row for row in mixed['observations']}
        rows['THUNDERDOME'].update(state='unknown',acknowledged=True,reason='completion_timeout',freshness='unknown',age_ms=None)
        rows['PROMETHEUS'].update(state='unavailable',acknowledged=False,reason='no_recent_worker_heartbeat',freshness='unknown',age_ms=None)
        rows['PLATO'].update(state='failed',reason='storage_or_service_health_failed')
        rows['PLATO']['report']['unhealthy_services']=1
        page.evaluate('v=>window.__fleetStreams.at(-1).emit(v)',mixed)
        assert 'ACK only' in panel.inner_text() and 'Completion overdue' in panel.inner_text()
        assert 'Offline expected' in page.locator('li[data-machine="PROMETHEUS"]').inner_text()
        assert '1 unhealthy service' in page.locator('li[data-machine="PLATO"]').inner_text()
        assert mixed['request_id'] not in panel.inner_text()
        value=mixed
        page.get_by_role('button',name='Trace previous check',exact=True).click()
        page.wait_for_timeout(100)
        assert posts == [dict(request_id=mixed['request_id'],mode='trace')], 'Original recovery identity/mode changed'
        assert not errors, errors
        browser.close()
    result=dict(layouts=layouts,all_five_rows=True,backend_identifiers_visible=False,
        repeated_open_close='PASS',stale_and_error_states='PASS',trace_original_identity='PASS',automatic_status_posts=0)
    (args.output/'panel-verification.json').write_text(json.dumps(result,indent=2))
    print(json.dumps(result,indent=2))


if __name__ == '__main__':
    main()
