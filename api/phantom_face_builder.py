"""Phantom pane, Watch view: the face builder (Rick 2026-11-24: our own Watch Face Studio-style tool).

A face made here is a design (layers of parts) kept as faces/<id>/design.json beside the generated face folder, so the
existing Install / Delete buttons and the build-sign-validate pipeline treat it like any other face. Hand-written
faces (no design.json) are never opened or overwritten by the builder. A face imported from another tool is cut into
its parts (face_import.to_design) and carries a design like any other, so it opens here too.

Reached through the Watch view's existing routes (api/phantom_watch.py):
GET  /api/biggy/pa/phantom/watch?design=ID      -> that face's design + the builder catalog
GET  /api/biggy/pa/phantom/watch?preset=analog  -> a starting design (analog | digital | blank) + the catalog
POST /api/biggy/pa/phantom/watch/rpc {"op":"design_preview","design",...} -> PNG of the design as it would be built
POST /api/biggy/pa/phantom/watch/rpc {"op":"design_save","design","new"}  -> writes the face folder
POST /api/biggy/pa/phantom/watch/rpc {"op":"design_image","data_b64"}     -> stores a picture for a Picture part
POST /api/biggy/pa/phantom/watch/rpc {"op":"face_import","name","data_b64"} -> adds a face made in another tool
"""
import base64
import binascii
import io
import importlib.util
import json
import re
import shutil
import sys
import tempfile
import threading
import time
from pathlib import Path

FACES = Path('/Users/rick/Projects/phantom/watchfaces')
OPS = {'design_map', 'design_preview', 'design_save', 'design_image', 'design_font', 'design_bitmap_font', 'design_anim', 'design_build', 'expr_check', 'face_import'}
MAX_FACES = 60
_ID = re.compile(r'^[a-z][a-z0-9-]{0,40}$')
_lock = threading.Lock()          # the generator and the preview renderer are not written for two callers at once
_mods = {}


def _mod(name):
    """face_design / render_preview from the Phantom project, reloaded when the file changes."""
    if name != 'wff_expr':
        _mod('wff_expr')              # both import the formula engine by name; keep it current first
    path = FACES / (name + '.py')
    stamp = path.stat().st_mtime
    hit = _mods.get(name)
    if hit and hit[0] == stamp:
        return hit[1]
    if str(FACES) not in sys.path:
        sys.path.insert(0, str(FACES))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod          # face_design imports render_preview and face_helpers by these names
    spec.loader.exec_module(mod)
    _mods[name] = (stamp, mod)
    return mod


def design_of(face):
    """The saved design of a builder-made face, or None for a hand-written face."""
    if not isinstance(face, str) or not _ID.match(face):
        return None
    path = FACES / 'faces' / face / 'design.json'
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return None


def get(face=None, preset=None) -> dict:
    fd = _mod('face_design')
    if face:
        raw = design_of(face)
        if raw is None:
            raw = adopt(face)                  # a face imported before imports opened in the builder
        if raw is None:
            return {'ok': False, 'error': 'That face was not made in the builder.'}
        design = fd.clean(raw)
        design['id'] = face
        return {'ok': True, 'design': design, 'new': False, 'catalog': fd.catalog(FACES / 'fonts')}
    design = fd.preset(preset if preset in ('analog', 'digital', 'blank') else 'analog')
    return {'ok': True, 'design': design, 'new': True, 'catalog': fd.catalog(FACES / 'fonts')}


# The builder's test data (its Run panel): name the page sends -> the watch data it stands for, with its range.
TEST_DATA = {'steps': ('STEP_COUNT', 0, 100000), 'heart': ('HEART_RATE', 0, 250), 'unread': ('UNREAD_NOTIFICATION_COUNT', 0, 99),
             'temp': ('WEATHER.TEMPERATURE', -60, 140), 'rain': ('WEATHER.CHANCE_OF_PRECIPITATION', 0, 100),
             'day': ('WEATHER.IS_DAY', 0, 1), 'charging': ('BATTERY_CHARGING_STATUS', 0, 1),
             'tiltx': ('ACCELEROMETER_ANGLE_X', -90, 90), 'tilty': ('ACCELEROMETER_ANGLE_Y', -90, 90)}


_biggy = {'values': None, 'at': 0.0, 'busy': False}


