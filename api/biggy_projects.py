"""Biggy Project Reviews — project store (mirror of Claude Projects), 2026-11-24.

Projects live in the RAG library:
  /Users/rick/Mounts/RAG_Pool/Library/Projects/Projects - <year>/<number>/
Rick's documents in that folder are the project's Context and are never moved,
renamed or overwritten. Biggy's data lives in <number>/_Project/:
  project.json, INSTRUCTIONS.md, Memory/*.md, Chats/, Scheduled/, Outputs/
System-wide review knowledge lives in
  Projects/Design Review Instructions/_Review System/

HTTP (routes.py hook, prefix /api/biggy/projects):
  GET  /list                       all project folders by year (set up or not)
  GET  /project?rel=               one project: meta, instructions, memory, context, recents
  GET  /memory?rel=&name=          one memory entry
  GET  /file?rel=&name=            a context file (opened in the GUI)
  GET  /system                     Review System knowledge + proposed items
  POST /setup     {rel}            add _Project to an existing folder
  POST /create    {year, number, title, description}
  POST /update    {rel, title?, description?, pinned?, model?, mode?, added_folders?, excluded?}
  POST /instructions {rel, text}
  POST /memory    {rel, name, text}
  POST /upload    {rel, name, b64} add a file to the project folder (never replaces an existing file)
  POST /system/decide {name, file, accept}
  /create3d/*   Create 3D: build, review and approve a 3D model from the sheet drawing (api/biggy_create3d.py)
  /cad/*        CAD import for Visual IES: a project drawing's line work (api/biggy_cad_import.py)
  GET/POST /generate/config · POST /generate {rel, kind} · GET /generate/status?job= · GET /generate/report?job=   drawing generators (api/biggy_drawing_generators.py)
"""
from __future__ import annotations

import base64
import datetime as _dt
import json
import mimetypes
import os
import re
import shutil
from pathlib import Path
from urllib.parse import parse_qs

try:
    from api import biggy_drawing_generators as _gen
except ImportError:  # pragma: no cover - run from api/
    import biggy_drawing_generators as _gen
try:
    from api import biggy_create3d as _c3d
    from api import biggy_create3d_chat as _c3dchat
    from api import biggy_gen_review as _genrev
    from api import biggy_cad_import as _cad
except ImportError:  # pragma: no cover - run from api/
    import biggy_create3d as _c3d
    import biggy_create3d_chat as _c3dchat
    import biggy_gen_review as _genrev
    import biggy_cad_import as _cad

ROOT = Path(os.environ.get('BIGGY_PROJECTS_ROOT', '/Users/rick/Mounts/RAG_Pool/Library/Projects'))
SYSTEM = ROOT / 'Design Review Instructions' / '_Review System'
LIBRARY = ROOT.parent          # RAG library root (Projects, Electrical Resources, Vendor Data, CAD Resources, ...)
HIDDEN_LIBRARIES = {"AI Workshop", "Coin Database", "Drivers", "Grassy Pond", "Network Mappings", "Personal", "Sentinel", "Software", "Teams Backgrounds"}  # Rick 2026-11-24: not design-review material
DEFAULT_LIBRARIES = ['Electrical Resources', 'Vendor Data', 'CAD Resources']
TEMPLATE_SLOTS = ['Cable schedule', 'Motor list', 'Drawing register', 'Instrument listing', 'Equipment numbering', 'I/O list', 'Panel schedule', 'Panel BOM', 'Lighting schedule', 'Design review comment log']
REF_LABELS = ['Code books (NEC / NFPA)', 'Plant specifications', 'Equipment / cut sheets', 'Vendor data', 'CAD standards & templates', 'Calculations & spreadsheets', 'Other']
TEMPLATE = ROOT / 'Design Review Instructions' / '_Project Template' / '_Project'
YEAR_DIR = re.compile(r'^Projects - (\d{4})$')
SAFE_NAME = re.compile(r'^[^/\\\x00]{1,200}$')
MEMORY_NAME = re.compile(r'^[A-Za-z0-9 _.()&-]{1,80}$')
HIDDEN = {'_Project', '.DS_Store', 'Thumbs.db', 'desktop.ini'}
DEFAULT_EXCLUDED = ['ScreenCaps']
MAX_UPLOAD = 60 * 1024 * 1024
LIST_FROM_YEAR = 2026        # Rick 2026-11-24: older folders belong to past Claude reviews; list 2026 onward
MAX_BODY = 90 * 1024 * 1024
MODELS = [
    {'provider': 'local', 'name': 'td-heavy', 'label': 'Local · Qwen3.8 Flash Next (TD)'},
    {'provider': 'local', 'name': 'smedley-20b', 'label': 'Local · GPT-OSS 20B (Smedley)'},
    {'provider': 'claude', 'name': 'claude', 'label': 'Claude (subscription)'},
]


