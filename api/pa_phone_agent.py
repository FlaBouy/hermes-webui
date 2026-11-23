"""Biggy's hands on the Planner phone: show the visual phone, find apps, open and use them.

Bounded adb actions on the one linked phone. Every call resolves the phone through the
link keeper (USB first, fixed Wi-Fi port otherwise). Password fields are never read or typed into.
"""
from __future__ import annotations

import contextvars

import re
import threading
import time
import xml.etree.ElementTree as ET

_lock = threading.Lock()
_view = {'seq': 0, 'rev': 0, 'open': False, 'device': '', 'at': 0.0}
# Phantom (Rick 2026-11-21): Stop holds Biggy off the phone until Rick resumes; Rick's own controls are not affected.
# The last thing Biggy did on the phone is kept so the Phantom pane can open and caption it live.
_control = {'stopped': False, 'since': 0.0, 'last': '', 'last_at': 0.0, 'act': 0, 'recent': []}


class PhoneStopped(PermissionError):
    """Rick pressed Stop in the Phantom pane: Biggy does nothing on the phone until Resume."""


def stop(on: bool) -> dict:
    with _lock:
        _control['stopped'] = bool(on)
        _control['since'] = time.time()
    return control_state()


def check_stop() -> None:
    if _control['stopped']:
        raise PhoneStopped('phone_stopped')


VISUAL_MANAGED = contextvars.ContextVar("phone_visual_managed", default=False)

def note(text: str) -> None:
    """Biggy is about to act on the phone: caption it for the Phantom pane (which opens on it)."""
    with _lock:
        _control['last'] = ' '.join(str(text or '').split())[:120]
        _control['last_at'] = time.time()
        _control['act'] += 1
        _control['recent'] = (_control['recent'] + [{'n': _control['act'], 'text': _control['last'], 'at': _control['last_at'], 'visual_managed': VISUAL_MANAGED.get()}])[-12:]


def control_state() -> dict:
    with _lock:
        return {'stopped': _control['stopped'], 'since': _control['since'], 'act': _control['act'],
                'last': _control['last'], 'last_at': _control['last_at'], 'rev': _view['rev'],
                'recent': list(_control['recent'])}
_DUMP = '/sdcard/argus-window.xml'
_GENERIC = {'com', 'org', 'net', 'io', 'co', 'android', 'google', 'apps', 'app', 'mobile', 'sec', 'samsung',
            'client', 'main', 'free', 'pro', 'www', 'us', 'inc', 'katana', 'gm', 'activity', 'launcher'}
# Names people say -> package. Only used when that package has a launcher icon on this phone.
ALIASES = {
    'gmail': 'com.google.android.gm', 'mail': 'com.google.android.gm', 'chrome': 'com.android.chrome',
    'maps': 'com.google.android.apps.maps', 'google maps': 'com.google.android.apps.maps',
    'messages': 'com.google.android.apps.messaging', 'texts': 'com.google.android.apps.messaging',
    'calendar': 'com.google.android.calendar', 'google calendar': 'com.google.android.calendar',
    'contacts': 'com.google.android.contacts', 'photos': 'com.google.android.apps.photos',
    'youtube': 'com.google.android.youtube', 'youtube music': 'com.google.android.apps.youtube.music',
    'drive': 'com.google.android.apps.docs', 'play store': 'com.android.vending',
    'google': 'com.google.android.googlequicksearchbox',
    'phone': 'com.samsung.android.dialer', 'dialer': 'com.samsung.android.dialer', 'camera': 'com.sec.android.app.camera',
    'gallery': 'com.sec.android.gallery3d', 'settings': 'com.android.settings', 'clock': 'com.sec.android.app.clockpackage',
    'calculator': 'com.sec.android.app.popupcalculator', 'my files': 'com.sec.android.app.myfiles',
    'samsung notes': 'com.samsung.android.app.notes', 'facebook': 'com.facebook.katana', 'messenger': 'com.facebook.orca',
    'instagram': 'com.instagram.android', 'threads': 'com.instagram.barcelona', 'whatsapp': 'com.whatsapp',
    'pandora': 'com.pandora.android', 'spotify': 'com.spotify.music', 'amazon': 'com.amazon.mShop.android.shopping',
    'doordash': 'com.dd.doordash', 'chatgpt': 'com.openai.chatgpt', 'claude': 'com.anthropic.claude',
    'duckduckgo': 'com.duckduckgo.mobile.android', 'ecobee': 'com.ecobee.athenamobile', 'onedrive': 'com.microsoft.skydrive',
    'outlook': 'com.microsoft.office.outlook', 'teams': 'com.microsoft.teams', 'myradar': 'com.acmeaom.android.myradar',
    'weather underground': 'com.wunderground.android.weather', 'wunderground': 'com.wunderground.android.weather',
    'heos': 'com.dnm.heos.phone', 'tuya': 'com.tuya.smart', 'netflix': 'com.netflix.mediaclient',
    'twitter': 'com.twitter.android', 'waze': 'com.waze', 'uber': 'com.ubercab',
}
# phone-labels01: real app names read from this phone (verified labels only), kept in a file outside the repository.
# A missing or unreadable file only means the alias and package-name logic below is used, exactly as before.
_LABELS = {'at': 0.0, 'mtime': None, 'map': {}}


