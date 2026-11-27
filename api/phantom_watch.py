"""Phantom pane, Watch view (Rick 2026-11-21; link rework 2026-11-22: no adb in daily use).

Everything goes Smedley -> Phantom phone app (its link server on the phone's Tailscale address, bearer token in
~/.biggy-phantom/link.json) -> Phantom watch app over the Wear Data Layer (Bluetooth). No watch Wi-Fi, no adb.

GET  /api/biggy/pa/phantom/watch                  -> link + watch info + faces built here + last install
GET  /api/biggy/pa/phantom/watch/preview?face=ID  -> the face's preview picture (PNG)
POST /api/biggy/pa/phantom/watch/install {"face"} -> builds/validates the face here, hands it to the watch through the phone
POST /api/biggy/pa/phantom/watch/rpc {"op","args"} -> watch utility: info | apps | faces | launch {"package"}
Face builder (Rick 2026-11-24, api/phantom_face_builder.py): GET ...?design=ID or ?preset=NAME, and rpc ops
design_preview / design_save / design_image / face_import.
"""
import base64
import importlib.util
import json
import re
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

FACES = Path('/Users/rick/Projects/phantom/watchfaces')
LINK = Path('/Users/rick/.biggy-phantom/link.json')
OPS = {'info', 'apps', 'faces', 'launch'}
_ID = re.compile(r'^[a-z0-9][a-z0-9-]{0,40}$')
_PKG = re.compile(r'^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$')
_lock = threading.Lock()
_last = {'state': 'idle'}


class LinkError(Exception):
    pass