def _biggy_live(design):
    """Live Biggy values for the preview's Biggy data slots, by channel (None = draw the samples). Read in the background and
    kept for a minute, so a preview never waits on it; the first preview after a quiet spell shows samples, the next is live."""
    try:
        used = any(str(l.get('source', '')).startswith('biggy_') for l in design.get('layers', []) if isinstance(l, dict))
    except AttributeError:
        return None
    if not used or not (FACES / 'face_data_feed.py').exists():        # only the real library has live data behind it
        return None
    if time.time() - _biggy['at'] > 60 and not _biggy['busy']:
        _biggy['busy'] = True

        def read():
            try:
                _biggy['values'] = _mod('face_data').collect()
            except Exception:
                _biggy['values'] = None
            _biggy['at'], _biggy['busy'] = time.time(), False
        threading.Thread(target=read, daemon=True, name='phantom-face-biggy-values').start()
    return _biggy['values']


def preview(design, at=None, battery=None, ambient=False, style=None, data=None, look=None) -> bytes:
    """PNG of the design exactly as the generator would build it, with today's date and the given time/battery."""
    return preview_parts(design, at, battery, ambient, style, data, look)[0]


def face_map(design, at=None, battery=None, ambient=False, style=None, data=None, look=None) -> dict:
    """The editor's map of the face as it is drawn right now: for each part its drawn box and words, and a picture
    whose pixels say which part is on top at each point (so the editor can point at the real drawing, not at a box)."""
    try:
        _png, _report, parts = _draw(design, at, battery, ambient, style, data, look, None, True)
    except ValueError:
        return {'ok': False, 'error': 'That is not a face design.'}
    except Exception as exc:
        return {'ok': False, 'error': 'The face could not be drawn (%s).' % type(exc).__name__}
    order, pic = parts.pop('__order__', []), parts.pop('__map__', None)
    buf = io.BytesIO()
    if pic is not None:
        pic.save(buf, 'PNG', optimize=True)
    return {'ok': True, 'order': order, 'parts': parts, 'size': list(pic.size) if pic is not None else [450, 450],
            'map_b64': base64.b64encode(buf.getvalue()).decode()}


def preview_parts(design, at=None, battery=None, ambient=False, style=None, data=None, look=None, solo=None):
    """The same picture, with which imported parts are drawn in it right now: (PNG, {layer id: the words it shows}).
    solo: a layer id to draw alone, whatever would hide it (the builder's Solo view), or a list of ids to draw with
    nothing else (the parts that take the face colour)."""
    return _draw(design, at, battery, ambient, style, data, look, solo, False)[:2]


def _draw(design, at, battery, ambient, style, data, look, solo, mapped):
    fd, rp = _mod('face_design'), _mod('render_preview')
    now = time.localtime()
    over = {'DAY': now.tm_mday, 'DAY_OF_WEEK_S': time.strftime('%a', now).upper(), 'DAY_OF_WEEK_F': time.strftime('%A', now),
            'MONTH': now.tm_mon, 'MONTH_S': time.strftime('%b', now).upper(), 'MONTH_F': time.strftime('%B', now),
            'YEAR': now.tm_year, 'WEEK_IN_YEAR': int(time.strftime('%V', now))}
    if isinstance(battery, int) and not isinstance(battery, bool) and 0 <= battery <= 100:
        over['BATTERY_PERCENT'] = battery
        over['BATTERY_IS_LOW'] = 1 if battery <= 15 else 0
    for key, (source, lo, hi) in TEST_DATA.items():
        v = (data or {}).get(key) if isinstance(data, dict) else None
        if isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi:
            over[source] = v
    if 'STEP_COUNT' in over:
        over['STEP_PERCENT'] = min(100, round(over['STEP_COUNT'] / 100))          # against the sample goal of 10,000
    if not (isinstance(at, list) and len(at) == 3 and all(isinstance(v, int) and not isinstance(v, bool) for v in at)
            and 0 <= at[0] < 24 and 0 <= at[1] < 60 and 0 <= at[2] < 60):
        at = [now.tm_hour, now.tm_min, now.tm_sec]
    tmp = Path(tempfile.mkdtemp(prefix='phantom-face-'))
    try:
        with _lock:
            ok = lambda v: isinstance(v, str) and bool(re.match(r'^[a-z0-9]{1,12}$', v))
            solo = solo if ok(solo) else [v for v in solo[:400] if ok(v)] if isinstance(solo, list) else None
            fd.generate(design, tmp, preview=False, images=FACES / 'images', fonts=FACES / 'fonts', anims=FACES / 'anims',
                        imports=FACES / 'imports', solo=solo, mark=mapped)
            whole = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else None
            report, parts = {}, ({} if mapped else None)
            out = rp.render(tmp, overrides=over, target=tmp / 'p.png', at=tuple(at), ambient=ambient is True and not isinstance(solo, str),
                            style=whole(style), look=whole(look), biggy=_biggy_live(design), report=report, parts=parts)
        return Path(out).read_bytes(), report, parts
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def save(design, new=False) -> dict:
    fd = _mod('face_design')
    try:
        design = fd.clean(design)
    except ValueError:
        return {'ok': False, 'error': 'That is not a face design.'}
    root = FACES / 'faces'
    if new:
        if sum(1 for d in root.iterdir() if d.is_dir() and not d.name.startswith('_')) >= MAX_FACES:
            return {'ok': False, 'error': 'The face library is full; delete a face first.'}
        base = fd.slug(design['name'])
        fid, n = base, 2
        while (root / fid).exists():
            fid, n = '%s-%d' % (base[:36], n), n + 1
        design['id'] = fid
    else:
        fid = design['id']
        if design_of(fid) is None:
            return {'ok': False, 'error': 'That face was not made in the builder, so it is left as it is.'}
    if not _ID.match(fid):
        return {'ok': False, 'error': 'That name cannot be used for a face.'}
    staging = root / ('_new-' + fid)          # names starting with "_" are never listed as faces
    with _lock:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            design, _package = fd.generate(design, staging, images=FACES / 'images', fonts=FACES / 'fonts', anims=FACES / 'anims', imports=FACES / 'imports')
            target = root / fid
            if target.exists():
                shutil.rmtree(target)             # builder-made folder only (checked above); the design is in staging
            staging.rename(target)
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return {'ok': False, 'error': 'The face could not be written (%s).' % type(exc).__name__}
    return {'ok': True, 'face': fid, 'design': design}


