"""Plain-language Smedley memory overview for the Smedley Resources pane (Rick 2026-11-20: "rebuild that pane so it
is more useful to the end user"). Read-only: it reads macOS counters, LM Studio's loaded-model list and ps; it never
loads, unloads or stops anything.

What it adds to the raw counters:
- Locked memory (macOS "wired"): on Apple silicon this is where loaded model weights and context caches sit. It
  cannot be compressed or swapped, so it is the first thing to look at when memory is tight.
- The models loaded on THIS Mac (LM Studio models on TD or Prometheus use their own memory and are left out), with
  size, context, slots and when each was last used.
- macOS services by name (root and system users), which per-process footprints cannot read.
- A verdict and "what you can do" lines in plain words.
"""
import getpass
import json
import os
import re
import subprocess
import threading
import time
from pathlib import Path

LMS = str(Path.home() / '.lmstudio' / 'bin' / 'lms')
GIB = 1073741824
IDLE_MODEL_S = 24 * 3600          # a loaded model unused this long is called out
SERVICE_UNUSUAL = GIB             # a macOS service above this is far beyond its normal size
SWAP_FULL = 0.85
SLOW_REFRESH_S = 15

_lock = threading.Lock()
_slow = {'at': 0.0, 'models': None, 'models_at_ms': None, 'services': None}
_refreshing = False


def _models():
    raw = subprocess.run([LMS, 'ps', '--json'], capture_output=True, timeout=8, check=True).stdout
    if len(raw) > 262144:
        raise ValueError('oversized model list')
    out = []
    for m in json.loads(raw):
        if not isinstance(m, dict) or m.get('deviceIdentifier') is not None:
            continue                    # loaded on another machine through LM Link
        last = m.get('lastUsedTime')
        out.append({'name': str(m.get('displayName') or m.get('identifier') or '?')[:80],
                    'identifier': str(m.get('identifier') or '')[:120],
                    'size_bytes': m.get('sizeBytes') if isinstance(m.get('sizeBytes'), int) else None,
                    'context': m.get('contextLength') if isinstance(m.get('contextLength'), int) else None,
                    'parallel': m.get('parallel') if isinstance(m.get('parallel'), int) else None,
                    'last_used_ms': last if isinstance(last, (int, float)) else None,
                    'status': str(m.get('status') or '')[:20]})
    out.sort(key=lambda r: -(r['size_bytes'] or 0))
    return out


def _services():
    me = getpass.getuser()
    raw = subprocess.run(['/bin/ps', '-axo', 'user=,rss=,comm='], capture_output=True, timeout=3, check=True).stdout
    rows = []
    for line in raw.decode('utf-8', 'replace').splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3 or parts[0] == me or not parts[1].isdigit():
            continue
        rows.append({'name': os.path.basename(parts[2].strip())[:60], 'user': parts[0][:32], 'bytes': int(parts[1]) * 1024})
    rows.sort(key=lambda r: -r['bytes'])
    for row in rows:
        row['unusual'] = row['bytes'] >= SERVICE_UNUSUAL
    return rows[:5]


def _refresh():
    global _refreshing
    try:
        models = services = None
        try:
            models = _models()
        except Exception:
            pass
        try:
            services = _services()
        except Exception:
            pass
        with _lock:
            _slow.update(at=time.time(), models=models, services=services,
                         models_at_ms=int(time.time() * 1000) if models is not None else None)
    finally:
        _refreshing = False


def _slow_readings():
    """Models and services change slowly and lms takes a moment, so they refresh in the background every 15 s and
    the 2-second sample never waits on them."""
    global _refreshing
    with _lock:
        if time.time() - _slow['at'] > SLOW_REFRESH_S and not _refreshing:
            _refreshing = True
            threading.Thread(target=_refresh, name='smedley-overview-refresh', daemon=True).start()
        return dict(_slow)


def _vm_pages(vm_text, label):
    page = re.search(r'page size of (\d+) bytes', vm_text or '')
    count = re.search(r'(?m)^' + re.escape(label) + r':\s+(\d+)\.', vm_text or '')
    return int(page[1]) * int(count[1]) if page and count else None


def _gb(value):
    return '%.1f GB' % (value / GIB)


def _ago(seconds):
    days = int(seconds // 86400)
    if days >= 1:
        return '%d day%s' % (days, '' if days == 1 else 's')
    hours = int(seconds // 3600)
    return '%d hour%s' % (hours, '' if hours == 1 else 's')


def build(metrics, vm_text, now=None, slow=None):
    now = time.time() if now is None else now
    slow = _slow_readings() if slow is None else slow
    total, used = metrics.get('ram_total_bytes'), metrics.get('ram_used_bytes')
    available, compressed = metrics.get('ram_available_bytes'), metrics.get('compressed_physical_bytes')
    locked = _vm_pages(vm_text, 'Pages wired down')
    swap_used, swap_total = metrics.get('swap_used_bytes'), metrics.get('swap_total_bytes')
    pressure = metrics.get('memory_pressure')
    models, services = slow.get('models'), slow.get('services')

    num = lambda v: isinstance(v, (int, float)) and not isinstance(v, bool) and v >= 0
    layout = None
    if all(num(v) for v in (total, used, available, locked, compressed)):
        layout = {'total_bytes': total, 'locked_bytes': locked, 'compressed_bytes': compressed,
                  'apps_bytes': max(0, used - locked - compressed), 'available_bytes': available}

    swap_share = swap_used / swap_total if num(swap_used) and num(swap_total) and swap_total else None
    level = {'normal': 'ok', 'warning': 'tight', 'critical': 'strained'}.get(pressure, 'unknown')
    if level == 'tight' and swap_share is not None and swap_share >= 0.9:
        level = 'strained'
    free_text = (' ' + _gb(available) + ' free or reclaimable.') if num(available) else ''
    verdict = {'ok': 'Memory is fine.' + free_text,
               'tight': 'Memory is tight. macOS is compressing and swapping to keep up.' + free_text,
               'strained': 'Memory is strained. Expect slow replies until something is freed.' + free_text,
               'unknown': 'macOS did not report its memory pressure, so no verdict.'}[level]

    advice = []
    for m in models or []:
        last = m.get('last_used_ms')
        size = (' (' + _gb(m['size_bytes']) + ')') if m.get('size_bytes') else ''
        if last is None:
            advice.append(m['name'] + size + ' is loaded but has not been used since it was loaded. Unloading it frees that memory.')
        elif now - last / 1000 >= IDLE_MODEL_S:
            advice.append(m['name'] + size + ' is loaded but has not been used in ' + _ago(now - last / 1000) + '. Unloading it frees that memory.')
    if swap_share is not None and swap_share >= SWAP_FULL:
        advice.append('Swap is ' + _gb(swap_used) + ' of ' + _gb(swap_total) + ' full. It only drains as those pages are '
                      'needed again; restarting Smedley clears it.')
    for s in services or []:
        if s.get('unusual'):
            advice.append(s['name'] + ' (a macOS service) is using ' + _gb(s['bytes']) + ', far above normal. '
                          'Restarting Smedley clears it.')
    if not advice and level == 'ok':
        advice.append('Nothing needs doing.')

    return {'schema': 'biggy.smedley_overview.v1', 'verdict': {'level': level, 'text': verdict}, 'advice': advice,
            'layout': layout, 'swap': {'used_bytes': swap_used, 'total_bytes': swap_total},
            'models': models, 'models_sampled_at_ms': slow.get('models_at_ms'),
            'model_bytes': sum(m['size_bytes'] or 0 for m in models) if models else None,
            'services': services}
