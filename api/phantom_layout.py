"""Phantom pane, Watch view, Layout card (Rick 2026-11-22 05:02 "Proceed").
Samsung keeps the watch's apps-screen order, tiles and quick panel only in Galaxy Wearable on the phone, so Phantom
reads and changes them by working those screens (uiautomator tree + taps). Fragile by nature: if a Samsung update
moves a screen, the reader says what it could not find instead of guessing.

GET  /api/biggy/pa/phantom/layout                     -> last reading (and whether one is running)
POST /api/biggy/pa/phantom/layout {"op":"read"}       -> read all three (≈30-60 s, runs in the background)
POST /api/biggy/pa/phantom/layout {"op":"quick_remove"|"quick_add", "name"}  -> one quick panel button
POST /api/biggy/pa/phantom/layout {"op":"tile_remove", "name"}               -> one tile, then Save
"""
import html
import json
import re
import subprocess
import threading
import time

GW = 'com.samsung.android.app.watchmanager'
_lock = threading.Lock()
# The last reading survives GUI restarts (Rick 2026-11-22 05:35).
from pathlib import Path as _Path
_SAVE = _Path('/Users/rick/.biggy-phantom/layout.json')
try:
    _state = json.loads(_SAVE.read_text())
    if _state.get('state') == 'running':
        _state['state'] = 'done' if _state.get('reading') else 'idle'
except (OSError, ValueError):
    _state = {'state': 'idle'}


def _save():
    try:
        tmp = _SAVE.with_suffix('.tmp'); tmp.write_text(json.dumps(_state)); tmp.replace(_SAVE)
    except OSError:
        pass


def _dev():
    from api import pa_phone_agent
    return pa_phone_agent._device()


def _adb(*a, timeout=25):
    from api import pa_phone_device
    return subprocess.run([pa_phone_device.adb_path(), '-s', _dev(), *a], capture_output=True, text=True, timeout=timeout).stdout


