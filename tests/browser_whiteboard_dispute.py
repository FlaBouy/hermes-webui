"""Headless browser check of the Whiteboard dispute controls (Governance G3).

Run by hand:  .venv/bin/python tests/browser_whiteboard_dispute.py [screenshot folder]

It never touches the live GUI or the live boards: it serves the editor's static files and the
real api.biggy_whiteboard module from a small server of its own on a spare local port, with the
boards and Build Docs in a temporary folder, and drives a headless browser against that.
Prints one line per check and exits 0 only when every check passed.
"""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix='wb-dispute-'))
(TMP / 'Build Docs' / 'Governance').mkdir(parents=True)
(TMP / 'Build Docs' / 'Governance' / 'G9.md').write_text('# G9 cleanup step\n\nThe build document body.\n', encoding='utf-8')
os.environ['BIGGY_WHITEBOARD_ROOT'] = str(TMP / 'boards')
os.environ['BIGGY_WHITEBOARD_DOCS_ROOT'] = str(TMP / 'Build Docs')

from api import biggy_whiteboard as wb   # noqa: E402

OWNER = {'on': True}
wb.is_owner = lambda handler: OWNER['on']
TYPES = {'.html': 'text/html', '.js': 'text/javascript', '.css': 'text/css', '.json': 'application/json', '.svg': 'image/svg+xml'}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _serve(self, method):
        parsed = urlparse(self.path)
        if parsed.path.startswith(wb.PREFIX + '/'):
            return wb.handle_http(self, parsed, method)
        rel = 'static/biggy-whiteboard/index.html' if parsed.path in ('/', '/whiteboard') else parsed.path.lstrip('/')
        p = (ROOT / rel).resolve()
        if method != 'GET' or ROOT not in p.parents or not p.is_file():
            self.send_response(404); self.end_headers(); return
        body = p.read_bytes()
        self.send_response(200)
        self.send_header('Content-Type', TYPES.get(p.suffix, 'application/octet-stream'))
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self._serve('GET')

    def do_POST(self):
        self._serve('POST')


SIDES = [
    {'side': 'builder', 'identity': 'claude@smedley', 'position': 'All 12 tests pass on the commit. The cleanup only removes its own scratch folder.',
     'evidence': 'Governance/verification/g9/builder.md'},
    {'side': 'verifier', 'identity': 'codex@smedley', 'verdict': 'fail', 'position': 'Cleanup removes a file outside its own folder when the folder was moved.',
     'evidence': 'Governance/verification/g9/codex.txt'},
]


def seed():
    items = [{'id': 'a', 'type': 'rect', 'x': 80, 'y': 80, 'w': 240, 'h': 110, 'text': 'G9 cleanup step', 'color': 'orange', 'link': 'Governance/G9.md'},
             {'id': 'b', 'type': 'rect', 'x': 420, 'y': 80, 'w': 240, 'h': 110, 'text': 'Unlinked work', 'color': 'blue'}]
    r = wb.save_board({'board': {'title': 'Dispute check', 'items': items, 'connectors': []}})
    wb.raise_dispute({'id': r['id'], 'item_id': 'a', 'work': 'G9 cleanup step', 'positions': SIDES})
    wb.raise_dispute({'id': r['id'], 'item_id': 'b', 'work': 'Unlinked work', 'positions': SIDES})
    return r['id']