def _now():
    return _dt.datetime.now().astimezone().isoformat(timespec='seconds')


def _iso(ts):
    return _dt.datetime.fromtimestamp(ts).astimezone().isoformat(timespec='seconds')


def _resolve(rel: str) -> Path:
    rel = str(rel or '').strip().strip('/')
    if not rel or '..' in Path(rel).parts:
        raise ValueError('bad project path')
    p = (ROOT / rel).resolve()
    if ROOT.resolve() not in p.parents:
        raise ValueError('outside projects')
    if not p.is_dir():
        raise FileNotFoundError('no such project folder')
    m = YEAR_DIR.match(p.parent.name)
    if not m:
        raise ValueError('not a project folder')
    return p


def _rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


def _meta(proj: Path) -> dict:
    f = proj / '_Project' / 'project.json'
    try:
        return json.loads(f.read_text())
    except (OSError, ValueError):
        return {}


def _write_meta(proj: Path, meta: dict):
    meta['updated'] = _now()
    f = proj / '_Project' / 'project.json'
    tmp = f.with_suffix('.tmp')
    tmp.write_text(json.dumps(meta, indent=2) + '\n')
    tmp.replace(f)


def _history(f: Path):
    """Keep the previous version of a Biggy-owned file before changing it."""
    if f.exists():
        h = f.parent / '.history'
        h.mkdir(exist_ok=True)
        stamp = _dt.datetime.now().strftime('%Y%m%d-%H%M%S')
        shutil.copy2(f, h / f'{f.stem}-{stamp}{f.suffix}')


def _lib(rel: str) -> Path:
    rel = str(rel or '').strip().strip('/')
    if '..' in Path(rel).parts:
        raise ValueError('bad library path')
    p = (LIBRARY / rel).resolve() if rel else LIBRARY.resolve()
    if p != LIBRARY.resolve() and LIBRARY.resolve() not in p.parents:
        raise ValueError('outside the library')
    if not p.is_dir():
        raise FileNotFoundError('no such library folder')
    return p


def browse(rel: str) -> dict:
    """Folders (and a file count) under a Library folder, for the reference picker."""
    p = _lib(rel)
    dirs, nfiles = [], 0
    for c in sorted(p.iterdir(), key=lambda x: x.name.lower()):
        if c.name.startswith('.') or c.name in HIDDEN:
            continue
        if c.is_dir():
            dirs.append(c.name)
        else:
            nfiles += 1
    here = '' if p == LIBRARY.resolve() else str(p.relative_to(LIBRARY.resolve()))
    return {'path': here, 'folders': dirs, 'files': nfiles}


def _ref_count(rel: str) -> int:
    try:
        p = _lib(rel)
    except (ValueError, FileNotFoundError):
        return -1
    n = 0
    for _dp, dns, fns in os.walk(p):
        dns[:] = [d for d in dns if not d.startswith('.')]
        n += sum(1 for f in fns if not f.startswith('.'))
        if n > 50000:
            break
    return n


def _references(meta: dict) -> list:
    out = []
    for r in meta.get('references') or []:
        out.append({'label': r.get('label', ''), 'path': r.get('path', ''), 'files': _ref_count(r.get('path', ''))})
    return out