def _upload(body):
    try:
        return base64.b64decode(body.get('data_b64') or '', validate=True)
    except (binascii.Error, ValueError, TypeError):
        return b''


def image(data) -> dict:
    """A picture for a Picture part: re-encoded as a clean PNG no larger than the face, kept in the picture store."""
    fd = _mod('face_design')
    try:
        with _lock:
            return dict(fd.store_image(data, FACES / 'images'), ok=True)
    except ValueError as exc:
        return {'ok': False, 'error': str(exc)}


def font(data) -> dict:
    """A TrueType / OpenType font for text parts, kept in the font store."""
    fd = _mod('face_design')
    try:
        with _lock:
            return dict(fd.store_font(data, FACES / 'fonts'), ok=True, fonts=fd.font_names(FACES / 'fonts'))
    except ValueError as exc:
        return {'ok': False, 'error': str(exc)}


def bitmap_font(files, name='') -> dict:
    """A picture font: one picture per character, each file named for its character. Listed with the ordinary fonts."""
    fd = _mod('face_design')
    try:
        with _lock:
            return dict(fd.store_bitmap_font(files, name, FACES / 'fonts'), ok=True, fonts=fd.font_names(FACES / 'fonts'))
    except ValueError as exc:
        return {'ok': False, 'error': str(exc)}


def anim(files, fps=12) -> dict:
    """An animation for an Animation part: one animated GIF / WebP, or several stills in order."""
    fd = _mod('face_design')
    try:
        with _lock:
            return dict(fd.store_anim(files, fps if isinstance(fps, int) and not isinstance(fps, bool) else 12,
                                      FACES / 'anims', FACES / 'images'), ok=True)
    except ValueError as exc:
        return {'ok': False, 'error': str(exc)}


def export(face):
    """The built, signed face file for a face in the library: (file name, bytes), or None. Built fresh so it matches the design."""
    if not isinstance(face, str) or not _ID.match(face) or not (FACES / 'faces' / face / 'AndroidManifest.xml').exists():
        return None
    spec = importlib.util.spec_from_file_location('phantom_build_face', FACES / 'build_face.py')
    bf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bf)
    try:
        with _lock:
            _package, signed, _report = bf.build(str(FACES / 'faces' / face))
        return face + '.apk', Path(signed).read_bytes()
    except (SystemExit, OSError):
        return None