def _label_map() -> dict:
    import json, os
    now = time.monotonic()
    if _LABELS['mtime'] is not None and now - _LABELS['at'] < 30:
        return _LABELS['map']
    path = os.environ.get('BIGGY_PHONE_LABELS') or os.path.expanduser('~/.hermes/profiles/biggy/phone-app-labels.json')
    try:
        mtime = os.stat(path).st_mtime
        if mtime != _LABELS['mtime']:
            with open(path, encoding='utf-8') as fh:
                rows = json.load(fh)
            _LABELS['map'] = {str(r['package']): str(r['label']).strip() for r in rows
                              if isinstance(r, dict) and r.get('package') and str(r.get('label') or '').strip()}
            _LABELS['mtime'] = mtime
    except (OSError, ValueError, TypeError, KeyError):
        _LABELS['map'], _LABELS['mtime'] = {}, -1.0
    _LABELS['at'] = now
    return _LABELS['map']


def _norm(value) -> str:
    return re.sub(r'[^a-z0-9]+', ' ', str(value or '').casefold()).strip()


def _phone():
    from api import pa_phone_device as phone
    return phone


def _device() -> str:
    from api import pa_phone_link
    rows = [d['id'] for d in _phone().devices()['devices'] if d.get('state') == 'device']
    if not rows:
        raise ValueError('The phone is not connected. Plug it in by USB, unlock it, and try again.')
    saved = pa_phone_link.status().get('serial') or ''
    chosen = pa_phone_link.resolve(saved, rows) if saved else ''
    return chosen if chosen in rows else rows[0]


def _ready(device: str) -> None:
    """Wake the display; Biggy never unlocks the phone himself. Refused while Rick has pressed Stop."""
    check_stop()
    from api import pa_phone_screen
    pa_phone_screen.wake(device)
    if pa_phone_screen.locked(device):
        _signal(device, want_open=True)
        raise PermissionError('The phone is locked. Rick unlocks it (on the phone or in the Visual Phone); Biggy does not enter the PIN.')


# -- Visual phone in the GUI -------------------------------------------------

def view_state() -> dict:
    with _lock:
        return {'seq': _view['seq'], 'rev': _view['rev'], 'open': _view['open'], 'device': _view['device'],
                'age': round(max(0.0, time.time() - _view['at']), 1) if _view['at'] else None}


def _signal(device: str, *, want_open) -> None:
    """rev tells an open visual phone to refresh; seq tells the GUI to open or close it.

    want_open: True = open it (re-announced every time, so a pane Rick closed by hand reopens),
    False = close it, None = leave it as it is and only refresh.
    """
    with _lock:
        _view['rev'] += 1
        _view['at'] = time.time()
        if device:
            _view['device'] = device
        if want_open is not None and not VISUAL_MANAGED.get():
            _view['open'] = bool(want_open)
            _view['seq'] += 1