def _templates(meta: dict) -> list:
    """Plant template slots: every default slot is listed (set or not), plus any custom ones."""
    have = {t.get('label'): t.get('path', '') for t in meta.get('templates') or []}
    labels = list(TEMPLATE_SLOTS) + [l for l in have if l not in TEMPLATE_SLOTS]
    return [{'label': l, 'path': have.get(l, ''), 'files': _ref_count(have[l]) if have.get(l) else 0} for l in labels]


def _context_files(proj: Path, meta: dict) -> list:
    excluded = set(meta.get('context', {}).get('excluded') or DEFAULT_EXCLUDED)
    out = []
    roots = [(proj, '')]
    for extra in meta.get('context', {}).get('added_folders') or []:
        try:
            ep = (ROOT.parent / extra).resolve() if not os.path.isabs(extra) else Path(extra).resolve()
            if ep.is_dir() and Path('/Users/rick/Mounts/RAG_Pool/Library').resolve() in [ep, *ep.parents]:
                roots.append((ep, extra.rstrip('/') + '/'))
        except OSError:
            pass
    for base, label in roots:
        for dirpath, dirnames, filenames in os.walk(base):
            rel_dir = Path(dirpath).relative_to(base)
            top = rel_dir.parts[0] if rel_dir.parts else ''
            dirnames[:] = [d for d in dirnames if d not in HIDDEN and not d.startswith('.')
                           and not (not rel_dir.parts and d in excluded)]
            if top in excluded or top in HIDDEN:
                continue
            for fn in filenames:
                if fn in HIDDEN or fn.startswith('.') or fn.startswith('~$'):
                    continue
                fp = Path(dirpath) / fn
                try:
                    st = fp.stat()
                except OSError:
                    continue
                out.append({'name': label + str(fp.relative_to(base)), 'size': st.st_size,
                            'modified': _iso(st.st_mtime), 'linked': bool(label)})
    out.sort(key=lambda r: r['name'].lower())
    return out


def _summary(text: str) -> str:
    for line in text.splitlines():
        s = line.strip().strip('_*').strip()
        if s and not s.startswith('#') and not s.startswith('<!--'):
            return s[:160]
    return ''


def _memory(dirp: Path) -> list:
    out = []
    if dirp.is_dir():
        for f in sorted(dirp.glob('*.md')):
            try:
                t = f.read_text(errors='replace')
                out.append({'name': f.stem, 'summary': _summary(t), 'updated': _iso(f.stat().st_mtime)})
            except OSError:
                pass
    return out


def _chats(proj: Path) -> list:
    out = []
    d = proj / '_Project' / 'Chats'
    if d.is_dir():
        for f in d.glob('*.json'):
            try:
                c = json.loads(f.read_text())
                out.append({'id': f.stem, 'title': c.get('title') or f.stem,
                            'updated': c.get('updated') or _iso(f.stat().st_mtime)})
            except (OSError, ValueError):
                pass
    out.sort(key=lambda r: r['updated'], reverse=True)
    return out


def list_projects() -> dict:
    projects = []
    if ROOT.is_dir():
        for yd in ROOT.iterdir():
            m = YEAR_DIR.match(yd.name)
            if not m or not yd.is_dir():
                continue
            for pd in yd.iterdir():
                if not pd.is_dir() or pd.name.startswith('.') or pd.name in HIDDEN:
                    continue
                setup = (pd / '_Project' / 'project.json').exists()
                if not setup and int(m.group(1)) < LIST_FROM_YEAR:
                    continue
                meta = _meta(pd) if setup else {}
                try:
                    mtime = _iso(pd.stat().st_mtime)
                except OSError:
                    mtime = ''
                projects.append({
                    'rel': _rel(pd), 'year': int(m.group(1)), 'folder': pd.name, 'setup': setup,
                    'number': meta.get('number') or pd.name.split(' ')[0],
                    'title': meta.get('title') or pd.name,
                    'description': meta.get('description', ''),
                    'pinned': bool(meta.get('pinned')),
                    'updated': meta.get('updated') or mtime,
                })
    projects.sort(key=lambda r: (not r['pinned'], not r['setup'], r['updated']), reverse=False)
    pinned = [p for p in projects if p['pinned']]
    rest = sorted([p for p in projects if not p['pinned']], key=lambda r: (r['setup'], r['updated']), reverse=True)
    return {'projects': pinned + rest, 'models': MODELS, 'root': str(ROOT)}