def expr_check(text) -> dict:
    """Is this a formula the watch understands? Used by the builder's formula boxes as they are filled in."""
    we = _mod('wff_expr')
    if not isinstance(text, str) or not text.strip():
        return {'ok': True, 'text': ''}
    try:
        return {'ok': True, 'text': we.check(text)}
    except ValueError as exc:
        return {'ok': False, 'error': 'Formula: ' + str(exc)}


def build(design) -> dict:
    """The builder's Check: build, sign and validate the design in a scratch folder (nothing is added to the library)."""
    fd = _mod('face_design')
    tmp = Path(tempfile.mkdtemp(prefix='phantom-check-'))
    try:
        with _lock:
            design, _package = fd.generate(design, tmp / 'faces' / 'check', images=FACES / 'images', fonts=FACES / 'fonts', anims=FACES / 'anims', imports=FACES / 'imports')
            spec = importlib.util.spec_from_file_location('phantom_build_face', FACES / 'build_face.py')
            bf = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(bf)
            try:
                _p, signed, report = bf.build(str(tmp / 'faces' / 'check'))
                bf.token_of(report)
            except SystemExit as exc:
                return {'ok': False, 'error': 'This face does not pass the watch face check.', 'detail': ' '.join(str(exc).split())[-500:]}
            return {'ok': True, 'bytes': signed.stat().st_size, 'layers': len(design['layers'])}
    except ValueError:
        return {'ok': False, 'error': 'That is not a face design.'}
    except Exception as exc:
        return {'ok': False, 'error': 'The check could not run (%s).' % type(exc).__name__}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _as_design(fd, fi, staging, fid, label, xml, resources, strings):
    """Write an imported face as a design made of its own parts, so the builder opens it. -> (parts, notes)"""
    design, store, notes = fi.to_design(xml, strings, label)
    fi.write_store(store, resources, FACES / 'imports')
    design['id'] = fid
    design, _package = fd.generate(design, staging, images=FACES / 'images', fonts=FACES / 'fonts', anims=FACES / 'anims', imports=FACES / 'imports')
    (staging / 'imported.json').write_text(json.dumps({
        'name': label, 'imported_at': int(time.time()), 'store': store['id'], 'parts': len(design['layers']), 'notes': notes,
        'pictures': sum(1 for k in resources if k[0] == 'drawable'), 'fonts': sum(1 for k in resources if k[0] == 'font')}, indent=1) + '\n')
    return len(design['layers']), notes


def import_face(name, data) -> dict:
    """A face made in another tool (.apk, .aab or source .zip): repackaged under the Phantom name, signed with the faces
    key and validated. It joins the library only if the validator passes it. Its parts become a design (Rick 2026-11-25),
    so the builder opens it; a face whose design cannot be made or does not pass is added as it came, not editable."""
    fd, fi = _mod('face_design'), _mod('face_import')
    root = FACES / 'faces'
    if sum(1 for d in root.iterdir() if d.is_dir() and not d.name.startswith('_')) >= MAX_FACES:
        return {'ok': False, 'error': 'The face library is full; delete a face first.'}
    label = fd._str(name, '', 30).strip() or 'Imported Face'
    base = fd.slug(label)
    fid, n = base, 2
    while (root / fid).exists():
        fid, n = '%s-%d' % (base[:36], n), n + 1
    staging, target = root / ('_new-' + fid), root / fid
    spec = importlib.util.spec_from_file_location('phantom_build_face', FACES / 'build_face.py')
    bf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bf)
    editable, parts, notes, detail = False, 0, [], ''
    with _lock:
        shutil.rmtree(staging, ignore_errors=True)
        try:
            staging.mkdir(parents=True)
            xml, resources, strings = fi.read_archive(data, aapt2=bf.BT / 'aapt2', scratch=staging)
            for as_design in (True, False):          # first as a design the builder opens; failing that, as it came
                shutil.rmtree(staging, ignore_errors=True)
                staging.mkdir(parents=True)
                if as_design:
                    try:
                        parts, notes = _as_design(fd, fi, staging, fid, label, xml, resources, strings)
                    except Exception:
                        continue
                else:
                    parts, notes = 0, []
                    fi.write_face(staging, label, fd.PACKAGE + fid.replace('-', '_'), xml, resources, strings)
                    _import_preview(staging)
                staging.rename(target)
                try:
                    _package, _signed, report = bf.build(str(target))
                    bf.token_of(report)
                    editable = as_design
                    break
                except SystemExit as exc:                  # did not build or did not pass the validator
                    shutil.rmtree(target, ignore_errors=True)
                    detail = ' '.join(str(exc).split())[-600:]
            else:
                return {'ok': False, 'error': 'That face did not pass the watch face check, so it was not added.', 'detail': detail}
        except fi.ImportRefused as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return {'ok': False, 'error': str(exc)}
        except Exception as exc:
            shutil.rmtree(staging, ignore_errors=True)
            return {'ok': False, 'error': 'That file could not be imported (%s).' % type(exc).__name__}
    return {'ok': True, 'face': fid, 'name': label, 'pictures': sum(1 for k in resources if k[0] == 'drawable'),
            'fonts': sum(1 for k in resources if k[0] == 'font'), 'editable': editable, 'parts': parts, 'notes': notes[:12]}