def show(open_view: bool = True) -> dict:
    _signal(_device() if open_view else '', want_open=bool(open_view))
    return {'ok': True, 'detail': 'Visual phone is opening in the right-hand pane.' if open_view else 'Visual phone closed.'}


# -- Apps ----------------------------------------------------------------------

def _launcher_packages(device: str) -> list[str]:
    out = _phone().run(['-s', device, 'shell', 'cmd', 'package', 'query-activities', '--brief',
                        '-a', 'android.intent.action.MAIN', '-c', 'android.intent.category.LAUNCHER'])
    found = []
    for line in out.splitlines():
        match = re.fullmatch(r'\s*([A-Za-z0-9_.]+)/[A-Za-z0-9_.$]+\s*', line)
        if match and match.group(1) not in found:
            found.append(match.group(1))
    return sorted(found)


def _guess_name(package: str) -> str:
    label = _label_map().get(package)
    return label or _package_name(package)


def _package_name(package: str) -> str:
    for name, pkg in ALIASES.items():
        if pkg == package:
            return name.title()
    parts = [p for p in package.split('.') if p.casefold() not in _GENERIC]
    return (parts[-1] if parts else package.split('.')[-1]).replace('_', ' ').title()


def apps(query: str = '') -> dict:
    device = _device()
    rows = [{'name': _guess_name(p), 'package': p} for p in _launcher_packages(device)]
    q = _norm(query).replace(' ', '')
    if q:
        rows = [r for r in rows if q in _norm(r['name']).replace(' ', '') or q in r['package'].casefold().replace('.', '')]
    return {'ok': True, 'count': len(rows), 'apps': rows[:150],
            'detail': 'Apps with a launcher icon on the phone. Names are best guesses from the package name; '
                      'open one with pa_phone_open_app.'}


def resolve_app(name: str, packages: list[str]) -> tuple[str, list[str]]:
    """Return (package, []) for one clear match, or ('', candidates)."""
    raw = str(name or '').strip()
    if raw in packages:
        return raw, []
    q = _norm(raw)
    if not q:
        raise ValueError('Say which app to open.')
    alias = ALIASES.get(q)
    if alias in packages:
        return alias, []
    squashed = q.replace(' ', '')
    # The app's own name on this phone decides before any guess from the package name.
    labels = {p: _norm(label) for p, label in _label_map().items() if p in packages}
    named = sorted(p for p, label in labels.items() if label.replace(' ', '') == squashed)
    installed = [p for p in named if not p.startswith('org.chromium.webapk.')]  # an installed app beats a web shortcut of the same name
    if len(installed) == 1:
        named = installed
    if named:
        return (named[0], []) if len(named) == 1 else ('', named[:8])
    said = [w for w in q.split() if w not in _FILLER]
    if said:
        whole = [p for p, label in labels.items() if all(w in label.split() for w in said)]
        if len(whole) == 1:
            return whole[0], []
    exact, partial = [], []
    for package in packages:
        segments = [s.casefold() for s in package.split('.') if s.casefold() not in _GENERIC]
        if squashed in segments or _norm(_package_name(package)).replace(' ', '') == squashed:
            exact.append(package)
        elif len(squashed) >= 3 and squashed in package.casefold().replace('.', ''):
            partial.append(package)
    pool = exact or partial
    if not pool:
        pool = _word_matches(q, packages)
    return (pool[0], []) if len(pool) == 1 else ('', pool[:8])


_FILLER = {'my', 'the', 'a', 'an', 'app', 'application', 'on', 'phone', 'open', 'please', 'and', 'for', 'of'}