def get_project(rel: str) -> dict:
    proj = _resolve(rel)
    if not (proj / '_Project' / 'project.json').exists():
        return {'rel': _rel(proj), 'setup': False, 'folder': proj.name}
    meta = _meta(proj)
    if not isinstance(meta.get('model'), dict):          # schema-1 projects stored a bare string
        meta['model'] = {'provider': 'local', 'name': 'td-heavy', 'effort': 'medium'}
    instr = proj / '_Project' / 'INSTRUCTIONS.md'
    files = _context_files(proj, meta)
    return {
        'rel': _rel(proj), 'setup': True, 'folder': proj.name, 'meta': meta,
        'instructions': instr.read_text(errors='replace') if instr.exists() else '',
        'memory': _memory(proj / '_Project' / 'Memory'),
        'context': files, 'context_bytes': sum(f['size'] for f in files),
        'recents': _chats(proj),
        'references': _references(meta), 'reference_labels': REF_LABELS,
        'templates': _templates(meta), 'template_slots': TEMPLATE_SLOTS,
        'libraries': meta.get('libraries', DEFAULT_LIBRARIES),
        'library_roots': sorted(c.name for c in LIBRARY.iterdir() if c.is_dir() and not c.name.startswith('.') and c.name != 'Projects' and c.name not in HIDDEN_LIBRARIES) if LIBRARY.is_dir() else [],
        'outputs': [{'name': f.name, 'size': f.stat().st_size, 'modified': _iso(f.stat().st_mtime)}
                    for f in sorted((proj / '_Project' / 'Outputs').glob('*')) if f.is_file()]
        if (proj / '_Project' / 'Outputs').is_dir() else [],
        'models': MODELS,
        'generators': _gen.available(proj),
    }


def setup_project(rel: str, title: str = '', description: str = '') -> dict:
    proj = _resolve(rel)
    p = proj / '_Project'
    for sub in ('Chats', 'Memory', 'Scheduled', 'Outputs'):
        (p / sub).mkdir(parents=True, exist_ok=True)
    if not (p / 'project.json').exists():
        meta = {
            'schema': 2, 'number': proj.name.split(' ')[0], 'title': title or proj.name,
            'description': description, 'created': _now(), 'updated': _now(), 'pinned': False, 'private': True,
            'model': {'provider': 'local', 'name': 'td-heavy', 'effort': 'medium'}, 'mode': 'ask',
            'context': {'project_folder': '..', 'added_folders': [], 'excluded': list(DEFAULT_EXCLUDED)},
            'use_library': True,
        }
        _write_meta(proj, meta)
    if not (p / 'INSTRUCTIONS.md').exists():
        src = TEMPLATE / 'INSTRUCTIONS.md'
        (p / 'INSTRUCTIONS.md').write_text(src.read_text() if src.exists() else '')
    for f in (TEMPLATE / 'Memory').glob('*.md') if (TEMPLATE / 'Memory').is_dir() else []:
        dst = p / 'Memory' / f.name
        if not dst.exists():
            shutil.copy2(f, dst)
    return get_project(rel)


def create_project(year, number, title, description) -> dict:
    year = int(year)
    if not (2000 <= year <= 2100):
        raise ValueError('bad year')
    number = str(number or '').strip()
    if not SAFE_NAME.match(number) or number.startswith('.') or '/' in number:
        raise ValueError('bad project number')
    yd = ROOT / f'Projects - {year}'
    yd.mkdir(exist_ok=True)
    pd = yd / number
    pd.mkdir(exist_ok=True)
    return setup_project(_rel(pd), title=title or number, description=description or '')