def _link(method, path, body=None, timeout=20):
    try:
        cfg = json.loads(LINK.read_text())
    except (OSError, ValueError):
        raise LinkError('Phantom link is not set up on Smedley.')
    req = urllib.request.Request('http://%s:%d%s' % (cfg['host'], int(cfg.get('port', 8823)), path), method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={'Authorization': 'Bearer ' + cfg['token'], 'Content-Type': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        raise LinkError('Phone link refused (%d).' % e.code)
    except (OSError, ValueError):
        raise LinkError('The phone link is not answering (Phantom 0.4.0 on the phone, Tailscale up).')


def rpc(op, args=None, timeout_ms=12000):
    if op not in OPS:
        return {'ok': False, 'error': 'unknown op'}
    args = args if isinstance(args, dict) else {}
    if op == 'launch' and not _PKG.match(str(args.get('package', ''))):
        return {'ok': False, 'error': 'bad package name'}
    try:
        return _link('POST', '/watch', {'op': op, 'args': args, 'timeout_ms': timeout_ms}, timeout=timeout_ms / 1000 + 10)
    except LinkError as e:
        return {'ok': False, 'error': str(e)}


def data_set(items, timeout_ms=15000):
    """Biggy data for watch faces (Rick 2026-11-24): hand the changed values to the Phantom watch app. Called by the feed
    (/Users/rick/Projects/phantom/watchfaces/face_data_feed.py), not by the pane, so it is not one of the pane's OPS."""
    if not isinstance(items, dict) or not items:
        return {'ok': False, 'error': 'nothing to send'}
    try:
        return _link('POST', '/watch', {'op': 'data_set', 'args': {'items': items}, 'timeout_ms': timeout_ms}, timeout=timeout_ms / 1000 + 10)
    except LinkError as e:
        return {'ok': False, 'error': str(e)}


def _faces():
    out = []
    for d in sorted((FACES / 'faces').iterdir()):
        if not d.is_dir() or not _ID.match(d.name) or not (d / 'AndroidManifest.xml').exists():
            continue
        apk = FACES / 'out' / ('local.biggy.phantom.watchfacepush.%s.apk' % d.name.replace('-', '_'))
        name, editable = d.name.replace('-', ' ').title(), False
        try:                                   # a face made in the builder carries its design (and its own name)
            design = json.loads((d / 'design.json').read_text())
            name, editable = str(design.get('name') or name)[:30], True
        except (OSError, ValueError, AttributeError):
            try:                               # a face imported from another tool carries the name it was given;
                name = str(json.loads((d / 'imported.json').read_text()).get('name') or name)[:30]
                editable = True                # the builder cuts it into its parts when it is first opened
            except (OSError, ValueError, AttributeError):
                pass
        out.append({'id': d.name, 'name': name, 'editable': editable,
                    'preview': (d / 'res' / 'drawable-nodpi' / 'preview.png').exists(),
                    'built': apk.exists(), 'built_at': int(apk.stat().st_mtime) if apk.exists() else None})
    return out


def status() -> dict:
    out = {'schema': 'biggy.phantom.watch.v2', 'faces': _faces(), 'last_install': dict(_last)}
    try:
        h = _link('GET', '/health', timeout=8)
    except LinkError as e:
        out.update(link=False, link_error=str(e))
        return out
    watches = h.get('watches') or []
    if isinstance(h.get('last_face'), dict):
        out['last_face'] = h['last_face']
    out.update(link=True, phone_app=h.get('phantom'), watch_connected=bool(watches),
               watch_name=(watches[0].get('name') if watches else 'Galaxy Watch5 Pro'))
    if watches:
        # Don't make every status read wait on a watch app that can't answer (0.3.x): after a miss, skip 60 s.
        global _info_miss
        if time.time() - _info_miss < 60:
            out['info'], out['info_error'] = None, _info_err
        else:
            info = rpc('info', timeout_ms=4000)
            out['info'] = info.get('data') if info.get('ok') else None
            if not info.get('ok'):
                _remember_miss(info.get('error'))
                out['info_error'] = info.get('error')
    return out


_info_miss, _info_err = 0.0, ''


def _remember_miss(err):
    global _info_miss, _info_err
    _info_miss, _info_err = time.time(), err or 'no answer'


def _build(face):
    spec = importlib.util.spec_from_file_location('phantom_build_face', FACES / 'build_face.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    _package, signed, report = mod.build(str(FACES / 'faces' / face))
    return Path(signed), mod.token_of(report)


def _run(face):
    global _last
    try:
        signed, token = _build(face)
        # A dozing watch takes ~30 s to install (measured 2026-11-22); the phone waits up to 90 s.
        r = _link('POST', '/face', {'apk_b64': base64.b64encode(signed.read_bytes()).decode(), 'token': token, 'activate': True},
                  timeout=120 if signed.stat().st_size <= 90 * 1024 else 300)      # a face over 90 KB goes to the watch as a stream
        rep = r.get('report') or {}
        if r.get('pending'):
            _last = {'state': 'sent', 'face': face, 'finished': int(time.time()), 'detail': 'Sent; the watch has not reported yet.'}
            return
        ok = bool(r.get('ok') and rep.get('ok'))
        detail = (rep.get('activate') or 'installed') if ok else (rep.get('error') or r.get('error') or 'no answer')
        _last = {'state': 'installed' if ok else 'failed', 'face': face, 'finished': int(time.time()), 'detail': str(detail)[:600]}
    except (LinkError, SystemExit) as exc:
        _last = {'state': 'failed', 'face': face, 'finished': int(time.time()), 'detail': str(exc)[:600]}
    except Exception as exc:
        _last = {'state': 'failed', 'face': face, 'finished': int(time.time()), 'detail': type(exc).__name__ + ': ' + str(exc)[:300]}
    finally:
        _lock.release()


def install(face) -> dict:
    global _last
    if not isinstance(face, str) or not _ID.match(face) or face not in {f['id'] for f in _faces()}:
        return {'ok': False, 'error': 'unknown face'}
    if not _lock.acquire(blocking=False):
        return {'ok': False, 'error': 'An install is already running.'}
    _last = {'state': 'installing', 'face': face, 'started': int(time.time())}
    threading.Thread(target=_run, args=(face,), name='phantom-watch-face', daemon=True).start()
    return {'ok': True, 'state': 'installing', 'face': face}


def delete(face) -> dict:
    """Delete button (Rick 2026-11-22 04:50): takes a face out of the library. Moved to faces/_archived/, not erased."""
    if not isinstance(face, str) or not _ID.match(face) or face not in {f['id'] for f in _faces()}:
        return {'ok': False, 'error': 'unknown face'}
    if _last.get('state') == 'installing' and _last.get('face') == face:
        return {'ok': False, 'error': 'That face is installing right now.'}
    stamp = time.strftime('%Y%m%d-%H%M%S')
    arch = FACES / 'faces' / '_archived'
    arch.mkdir(exist_ok=True)
    (FACES / 'faces' / face).rename(arch / ('%s-%s' % (face, stamp)))
    apk = FACES / 'out' / ('local.biggy.phantom.watchfacepush.%s.apk' % face.replace('-', '_'))
    if apk.exists():
        apk.rename(arch / ('%s-%s.apk' % (face, stamp)))
    return {'ok': True, 'deleted': face, 'archived_to': str(arch)}


def _live_preview(face, battery):
    import tempfile
    spec = importlib.util.spec_from_file_location('phantom_render_preview', FACES / 'render_preview.py')
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    now = time.localtime()
    with tempfile.NamedTemporaryFile(suffix='.png', delete=False) as fh:
        out = Path(fh.name)
    try:
        mod.render(FACES / 'faces' / face, overrides={'BATTERY_PERCENT': battery, 'DAY': now.tm_mday,
                   'DAY_OF_WEEK_S': time.strftime('%a', now).upper()}, target=out,
                   at=(now.tm_hour % 12, now.tm_min, now.tm_sec))
        return out.read_bytes()
    finally:
        out.unlink(missing_ok=True)


def _body(handler, cap=4096):
    try:
        length = int(handler.headers.get('Content-Length', '0'))
        body = json.loads(handler.rfile.read(length)) if 0 < length <= cap else None
        return body if isinstance(body, dict) else {}
    except (ValueError, TypeError):
        return {}


def handle(handler, parsed, post=False):
    from api.helpers import j
    if parsed.path.endswith('/preview'):
        from urllib.parse import parse_qs
        q = parse_qs(parsed.query)
        face = (q.get('face') or [''])[0]
        png = FACES / 'faces' / face / 'res' / 'drawable-nodpi' / 'preview.png'
        if not _ID.match(face) or not png.exists():
            return j(handler, {'error': 'no preview'}, status=404)
        data = png.read_bytes()
        batt = (q.get('battery') or [''])[0]
        if batt.isdigit() and int(batt) <= 100:
            # Live preview (Rick 2026-11-22 04:55): the watch's real battery, today's date, the current time.
            try:
                data = _live_preview(face, int(batt))
            except Exception:
                pass
        handler.send_response(200)
        handler.send_header('Content-Type', 'image/png')
        handler.send_header('Content-Length', str(len(data)))
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(data)
        return None
    if not post:
        from urllib.parse import parse_qs
        q = parse_qs(parsed.query)
        if 'export' in q:                      # the built, signed face file, as a download
            from api import phantom_face_builder as builder
            made = builder.export((q.get('export') or [''])[0])
            if made is None:
                return j(handler, {'error': 'That face could not be built for export.'}, status=404)
            handler.send_response(200)
            handler.send_header('Content-Type', 'application/vnd.android.package-archive')
            handler.send_header('Content-Disposition', 'attachment; filename="%s"' % made[0])
            handler.send_header('Content-Length', str(len(made[1])))
            handler.send_header('Cache-Control', 'no-store')
            handler.end_headers()
            handler.wfile.write(made[1])
            return None
        if 'design' in q or 'preset' in q:
            from api import phantom_face_builder as builder
            result = builder.get((q.get('design') or [''])[0], (q.get('preset') or [''])[0])
            return j(handler, result, status=200 if result.get('ok') else 404, extra_headers={'Cache-Control': 'no-store'})
        return j(handler, status(), extra_headers={'Cache-Control': 'no-store'})
    body = _body(handler, 34 * 1024 * 1024 if parsed.path.endswith('/rpc') else 4096)     # room for an imported face file
    from api import phantom_face_builder as builder
    if parsed.path.endswith('/rpc') and body.get('op') in builder.OPS:
        if body['op'] != 'design_preview':
            result = builder.rpc(body)
            return j(handler, result, status=200 if result.get('ok') else 409)
        try:
            data, parts = builder.preview_parts(body.get('design'), body.get('at'), body.get('battery'), body.get('ambient'), body.get('style'),
                                                body.get('data'), body.get('look'), body.get('solo'))
        except Exception:
            return j(handler, {'error': 'no preview'}, status=422)
        handler.send_response(200)
        handler.send_header('Content-Type', 'image/png')
        handler.send_header('X-Phantom-Parts', json.dumps(parts)[:60000])      # which imported parts are drawn in this picture
        handler.send_header('Content-Length', str(len(data)))
        handler.send_header('Cache-Control', 'no-store')
        handler.end_headers()
        handler.wfile.write(data)
        return None
    if parsed.path.endswith('/delete'):
        result = delete(body.get('face'))
        return j(handler, result, status=200 if result.get('ok') else 409)
    if parsed.path.endswith('/rpc'):
        result = rpc(body.get('op'), body.get('args'))
        return j(handler, result, status=200)
    result = install(body.get('face'))
    return j(handler, result, status=200 if result.get('ok') else 409)