def main():
    from playwright.sync_api import sync_playwright
    shots = Path(sys.argv[1]) if len(sys.argv) > 1 else TMP
    shots.mkdir(parents=True, exist_ok=True)
    bid = seed()
    srv = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f'http://127.0.0.1:{srv.server_address[1]}/whiteboard'
    results = []

    def check(name, ok, detail=''):
        results.append(ok)
        print(('PASS ' if ok else 'FAIL ') + name + (f' :: {detail}' if detail else ''), flush=True)

    def item(i):
        return {x['id']: x for x in wb.get_board(bid)['board']['items']}[i]

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(viewport={'width': 1500, 'height': 900})
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('dialog', lambda d: d.accept('Keep the moved folder out of the cleanup'))

        def open_board(owner):
            OWNER['on'] = owner
            page.goto(url)
            page.wait_for_selector('.wb-badge.rv-disputed, .wb-badge.rv-approved, .wb-badge.rv-changes_requested, .wb-badge.rv-stopped', timeout=15000)

        # ---- not the owner: sees the dispute, cannot rule ----
        open_board(False)
        badges = page.locator('.wb-badge.rv-disputed')
        check('both disputed items show an orange Disputed badge', badges.count() == 2 and badges.first.locator('text').text_content() == 'Disputed', f'count={badges.count()}')
        fill = page.evaluate("getComputedStyle(document.querySelector('.wb-badge.rv-disputed rect')).fill")
        check('the badge is orange', fill.replace(' ', '') == 'rgb(255,154,60)', fill)
        page.locator('.wb-badge[data-dissent="a"]').click()
        page.wait_for_selector('#wb-doc:not([hidden])')
        sides = page.locator('#wb-doc-dissent .wb-dissent-side')
        boxes = [sides.nth(i).bounding_box() for i in range(sides.count())]
        check('the document panel shows both positions', sides.count() == 2 and 'claude@smedley' in sides.nth(0).inner_text() and 'codex@smedley' in sides.nth(1).inner_text())
        check('the two positions sit side by side', len(boxes) == 2 and abs(boxes[0]['y'] - boxes[1]['y']) < 2 and boxes[1]['x'] > boxes[0]['x'] + boxes[0]['width'] - 1, str(boxes))
        check('each position shows its evidence', page.locator('#wb-doc-dissent .wb-dissent-evidence').count() == 2)
        page.wait_for_function("document.querySelector('#wb-doc-body').innerText.includes('build document body')")
        check('the linked document still opens under the dispute', True)
        check('someone who is not Rick gets no ruling buttons', page.locator('[data-testid^="wb-ruling-"]').count() == 0 and page.locator('#wb-doc-actions button').count() == 0,
              page.locator('#wb-doc-actions').inner_text())
        panel, stage = page.locator('#wb-doc').bounding_box(), page.locator('.wb-stage, #wb-stage, main').first.bounding_box()
        check('the panel is inside the window', panel['x'] >= 0 and panel['x'] + panel['width'] <= 1500 and panel['y'] >= 0 and panel['y'] + panel['height'] <= 900, str(panel))
        page.screenshot(path=str(shots / 'dispute-not-owner.png'))
        page.keyboard.press('Escape')
        # Delete must not clear a dispute: select the disputed item, press Delete, wait past the autosave.
        box = page.locator('.wb-badge[data-dissent="a"]').bounding_box()
        page.mouse.click(box['x'] + 60, box['y'] - 30)
        page.keyboard.press('Delete'); page.keyboard.press('Backspace')
        page.wait_for_timeout(2500)
        check('Delete leaves a disputed item on the board and in the stored board', page.locator('.wb-badge.rv-disputed').count() == 2
              and item('a')['review']['status'] == 'disputed' and item('a')['dissent']['work'] == 'G9 cleanup step')

        # ---- Rick: four ruling buttons, rules on both items ----
        open_board(True)
        page.locator('.wb-badge[data-dissent="a"]').click()
        page.wait_for_selector('[data-testid="wb-ruling-uphold_builder"]')
        labels = [b.inner_text() for b in page.locator('#wb-doc-actions button').all()]
        check('Rick gets the four ruling buttons and nothing else', labels == ['Uphold builder', 'Uphold verifier', 'Changes…', 'Stop'], str(labels))
        acts = page.locator('#wb-doc-actions').bounding_box()
        check('the ruling buttons fit inside the panel header', acts['x'] >= panel['x'] and acts['x'] + acts['width'] <= panel['x'] + panel['width'], f'{acts} in {panel}')
        page.screenshot(path=str(shots / 'dispute-owner.png'))
        page.locator('[data-testid="wb-ruling-changes_requested"]').click()
        page.wait_for_selector('.wb-dissent-ruling')
        check('Changes… asks for a note and records the ruling', 'Changes requested' in page.locator('.wb-dissent-ruling').inner_text()
              and 'Keep the moved folder out of the cleanup' in page.locator('.wb-dissent-ruling').inner_text(), page.locator('.wb-dissent-ruling').inner_text())
        check('the item is no longer disputed on the board', item('a')['review']['status'] == 'changes_requested' and page.locator('.wb-badge.rv-disputed').count() == 1)
        check('after the ruling the ruling buttons are gone and both positions stay', page.locator('[data-testid^="wb-ruling-"]').count() == 0
              and page.locator('#wb-doc-dissent .wb-dissent-side').count() == 2)
        doc = (TMP / 'Build Docs' / 'Governance' / 'G9.md').read_text()
        check('the linked document carries one stamp with the ruling', doc.count(wb.STAMP_PREFIX) == 1 and 'Ruling on the dispute: Changes requested' in doc)
        page.screenshot(path=str(shots / 'dispute-ruled.png'))
        page.keyboard.press('Escape')
        page.locator('.wb-badge[data-dissent="b"]').click()       # an item with no linked document still opens its dispute
        page.wait_for_selector('[data-testid="wb-ruling-stop"]')
        check('an unlinked disputed item opens its dispute too', page.locator('#wb-doc-dissent .wb-dissent-side').count() == 2)
        page.locator('[data-testid="wb-ruling-stop"]').click()
        page.wait_for_selector('.wb-badge.rv-stopped')
        check('Stop leaves the item Stopped', item('b')['review']['status'] == 'stopped' and page.locator('.wb-badge.rv-stopped text').text_content() == 'Stopped')
        rows = [ln for ln in (TMP / 'Build Docs' / 'Governance' / 'PRECEDENTS.md').read_text().split('\n') if ln.startswith('| 20')]
        check('both rulings are in the precedent log', len(rows) == 2 and 'Changes requested' in rows[0] and 'Stop' in rows[1], str(len(rows)))
        check('no script errors on the page', not errors, '; '.join(errors)[:300])
        page.screenshot(path=str(shots / 'dispute-final.png'))
        browser.close()
    srv.shutdown()
    print(f'{sum(results)} of {len(results)} checks passed; screenshots in {shots}', flush=True)
    return 0 if all(results) else 1


if __name__ == '__main__':
    sys.exit(main())