def _word_matches(q: str, packages: list[str]) -> list[str]:
    """Apps whose known words best cover the spoken words ("stock portfolio" -> co.peeksoft.stocks).

    Used only when the whole phrase matched nothing. A spoken word counts when it equals an app word, when one
    begins the other (stock/stocks), or when it sits inside a longer app word (depot in thehomedepot).
    Returns every app tied for the most words covered; one app is a clear match, several are a question.
    """
    said = [w for w in q.split() if w not in _FILLER and len(w) >= 3]
    if not said:
        return []
    names = {}
    for alias, package in ALIASES.items():
        names.setdefault(package, set()).update(_norm(alias).split())
    for package, label in _label_map().items():
        names.setdefault(package, set()).update(_norm(label).split())
    best, winners = 0, []
    for package in packages:
        words = set(names.get(package, ()))
        for segment in package.split('.'):
            if segment.casefold() not in _GENERIC:
                words.update(w for w in re.split(r'[^a-z0-9]+', segment.casefold()) if w)
        score = sum(1 for s in said if any(
            s == w or (min(len(s), len(w)) >= 4 and (w.startswith(s) or s.startswith(w))) or (len(s) >= 4 and s in w)
            for w in words))
        if score > best:
            best, winners = score, [package]
        elif score and score == best:
            winners.append(package)
    return winners


def open_app(name: str) -> dict:
    device = _device()
    _ready(device)
    note('Open ' + str(name or '')[:60])
    packages = _launcher_packages(device)
    package, candidates = resolve_app(name, packages)
    if not package:
        if candidates:
            return {'ok': False, 'error': 'More than one app matches. Pick one and call again with its package.',
                    'candidates': [{'name': _guess_name(p), 'package': p} for p in candidates]}
        return {'ok': False, 'error': f'No app matching "{str(name)[:60]}" has an icon on the phone. Use pa_phone_apps to see '
                                      'what is installed, or read the home screen with pa_phone_screen and tap its icon.'}
    _phone().run(['-s', device, 'shell', 'monkey', '-p', package, '-c', 'android.intent.category.LAUNCHER', '1'])
    _settle(device, fallback=0)
    _signal(device, want_open=True)
    return {'ok': True, 'device':device, 'opened': _guess_name(package), 'package': package,
            'detail': 'App opened on the phone and the visual phone is showing it. Use pa_phone_screen to see what is on screen.'}


# -- Screen reading and input --------------------------------------------------

def _settle(device: str, fallback: float = .6) -> None:
    """Wait for the screen to stop changing. Uses the Phantom reader; without it, the old fixed pause."""
    try:
        from api import pa_phone_reader
        pa_phone_reader.settle(device)
        return
    except Exception:
        pass
    if fallback:
        time.sleep(fallback)