def update_project(body: dict) -> dict:
    proj = _resolve(body.get('rel'))
    meta = _meta(proj)
    if not meta:
        raise FileNotFoundError('project not set up')
    for k in ('title', 'description'):
        if k in body:
            meta[k] = str(body[k])[:400]
    if 'pinned' in body:
        meta['pinned'] = bool(body['pinned'])
    if 'mode' in body and body['mode'] in ('ask', 'auto'):
        meta['mode'] = body['mode']
    if 'use_library' in body:
        meta['use_library'] = bool(body['use_library'])
    if isinstance(body.get('model'), dict):
        m = body['model']
        if m.get('provider') in ('local', 'claude'):
            meta['model'] = {'provider': m['provider'], 'name': str(m.get('name') or '')[:60],
                             'effort': m.get('effort') if m.get('effort') in ('low', 'medium', 'high') else 'medium'}
    ctx = meta.setdefault('context', {})
    if isinstance(body.get('added_folders'), list):
        ctx['added_folders'] = [str(x)[:300] for x in body['added_folders'] if str(x).strip()][:20]
    if isinstance(body.get('references'), list):
        refs = []
        for r in body['references'][:30]:
            if not isinstance(r, dict):
                continue
            path = str(r.get('path') or '').strip().strip('/')
            _lib(path)                                   # must be a real Library folder
            refs.append({'label': str(r.get('label') or 'Other')[:80], 'path': path})
        meta['references'] = refs
    if isinstance(body.get('libraries'), list):
        meta['libraries'] = [str(x)[:120] for x in body['libraries'] if (LIBRARY / str(x)).is_dir()][:40]
    if isinstance(body.get('templates'), list):
        tps = []
        for r in body['templates'][:40]:
            if not isinstance(r, dict) or not str(r.get('path') or '').strip():
                continue
            path = str(r['path']).strip().strip('/')
            _lib(path)
            tps.append({'label': str(r.get('label') or 'Template')[:80], 'path': path})
        meta['templates'] = tps
    if isinstance(body.get('excluded'), list):
        ctx['excluded'] = [str(x)[:200] for x in body['excluded']][:200]
    _write_meta(proj, meta)
    return get_project(body['rel'])


def save_instructions(rel, text) -> dict:
    proj = _resolve(rel)
    f = proj / '_Project' / 'INSTRUCTIONS.md'
    _history(f)
    f.write_text(str(text or ''))
    meta = _meta(proj); _write_meta(proj, meta)
    return get_project(rel)


def read_memory(rel, name) -> dict:
    proj = _resolve(rel)
    if not MEMORY_NAME.match(name or ''):
        raise ValueError('bad memory name')
    f = proj / '_Project' / 'Memory' / f'{name}.md'
    return {'name': name, 'text': f.read_text(errors='replace') if f.exists() else ''}


def save_memory(rel, name, text) -> dict:
    proj = _resolve(rel)
    if not MEMORY_NAME.match(name or ''):
        raise ValueError('bad memory name')
    f = proj / '_Project' / 'Memory' / f'{name}.md'
    f.parent.mkdir(parents=True, exist_ok=True)
    _history(f)
    f.write_text(str(text or ''))
    return get_project(rel)


def upload(rel, name, b64) -> dict:
    proj = _resolve(rel)
    name = Path(str(name or '')).name
    if not name or not SAFE_NAME.match(name) or name.startswith('.') or name in HIDDEN:
        raise ValueError('bad file name')
    data = base64.b64decode(b64 or '', validate=False)
    if len(data) > MAX_UPLOAD:
        raise ValueError('file too large')
    dst = proj / name
    if dst.exists():                       # never replace one of Rick's files
        stem, suf = dst.stem, dst.suffix
        i = 2
        while (proj / f'{stem} ({i}){suf}').exists():
            i += 1
        dst = proj / f'{stem} ({i}){suf}'
    dst.write_bytes(data)
    return {'saved': dst.name, 'project': get_project(rel)}


def file_path(rel, name) -> Path:
    proj = _resolve(rel)
    meta = _meta(proj)
    name = str(name or '')
    for f in _context_files(proj, meta):
        if f['name'] == name:
            if f['linked']:
                folder, _, rest = name.partition('/')
                for extra in meta.get('context', {}).get('added_folders') or []:
                    if name.startswith(extra.rstrip('/') + '/'):
                        base = (ROOT.parent / extra).resolve()
                        return base / name[len(extra.rstrip('/')) + 1:]
            return proj / name
    out = proj / '_Project' / 'Outputs' / Path(name).name
    if name.startswith('Outputs/') and out.is_file():
        return out
    raise FileNotFoundError('not in this project')