def adopt(face):
    """A face imported as it came (no design): cut it into parts now so the builder opens it. Only its design.json is
    written; the face folder is rebuilt from the design when the builder saves. -> the design, or None."""
    if not isinstance(face, str) or not _ID.match(face):
        return None
    home = FACES / 'faces' / face
    try:
        label = str(json.loads((home / 'imported.json').read_text()).get('name') or face)[:30]
        xml = (home / 'res/raw/watchface.xml').read_text(encoding='utf-8')
    except (OSError, ValueError):
        return None                                # hand-written faces carry no imported.json and are never touched
    if '<!DOCTYPE' in xml or '<!ENTITY' in xml:
        return None
    fd, fi = _mod('face_design'), _mod('face_import')
    resources, strings = {}, {}
    for kind, folder in (('drawable', home / 'res/drawable-nodpi'), ('font', home / 'res/font')):
        for p in sorted(folder.glob('*.*')) if folder.is_dir() else []:
            ext = p.suffix[1:].lower()
            if ext in fi.KEEP[kind] and fi.RES_NAME.match(p.stem) and p.stat().st_size <= fi.MAX_ONE:
                resources[(kind, p.stem, ext)] = p.read_bytes()
    try:
        fi._strings_xml((home / 'res/values/strings.xml').read_bytes(), strings)
    except Exception:
        strings = {}
    try:
        with _lock:
            design, store, _notes = fi.to_design(xml, strings, label)
            fi.write_store(store, resources, FACES / 'imports')
            design['id'] = face
            design = fd.clean(design)
            (home / 'design.json').write_text(json.dumps(design, indent=1) + '\n', encoding='utf-8')
        return design
    except Exception:
        return None


def _import_preview(face):
    """The Faces card shows res/drawable-nodpi/preview.png: use the file's own preview, else draw one, else leave it
    to build_face's plain placeholder."""
    drawable = face / 'res/drawable-nodpi'
    drawable.mkdir(parents=True, exist_ok=True)
    png = drawable / 'preview.png'
    others = [p for p in drawable.glob('preview.*') if p != png]
    if others:
        try:
            from PIL import Image
            if not png.exists():
                Image.open(others[0]).convert('RGBA').save(png, 'PNG')
        finally:
            for p in others:
                p.unlink(missing_ok=True)
    if not png.exists():
        try:
            _mod('render_preview').render(face)
        except Exception:
            png.unlink(missing_ok=True)


def rpc(body) -> dict:
    """Everything but design_preview, which answers with a picture and is served by phantom_watch.handle."""
    op = body.get('op')
    if op == 'design_image':
        return image(_upload(body))
    if op == 'design_map':
        return face_map(body.get('design'), body.get('at'), body.get('battery'), body.get('ambient'), body.get('style'), body.get('data'), body.get('look'))
    if op == 'face_import':
        return import_face(body.get('name'), _upload(body))
    if op == 'design_font':
        return font(_upload(body))
    if op == 'design_bitmap_font':
        files = []
        for item in (body.get('files') or [])[:200] if isinstance(body.get('files'), list) else []:
            if isinstance(item, dict) and isinstance(item.get('name'), str):
                data = _upload(item)
                if data:
                    files.append((item['name'][:80], data))
        return bitmap_font(files, body.get('name'))
    if op == 'design_anim':
        files = []
        for item in (body.get('files') or [])[:120] if isinstance(body.get('files'), list) else []:
            data = _upload({'data_b64': item})
            if data:
                files.append(data)
        return anim(files, body.get('fps'))
    if op == 'expr_check':
        return expr_check(body.get('text'))
    if op == 'design_build':
        return build(body.get('design'))
    return save(body.get('design'), new=body.get('new') is True)