def _nodes(device: str) -> list[dict]:
    # phantom-reader01: fast read through the Phantom phone app; any failure falls back to the adb dump below.
    try:
        from api import pa_phone_reader
        return pa_phone_reader.nodes(device)
    except Exception:
        pass
    phone = _phone()
    try:
        phone.run(['-s', device, 'shell', 'uiautomator', 'dump', _DUMP])
        content = phone.run(['-s', device, 'shell', 'cat', _DUMP])
    finally:
        phone._cleanup_window_dump(device)
    rows = []
    for node in ET.fromstring(content).iter('node'):
        password = node.get('password') == 'true'
        label = '' if password else (node.get('text') or node.get('content-desc') or '')
        match = re.fullmatch(r'\[(\d+),(\d+)\]\[(\d+),(\d+)\]', node.get('bounds') or '')
        if not match:
            continue
        x1, y1, x2, y2 = map(int, match.groups())
        if x2 <= x1 or y2 <= y1:
            continue
        rows.append({'label': label[:200], 'clickable': node.get('clickable') == 'true', 'password': password,
                     'focused': node.get('focused') == 'true', 'editable': (node.get('class') or '').endswith('EditText'),
                     'x': (x1 + x2) // 2, 'y': (y1 + y2) // 2, 'area': (x2 - x1) * (y2 - y1)})
    return rows


def screen() -> dict:
    device = _device()
    _ready(device)
    note('Read the screen')
    seen, items = set(), []
    for row in _nodes(device):
        key = row['label'].casefold()
        if not row['label'] or key in seen:
            continue
        seen.add(key)
        items.append({'label': row['label'], 'kind': 'field' if row['editable'] else ('button' if row['clickable'] else 'text')})
    _signal(device, want_open=None)
    return {'ok': True, 'items': items[:120], 'count': len(items),
            'detail': 'What is on the phone screen now, top to bottom. Tap one by its label with pa_phone_act.'}


def _find(rows: list[dict], target: str) -> dict:
    want = _norm(target)
    if not want:
        raise ValueError('Say what to tap, using a label from pa_phone_screen.')
    labelled = [r for r in rows if r['label']]
    for test in (lambda l: l == want, lambda l: l.startswith(want), lambda l: want in l):
        hits = [r for r in labelled if test(_norm(r['label']))]
        if hits:
            hits.sort(key=lambda r: (not r['clickable'], r['area']))
            return hits[0]
    raise LookupError(f'Nothing on the screen is labelled "{str(target)[:60]}". Read the screen again; swipe if it is off screen.')


_KEYS = {'back': '4', 'home': '3', 'recents': '187', 'enter': '66'}
_SWIPES = {'swipe_up': (.5, .72, .5, .28), 'swipe_down': (.5, .28, .5, .72),
           'swipe_left': (.8, .5, .2, .5), 'swipe_right': (.2, .5, .8, .5)}
_NO_PASSWORD = 'Biggy does not type into password fields. Rick types that one.'


def act(action: str, target: str = '', text: str = '') -> dict:
    action = str(action or '').strip().casefold()
    device = _device()
    _ready(device)
    # Plain words for the pane: a finger swipe up scrolls the page down.
    note({'tap': 'Tap ' + str(target or '')[:60], 'type': 'Type text', 'swipe_up': 'Scroll down', 'swipe_down': 'Scroll up',
          'swipe_left': 'Swipe left', 'swipe_right': 'Swipe right'}.get(action, action.capitalize()))
    phone = _phone()
    if action in _KEYS:
        phone.run(['-s', device, 'shell', 'input', 'keyevent', _KEYS[action]])
        done = f'Pressed {action}.'
    elif action in _SWIPES:
        from api.pa_phone_screen import dimensions
        width, height = dimensions(device)
        a, b, c, d = _SWIPES[action]
        phone.run(['-s', device, 'shell', 'input', 'swipe', str(round(a * width)), str(round(b * height)),
                   str(round(c * width)), str(round(d * height)), '250'])
        done = 'Swiped.'
    elif action == 'tap':
        row = _find(_nodes(device), target)
        phone.run(['-s', device, 'shell', 'input', 'tap', str(row['x']), str(row['y'])])
        done = f'Tapped "{row["label"][:60]}".'
    elif action == 'type':
        value = str(text or '')
        if not value or len(value) > 500 or not re.fullmatch(r'[\x20-\x7e]+', value):
            raise ValueError('Text to type must be 1 to 500 plain keyboard characters.')
        rows = _nodes(device)
        if target:
            row = _find(rows, target)
            if row['password']:
                raise PermissionError(_NO_PASSWORD)
            phone.run(['-s', device, 'shell', 'input', 'tap', str(row['x']), str(row['y'])])
            _settle(device, fallback=.5)
            rows = _nodes(device)
        if any(r['password'] and r['focused'] for r in rows):
            raise PermissionError(_NO_PASSWORD)
        quoted = "'" + value.replace("'", "'\\''").replace(' ', '%s') + "'"
        phone.run(['-s', device, 'shell', 'input', 'text', quoted])
        done = 'Typed the text.'
    else:
        raise ValueError('Action must be tap, type, back, home, recents, enter, swipe_up, swipe_down, swipe_left or swipe_right.')
    _settle(device)
    _signal(device, want_open=True)
    return {'ok': True, 'detail': done + ' Read the screen with pa_phone_screen to confirm the result before the next step.'}