def system() -> dict:
    # A read must not initialize or change the owner's Review System.
    knowledge = _memory(SYSTEM / 'Knowledge')
    for k in knowledge:
        k['text'] = (SYSTEM / 'Knowledge' / f"{k['name']}.md").read_text(errors='replace')
    proposed = []
    pd = SYSTEM / 'Proposed'
    if pd.is_dir():
        for f in sorted(pd.glob('*.json')):
            try:
                item = json.loads(f.read_text()); item['file'] = f.name; proposed.append(item)
            except (OSError, ValueError):
                pass
    log = SYSTEM / 'CHANGELOG.md'
    return {'knowledge': knowledge, 'proposed': proposed,
            'changelog': log.read_text(errors='replace')[-6000:] if log.exists() else ''}


def system_decide(fname, accept) -> dict:
    f = SYSTEM / 'Proposed' / Path(str(fname or '')).name
    if not f.is_file() or f.suffix != '.json':
        raise FileNotFoundError('no such proposal')
    item = json.loads(f.read_text())
    kind = item.get('kind') if item.get('kind') in ('Rules', 'Context', 'Templates', 'Resources', 'Decisions') else 'Decisions'
    log = SYSTEM / 'CHANGELOG.md'
    stamp = _dt.date.today().isoformat()
    if accept:
        k = SYSTEM / 'Knowledge' / f'{kind}.md'
        with k.open('a') as fh:
            fh.write(f"\n- {stamp} [{item.get('project', '')}] {item.get('text', '').strip()} (source: {item.get('session', '')})\n")
    with log.open('a') as fh:
        fh.write(f"- {stamp} {'accepted' if accept else 'rejected'} {kind}: {item.get('text', '').strip()[:200]} [{item.get('project', '')}]\n")
    done = SYSTEM / 'Proposed' / ('.accepted' if accept else '.rejected')
    done.mkdir(exist_ok=True)
    f.replace(done / f.name)
    return system()


# ---------------- HTTP ----------------
PREFIX = '/api/biggy/projects'


def _send(handler, status, body):
    data = json.dumps(body).encode()
    handler.send_response(status)
    handler.send_header('Content-Type', 'application/json')
    handler.send_header('Content-Length', str(len(data)))
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    handler.wfile.write(data)
    return True


def _send_file(handler, path: Path):
    ctype = mimetypes.guess_type(path.name)[0] or 'application/octet-stream'
    size = path.stat().st_size
    handler.send_response(200)
    handler.send_header('Content-Type', ctype)
    handler.send_header('Content-Length', str(size))
    handler.send_header('Content-Disposition', f'inline; filename="{path.name}"')
    handler.send_header('Cache-Control', 'no-store')
    handler.end_headers()
    with path.open('rb') as fh:
        shutil.copyfileobj(fh, handler.wfile, 1024 * 1024)
    return True