def _tree():
    _adb('shell', 'uiautomator', 'dump', '/sdcard/phantom-gw.xml')
    x = _adb('exec-out', 'cat', '/sdcard/phantom-gw.xml')
    _adb('shell', 'rm', '-f', '/sdcard/phantom-gw.xml')
    nodes = []
    for node in re.findall(r'<node [^>]*>', x):
        g = lambda k: (re.search(k + r'="([^"]*)"', node) or [None, ''])[1]
        b = [int(v) for v in re.findall(r'\d+', g('bounds'))] or [0, 0, 0, 0]
        nodes.append({'text': html.unescape(g('text')), 'desc': html.unescape(g('content-desc')), 'id': g('resource-id').split('/')[-1],
                      'click': g('clickable') == 'true', 'b': b, 'cx': (b[0] + b[2]) // 2, 'cy': (b[1] + b[3]) // 2})
    return nodes


def _tap(x, y, wait=1.4):
    _adb('shell', 'input', 'tap', str(x), str(y)); time.sleep(wait)


def _find(nodes, rid=None, text=None, desc_prefix=None):
    for n in nodes:
        if rid and n['id'] != rid: continue
        if text and n['text'] != text: continue
        if desc_prefix and not n['desc'].startswith(desc_prefix): continue
        return n
    return None


class LayoutError(Exception):
    pass


def _home():
    """Galaxy Wearable on its main screen."""
    _adb('shell', 'monkey', '-p', GW, '-c', 'android.intent.category.LAUNCHER', '1'); time.sleep(2.5)
    for _ in range(4):
        t = _tree()
        if _find(t, rid='customization_item_title'):
            return t
        nn = _find(t, desc_prefix='Not now') or _find(t, text='Not now')
        if nn: _tap(nn['cx'], nn['cy']); continue
        _adb('shell', 'input', 'keyevent', '4'); time.sleep(1.2)
        _adb('shell', 'monkey', '-p', GW, '-c', 'android.intent.category.LAUNCHER', '1'); time.sleep(2)
    raise LayoutError('Galaxy Wearable did not show its main screen')


def _open(section):
    t = _home()
    title = _find(t, rid='customization_item_title', text=section)
    if not title: raise LayoutError('no "%s" on Galaxy Wearable\'s main screen' % section)
    _tap(title['cx'], title['b'][1] - 90, wait=2.5)       # the icon sits above its label
    return _tree()


def _leave():
    _adb('shell', 'input', 'keyevent', '3')               # Home: leave the phone where Rick expects it


def read_apps():
    t = _open('Apps screen')
    seen, order = set(), []
    for _ in range(12):
        names = sorted((n for n in t if n['id'] == 'editAppNameTextView' and n['text']), key=lambda n: (n['b'][1], n['b'][0]))
        new = [n['text'] for n in names if n['text'] not in seen]
        for nm in new: seen.add(nm); order.append(nm)
        if not new: break
        _adb('shell', 'input', 'swipe', '720', '2700', '720', '1500', '450'); time.sleep(1.3)
        t = _tree()
    return order


def _manage_tiles():
    """Tiles > Manage: a plain grid, each card announced as '<name><i> of <n>Double tap and hold to reorder.'"""
    t = _open('Tiles')
    m = _find(t, rid='manageTilesIcon')
    for _ in range(3):                      # the Tiles screen can take a moment to draw
        if m: break
        time.sleep(1.5); t = _tree(); m = _find(t, rid='manageTilesIcon')
    if not m: raise LayoutError('no Manage button on the Tiles screen')
    _tap(m['cx'], m['cy'], wait=2.5)
    return _tree()


def _tile_cards(t):
    """{index: name} for the cards on screen; the label under each card is the friendlier name."""
    out = {}
    for n in t:
        mm = re.match(r'(.*?)(\d+) of (\d+)Double tap', n['desc'] or '')
        if not mm: continue
        i = int(mm.group(2))
        label = next((x['text'] for x in t if x['id'] == 'tileNameTextView' and x['b'][0] == n['b'][0]
                      and n['b'][1] <= x['b'][1] <= n['b'][3]), '') or mm.group(1)
        out[i] = {'name': label, 'total': int(mm.group(3)), 'card': n}
    return out


def read_tiles():
    t = _manage_tiles()
    found, total = {}, 0
    for _ in range(6):
        cards = _tile_cards(t)
        for i, c in cards.items():
            found.setdefault(i, c['name']); total = max(total, c['total'])
        if total and len(found) >= total: break
        _adb('shell', 'input', 'swipe', '720', '2600', '720', '900', '500'); time.sleep(1.5)
        t = _tree()
    return [found[i] for i in sorted(found)]


def read_quick():
    t = _open('Quick panel')
    pages = len([n for n in t if re.match(r'Page \d+ of \d+', n['desc'] or '')]) or 1
    order, seen = [], set()
    avail = [n['desc'].split(',')[0] for n in t if n['id'] == 'add_icon']
    for p in range(pages):
        for n in sorted((n for n in t if n['id'] == 'iconApp' and 'hold to reorder' in n['desc']), key=lambda n: (n['b'][1], n['b'][0])):
            nm = n['desc'].split(',')[0]
            if nm not in seen and n['b'][2] - n['b'][0] > 120:      # skip the half-visible next page
                seen.add(nm); order.append(nm)
        if p < pages - 1:
            _adb('shell', 'input', 'swipe', '1150', '980', '300', '980', '350'); time.sleep(1.3)
            t = _tree()
    return {'buttons': order, 'available': avail}


def _run(op, name=None):
    global _state
    try:
        if op == 'read':
            out = {'apps': read_apps(), 'tiles': read_tiles(), 'quick': read_quick()}
            _state = {'state': 'done', 'op': op, 'at': int(time.time()), 'reading': out}
        elif op in ('quick_remove', 'quick_add'):
            t = _open('Quick panel')
            want = name + (',Delete' if op == 'quick_remove' else ',Add')
            n = next((n for n in t if n['desc'] == want), None)
            if not n: raise LayoutError('"%s" not visible on the quick panel screen' % name)
            _tap(n['cx'], n['cy'])
            prev = _state.get('reading') or {}
            prev['quick'] = read_quick()
            _state = {'state': 'done', 'op': op, 'name': name, 'at': int(time.time()), 'reading': prev}
        elif op == 'tile_remove':
            # name is "<position>:<label>" so a repeated tile (several Heart tiles) removes the right one.
            pos, _, label = name.partition(':')
            if not pos.isdigit(): raise LayoutError('tile position missing')
            t = _manage_tiles(); n = None
            for _ in range(6):
                c = _tile_cards(t).get(int(pos))
                if c and c['name'] == label:
                    card = c['card']
                    n = next((x for x in t if x['id'] == 'imgDeleteView' and card['b'][0] <= x['cx'] <= card['b'][2]
                              and card['b'][1] <= x['cy'] <= card['b'][3]), None)
                    if n: break
                _adb('shell', 'input', 'swipe', '720', '2600', '720', '900', '500'); time.sleep(1.5); t = _tree()
            if not n: raise LayoutError('tile %s (%s) not found' % (pos, label))
            _tap(n['cx'], n['cy']); t = _tree()
            save = _find(t, text='Save')
            if save: _tap(save['cx'], save['cy'], wait=2)
            prev = _state.get('reading') or {}
            prev['tiles'] = read_tiles()
            _state = {'state': 'done', 'op': op, 'name': name, 'at': int(time.time()), 'reading': prev}
    except LayoutError as e:
        _state = dict(_state, state='failed', op=op, error=str(e), at=int(time.time()))
    except Exception as e:
        _state = dict(_state, state='failed', op=op, error=type(e).__name__ + ': ' + str(e)[:200], at=int(time.time()))
    finally:
        try: _leave()
        except Exception: pass
        _save()
        _lock.release()


def start(op, name=None):
    global _state
    if op not in ('read', 'quick_remove', 'quick_add', 'tile_remove'):
        return {'ok': False, 'error': 'unknown op'}
    if op != 'read' and (not isinstance(name, str) or not 0 < len(name) < 60):
        return {'ok': False, 'error': 'name needed'}
    if not _lock.acquire(blocking=False):
        return {'ok': False, 'error': 'Phantom is already working Galaxy Wearable.'}
    _state = dict(_state, state='running', op=op, name=name, started=int(time.time()))
    threading.Thread(target=_run, args=(op, name), name='phantom-layout', daemon=True).start()
    return {'ok': True, 'state': 'running'}


def handle(handler, parsed, post=False):
    from api.helpers import j
    if not post:
        return j(handler, _state, extra_headers={'Cache-Control': 'no-store'})
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        body = json.loads(handler.rfile.read(length)) if 0 < length <= 1024 else {}
    except (ValueError, TypeError):
        body = {}
    r = start(body.get('op'), body.get('name'))
    return j(handler, r, status=200 if r.get('ok') else 409)