def handle(handler, parsed, method):
    path = parsed.path[len(PREFIX):] or '/'
    q = {k: v[0] for k, v in parse_qs(parsed.query or '').items()}
    try:
        if method == 'GET':
            if path == '/list':
                return _send(handler, 200, list_projects())
            if path == '/project':
                return _send(handler, 200, get_project(q.get('rel')))
            if path == '/memory':
                return _send(handler, 200, read_memory(q.get('rel'), q.get('name')))
            if path == '/file':
                return _send_file(handler, file_path(q.get('rel'), q.get('name')))
            if path == '/system':
                return _send(handler, 200, system())
            if path == '/generate/config':
                return _send(handler, 200, _gen.config(_resolve(q.get('rel'))))
            if path == '/genreview/info':
                return _send(handler, 200, _genrev.info(_resolve(q.get('rel')), q.get('kind')))
            if path == '/genreview/status':
                return _send(handler, 200, _genrev.status(q.get('job')))
            if path == '/genreview/viewer':
                return _send_file(handler, _genrev.viewer_path(_resolve(q.get('rel')), q.get('kind'), q.get('rev')))
            if path == '/generate/last':
                return _send(handler, 200, _gen.last(_resolve(q.get('rel')), q.get('kind')))
            if path == '/generate/status':
                return _send(handler, 200, _gen.status(q.get('job')))
            if path == '/generate/report':
                return _send(handler, 200, _gen.report(q.get('job')))
            if path == '/create3d/info':
                return _send(handler, 200, _c3d.info(_resolve(q.get('rel'))))
            if path == '/create3d/status':
                return _send(handler, 200, _c3d.status(q.get('job')))
            if path == '/create3d/chat':
                return _send(handler, 200, _c3dchat.history(_resolve(q.get('rel')), q.get('kind')))
            if path == '/create3d/viewer':
                return _send_file(handler, _c3d.viewer_path(_resolve(q.get('rel')), q.get('rev')))
            if path == '/cad/drawings':
                return _send(handler, 200, _cad.drawings(_resolve(q.get('rel'))))
            if path == '/cad/status':
                return _send(handler, 200, _cad.status(q.get('job')))
            if path == '/cad/linework':
                return _send_file(handler, _cad.linework_path(_resolve(q.get('rel')), q.get('key')))
            if path == '/browse':
                return _send(handler, 200, browse(q.get('path', '')))
            return _send(handler, 404, {'error': 'not found'})
        try:
            length = int(handler.headers.get('Content-Length') or 0)
        except ValueError:
            length = -1
        if length < 0 or length > MAX_BODY:
            return _send(handler, 413, {'error': 'body too large'})
        body = json.loads(handler.rfile.read(length) or b'{}')
        if path == '/setup':
            return _send(handler, 200, setup_project(body.get('rel'), body.get('title', ''), body.get('description', '')))
        if path == '/create':
            return _send(handler, 200, create_project(body.get('year'), body.get('number'), body.get('title'), body.get('description')))
        if path == '/update':
            return _send(handler, 200, update_project(body))
        if path == '/instructions':
            return _send(handler, 200, save_instructions(body.get('rel'), body.get('text')))
        if path == '/memory':
            return _send(handler, 200, save_memory(body.get('rel'), body.get('name'), body.get('text')))
        if path == '/upload':
            return _send(handler, 200, upload(body.get('rel'), body.get('name'), body.get('b64')))
        if path == '/generate/config':
            return _send(handler, 200, _gen.save_config(_resolve(body.get('rel')), body.get('config')))
        if path == '/generate':
            return _send(handler, 200, _gen.start(_resolve(body.get('rel')), body.get('kind')))
        if path == '/create3d/config':
            return _send(handler, 200, _c3d.save_config(_resolve(body.get('rel')), body.get('config')))
        if path == '/create3d/start':
            return _send(handler, 200, _c3d.start(_resolve(body.get('rel'))))
        if path == '/create3d/chat':
            return _send(handler, 200, _c3dchat.send(_resolve(body.get('rel')), body.get('text'), body.get('model'), body.get('context'), body.get('kind')))
        if path == '/genreview/start':
            return _send(handler, 200, _genrev.start(_resolve(body.get('rel')), body.get('kind')))
        if path == '/genreview/approve':
            return _send(handler, 200, _genrev.approve(_resolve(body.get('rel')), body.get('kind'), body.get('rev')))
        if path == '/create3d/approve':
            return _send(handler, 200, _c3d.approve(_resolve(body.get('rel')), body.get('rev')))
        if path == '/cad/start':
            return _send(handler, 200, _cad.start(_resolve(body.get('rel')), body.get('name'), body.get('space')))
        if path == '/system/decide':
            return _send(handler, 200, system_decide(body.get('file'), bool(body.get('accept'))))
        return _send(handler, 404, {'error': 'not found'})
    except FileNotFoundError as e:
        return _send(handler, 404, {'error': str(e)})
    except (ValueError, json.JSONDecodeError) as e:
        return _send(handler, 400, {'error': str(e)})
