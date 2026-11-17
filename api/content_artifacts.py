"""Local content artifact extension. Existing Content owns posts, revisions and approval.
Library owns immutable asset/template bytes; scene edits use retained CAS intent.
No source migration, remote URL fetch, publication, provider or new listener.
"""
from __future__ import annotations
import base64
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import uuid
from contextlib import contextmanager
from api import content_poc as core

MAX_UPLOAD = 4 * 1024 * 1024
MAX_WIRE = 6 * 1024 * 1024
TOOLS = {
    'content.simple.editor_save':'approve', 'content.simple.storage':'read', 'content.simple.editor_status':'read',
    'content.video.publication_capabilities':'read','content.video.publication_status':'read',
    'content.video.publish_preview':'approve','content.video.publish':'approve','content.video.publish_prepared':'approve',
    'content.video.publication_reconcile':'approve','content.video.publication_stop':'approve','content.video.manual_report':'approve',
    'content.video.destinations':'read','content.video.invalidate':'approve','content.video.capabilities':'read','content.video.status':'read',
    'content.video.start':'approve','content.video.chunk':'approve','content.video.cancel':'approve',
    'content.video.folder_save':'approve','content.video.finalize':'approve','content.video.review':'approve','content.video.approve':'approve',
    'content.simple.draft_prepare':'approve','content.simple.draft_status':'read','content.simple.draft_reconcile':'approve',
    'content.simple.history':'read','content.simple.seed':'read', 'content.simple.capabilities':'read', 'content.simple.outcome':'read',
    'content.simple.publisher_status':'read', 'content.simple.publication_connection':'approve', 'content.simple.publication_connection_status':'read',
    'content.simple.accept_recover':'approve','content.simple.preview':'approve', 'content.simple.accept':'approve',
    'content.simple.publication_restore':'approve','content.simple.publication_archive':'approve','content.simple.publication_begin':'approve','content.simple.publication_resume':'approve','content.simple.publication_finish':'approve','content.simple.publication_status':'read','content.simple.publication_cancel':'approve','content.simple.publication_reconcile':'approve',
    'content.simple.selection_save':'approve', 'content.simple.publication_review':'approve', 'content.simple.publish':'approve',
    'content.brief.save':'approve',
    'content.source.adopt': 'write', 'content.library.initialize':'approve', 'content.create': 'write', 'content.library': 'read', 'content.asset.add': 'approve',
    'content.brand.save': 'write', 'content.template.save': 'write',
    'content.populate': 'write', 'content.compose': 'write',
    'content.read': 'read', 'content.text.update': 'write',
    'content.preview': 'read', 'content.approve': 'approve',
    'content.export': 'write', 'content.job.run': 'write',
    'content.job.cancel': 'write', 'content.job.status': 'read',
}

def uid(): return uuid.uuid4().hex

def strict(obj, keys):
    core.exact(obj, keys)
    return obj

def scalar(value, low, high):
    return core.integer(value, low, high)

MAX_LIBRARY_BYTES=4*1024*1024*1024
MAX_LIBRARY_OBJECTS=5000

class BoundedConnection(sqlite3.Connection):
    def __exit__(self, kind, value, trace):
        if kind is None and self.in_transaction:
            size=self.execute('PRAGMA page_count').fetchone()[0]*self.execute('PRAGMA page_size').fetchone()[0]
            if size>MAX_LIBRARY_BYTES:
                self.rollback()
                raise core.Unavailable('Artifact library capacity reached; nothing was saved')
        return super().__exit__(kind,value,trace)

class Artifacts:
    def __init__(self, content, *, after_content_commit=None):
        self.content = content
        self.path = content.path.parent / 'artifacts.sqlite'
        self.after_content_commit = after_content_commit

    def initialize(self):
        """Explicit write-only library initialization; never called by reads."""
        if self.path.exists(): return
        with self.content._lock(True):
            from api.pa_planner_passive_cache import _safe_path
            _safe_path(self.path)
            if self.path.exists(): return
            temp = self.path.with_name('artifacts-init-' + uid() + '.sqlite')
            fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            try:
                db = sqlite3.connect(temp)
                try:
                    db.executescript('''CREATE TABLE objects(id TEXT PRIMARY KEY,kind TEXT NOT NULL,payload TEXT NOT NULL,bytes BLOB);
CREATE TABLE scenes(record_id TEXT NOT NULL,version INTEGER NOT NULL,payload TEXT NOT NULL,PRIMARY KEY(record_id,version));
CREATE TABLE operations(id TEXT PRIMARY KEY,hash TEXT NOT NULL,payload TEXT NOT NULL);
CREATE TABLE jobs(id TEXT PRIMARY KEY,payload TEXT NOT NULL,bytes BLOB);
PRAGMA application_id=1111966034;PRAGMA user_version=1;''')
                    db.commit()
                finally: db.close()
                os.link(temp, self.path)
            finally:
                temp.unlink(missing_ok=True)

    @contextmanager
    def db(self):
        if not self.path.exists(): raise core.Conflict('Artifact library is not initialized; save an approved asset or brand first')
        with self.content._lock():
            from api.pa_planner_passive_cache import _safe_path
            _safe_path(self.path)
            info = self.path.lstat()
            # Daily use outgrew the proof-of-concept bound (256 MB) in three weeks; nothing is pruned, the bound is raised.
            if not self.path.is_file() or info.st_mode & 0o777 != 0o600 or info.st_uid != os.getuid():
                raise core.Unavailable('Private artifact store required')
            db = sqlite3.connect(self.path, timeout=10, factory=BoundedConnection)
            db.execute('PRAGMA trusted_schema=OFF')
            try:
                if db.execute('PRAGMA application_id').fetchone()[0] != 1111966034 or db.execute('PRAGMA user_version').fetchone()[0] != 1:
                    raise core.Unavailable('Unknown artifact store; original bytes preserved')
                expected={'objects':['id','kind','payload','bytes'],'scenes':['record_id','version','payload'],'operations':['id','hash','payload'],'jobs':['id','payload','bytes']}
                tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
                if tables!=set(expected):raise core.Unavailable('Unknown artifact schema; original bytes preserved')
                for table,columns in expected.items():
                    if [r[1] for r in db.execute('PRAGMA table_info('+table+')')]!=columns:raise core.Unavailable('Unknown artifact columns; original bytes preserved')
                db.execute('PRAGMA max_page_count='+str(MAX_LIBRARY_BYTES//db.execute('PRAGMA page_size').fetchone()[0]))
                yield db
            except sqlite3.OperationalError as exc:
                if getattr(exc,'sqlite_errorcode',None)==sqlite3.SQLITE_FULL:raise core.Unavailable('Artifact library capacity reached; nothing was saved') from exc
                raise
            finally:
                db.close()

    def _object(self, db, identity, kind):
        row = db.execute('SELECT payload,bytes FROM objects WHERE id=? AND kind=?', (identity, kind)).fetchone()
        if not row: raise ValueError('Unknown ' + kind)
        obj = json.loads(row[0])
        if row[1] is not None and hashlib.sha256(row[1]).hexdigest() != obj['sha256']:
            raise core.Unavailable('Asset integrity mismatch')
        return obj, row[1]

    def _put(self, db, kind, value, raw=None):
        identity = core.digest({'kind': kind, 'value': value})
        if not db.in_transaction:db.execute('BEGIN IMMEDIATE')
        retained=db.execute('SELECT payload FROM objects WHERE id=?',(identity,)).fetchone()
        if retained:return json.loads(retained[0])
        if db.execute('SELECT count(*) FROM objects').fetchone()[0]>=MAX_LIBRARY_OBJECTS:raise core.Unavailable('Artifact library capacity reached')
        now=core.stamp()
        obj = dict(value, id=identity, kind=kind, revision=1, created_at=now, updated_at=now,
                   provenance={'kind':'local_tool_input','qualification':'owner_approved_local_asset' if kind=='asset' else 'manual_style_or_layout','actor':getattr(self.content,'actor',None) or 'legacy_content_tool'},
                   access={'profile_binding':self.content.binding_id,'scope':'profile_local'})
        db.execute('INSERT OR IGNORE INTO objects VALUES(?,?,?,?)', (identity, kind, core.canonical(obj).decode(), raw))
        return obj

    def library(self):
        if not self.path.exists(): return {'binding_id':self.content.binding_id,'available':False,'objects':[],'jobs':[]}
        with self.db() as db:
            return {'binding_id': self.content.binding_id, 'objects': [json.loads(r[0]) for r in db.execute('SELECT payload FROM objects ORDER BY rowid')],
                    'jobs': [json.loads(r[0]) for r in db.execute('SELECT payload FROM jobs ORDER BY rowid DESC LIMIT 40')]}

    def _record(self, identity):
        rows = self.content.snapshot()['records']
        row = next((r for r in rows if r['id'] == core.ident(identity)), None)
        if row is None: raise ValueError('Content not found; create the existing synthetic sample first')
        row.pop('source_status', None)
        return row

    def _request(self, action, **values):
        return dict(action=action, operation_id=str(uuid.uuid4()), binding_id=self.content.binding_id, **values)

    def add_asset(self, values):
        strict(values, 'title png_base64 approved rights')
        core.label(values['title'], 120); core.label(values['rights'], 500)
        if values['approved'] is not True: raise ValueError('Owner approval for local asset use required')
        raw = base64.b64decode(values['png_base64'], validate=True)
        if not 0 < len(raw) <= MAX_UPLOAD: raise ValueError('PNG too large')
        from PIL import Image
        image = Image.open(io.BytesIO(raw))
        if image.format != 'PNG' or not 0 < image.width <= 2400 or not 0 < image.height <= 2400: raise ValueError('Use PNG up to 2400 × 2400')
        image.load()
        value = {'title': values['title'], 'rights': values['rights'], 'approved': True,
                 'sha256': hashlib.sha256(raw).hexdigest(), 'width': image.width, 'height': image.height}
        self.initialize()
        with self.db() as db, db: return self._put(db, 'asset', value, raw)

    def brand(self, values):
        strict(values, 'title background foreground accent font')
        core.label(values['title'], 120)
        for key in ('background', 'foreground', 'accent'): core.color(values[key])
        if values['font'] not in {'sans', 'serif', 'mono'}: raise ValueError('Supported local font family required')
        self.initialize()
        with self.db() as db, db: return self._put(db, 'brand', values)

    def template(self, values):
        strict(values, 'title width height brand_id elements')
        core.label(values['title'], 120); scalar(values['width'], 320, 1600); scalar(values['height'], 320, 1600)
        self._elements(values['elements'], values['width'], values['height'])
        with self.db() as db, db:
            self._object(db, values['brand_id'], 'brand')
            for el in values['elements']:
                if el['type'] == 'image' and el['value']: self._object(db, el['value'], 'asset')
            return self._put(db, 'template', values)

    def _elements(self, elements, width, height):
        if not isinstance(elements, list) or not 1 <= len(elements) <= 24: raise ValueError('Use 1–24 elements')
        names = set()
        for e in elements:
            strict(e, 'name type x y width height order visible value color font_size')
            core.label(e['name'], 40)
            if e['name'] in names: raise ValueError('Element names must be unique')
            names.add(e['name'])
            if e['type'] not in {'image', 'text', 'shape'} or type(e['visible']) is not bool: raise ValueError('Unsupported element')
            for key, high in (('x', width - 1), ('y', height - 1), ('width', width), ('height', height)):
                scalar(e[key], 0 if key in {'x','y'} else 1, high)
            if e['x'] + e['width'] > width or e['y'] + e['height'] > height: raise ValueError('Element outside canvas')
            scalar(e['order'], 0, 100); scalar(e['font_size'], 12, 96); core.color(e['color'])
            if not isinstance(e['value'], str) or len(e['value']) > 10000: raise ValueError('Invalid element value')
        return elements

    def _reconcile(self, op):
        # Never guess after a lost response: read exact existing operation receipt.
        with self.db() as db:
            item = db.execute('SELECT payload FROM operations WHERE id=?', (op,)).fetchone()
            intent = json.loads(item[0]) if item else None
        if intent and intent.get('kind') in {'content_queue_archive','content_queue_restore'}:
            return dict(intent,state='complete')  # Non-composition receipts are terminal; never replay them.
        if not intent or intent['state'] in {'complete','failed'}: return intent
        receipt = self.content.receipt(intent['core_request']['operation_id'], core.digest(intent['core_request']))
        if receipt is None: return intent
        scene = dict(intent['scene'], version=receipt['record_version'], record_id=receipt['record_id'])
        # A newer post is okay: retain old version; read/export will flag unmatched current scene.
        intent.update(state='complete', result=scene)
        with self.db() as db, db:
            db.execute('INSERT OR IGNORE INTO scenes VALUES(?,?,?)', (scene['record_id'], scene['version'], core.canonical(scene).decode()))
            db.execute('UPDATE operations SET payload=? WHERE id=?', (core.canonical(intent).decode(), op))
        return intent

    def compose(self, values, operation_id):
        strict(values, 'id version template_id fields')
        core.ident(values['id']); core.integer(values['version'])
        if str(uuid.UUID(operation_id)) != operation_id: raise ValueError('Canonical operation UUID required')
        hashed = core.digest(values)
        with self.db() as db:
            prior = db.execute('SELECT hash,payload FROM operations WHERE id=?', (operation_id,)).fetchone()
        if prior:
            if prior[0] != hashed: raise core.Conflict('Operation ID already has different input')
            reconciled = self._reconcile(operation_id)
            if reconciled['state'] == 'complete': return reconciled['result']
            if reconciled['state'] == 'failed': raise core.Conflict(reconciled['error'])
            # Exact request below can safely retry the not-yet-committed core operation.
            intent = reconciled
        else:
            row = self._record(values['id'])
            if row['version'] != values['version']: raise core.Conflict('Content revision changed')
            with self.db() as db:
                template, _ = self._object(db, values['template_id'], 'template')
                brand, _ = self._object(db, template['brand_id'], 'brand')
                if not isinstance(values['fields'], dict) or set(values['fields']) - {e['name'] for e in template['elements']}:
                    raise ValueError('Only named template fields allowed')
                elements = copy.deepcopy(template['elements'])
                for e in elements:
                    if e['name'] in values['fields']: e['value'] = values['fields'][e['name']]
                    if e['type'] == 'image': self._object(db, e['value'], 'asset')
                self._elements(elements, template['width'], template['height'])
            scene = {'template': template, 'brand': brand, 'elements': elements, 'created_at': core.stamp()}
            core_request = self._request('update_composition', id=row['id'], version=row['version'], values=dict({k:v for k,v in row['composition'].items() if k not in {'revision','scene_sha256'}},scene_sha256=core.digest(scene)))
            intent = {'state': 'intent', 'scene': scene, 'core_request': core_request}
            with self.db() as db, db:
                db.execute('INSERT INTO operations VALUES(?,?,?)', (operation_id, hashed, core.canonical(intent).decode()))
        try:
            self.content.act(intent['core_request'])
        except core.Conflict as exc:
            receipt=self.content.receipt(intent['core_request']['operation_id'],core.digest(intent['core_request']))
            if receipt is None:
                intent.update(state='failed',error=str(exc))
                with self.db() as db, db:db.execute('UPDATE operations SET payload=? WHERE id=?',(core.canonical(intent).decode(),operation_id))
            raise
        if self.after_content_commit: self.after_content_commit()
        result = self._reconcile(operation_id)
        if result['state'] != 'complete': raise core.Unavailable('Composition save requires receipt reconciliation')
        return result['result']

    def scene(self, identity, version):
        # Materialize authoritative retained receipts; never replay a Content mutation.
        with self.db() as db:
            pending = [r[0] for r in db.execute('SELECT id FROM operations')]
        for op in pending:
            if getattr(self.content,'mutations_enabled',True):intent=self._reconcile(op)
            else:
                with self.db() as db:
                    item=db.execute('SELECT payload FROM operations WHERE id=?',(op,)).fetchone()
                    intent=json.loads(item[0]) if item else None
            if intent and intent.get('state')=='intent' and intent['core_request']['id']==identity:
                raise core.Conflict('Composition save has an unresolved intent; retry its exact operation before approval/export')
        with self.db() as db:
            found = db.execute('SELECT payload FROM scenes WHERE record_id=? AND version<=? ORDER BY version DESC LIMIT 1', (core.ident(identity), core.integer(version))).fetchone()
        if not found: raise core.Conflict('Populate a template for this content first')
        scene = json.loads(found[0])
        scene_hash=core.digest({k:v for k,v in scene.items() if k not in {'record_id','version'}})
        # Text-only edits retain scene by composition revision; any core scene edit requires repopulation.
        row = self._record(identity)
        with self.content._lock():
            db = self.content._read()
            try: original = self.content._record(db, identity, scene['version'])
            finally: db.close()
        if row['composition'].get('scene_sha256') is not None and row['composition']['scene_sha256']!=scene_hash:
            raise core.Conflict('Composition snapshot does not match its saved approval hash')
        if row['composition']['revision'] != original['composition']['revision']:
            raise core.Conflict('Composition changed; populate template again')
        return scene

    def read(self, identity):
        row = self._record(identity)
        try: scene = self.scene(identity, row['version']); problem = None
        except core.Conflict as exc: scene = None; problem = str(exc)
        return {'record': row, 'scene': scene, 'problem': problem,
                'tuple': core.preview_tuple(row, 'local-export')}

    def _render(self, row, scene, fmt):
        from PIL import Image, ImageDraw, ImageFont, ImageOps
        canvas = Image.new('RGB', (scene['template']['width'], scene['template']['height']), scene['brand']['background'])
        draw = ImageDraw.Draw(canvas)
        for e in sorted(scene['elements'], key=lambda x: x['order']):
            if not e['visible']: continue
            box = (e['x'], e['y'], e['x']+e['width'], e['y']+e['height'])
            if e['type'] == 'shape': draw.rectangle(box, fill=e['color'])
            elif e['type'] == 'image':
                with self.db() as db: _, raw = self._object(db, e['value'], 'asset')
                image = Image.open(io.BytesIO(raw)).convert('RGBA')
                image = ImageOps.contain(image, (e['width'], e['height']))
                canvas.paste(image, (e['x']+(e['width']-image.width)//2, e['y']+(e['height']-image.height)//2), image)
            else:
                value = e['value'].replace('{{headline}}', row['text']['headline']).replace('{{body}}', row['text']['body'])
                try:
                    family = {'sans':'Arial.ttf','serif':'Times New Roman.ttf','mono':'Courier New.ttf'}[scene['brand']['font']]
                    font = ImageFont.truetype('/System/Library/Fonts/Supplemental/'+family, e['font_size'])
                except OSError: font = ImageFont.load_default(size=e['font_size'])
                lines = []
                for para in value.split('\n'):
                    line = ''
                    for word in para.split(' '):
                        candidate = (line+' '+word).strip()
                        if draw.textlength(candidate, font=font) > e['width']:
                            if not line: raise ValueError('Word exceeds text box width; shorten it or enlarge field')
                            lines.append(line); line = word
                        else: line = candidate
                    lines.append(line)
                if len(lines)*(e['font_size']+5) > e['height']: raise ValueError('Text exceeds template box; shorten post or enlarge field')
                draw.multiline_text((e['x'], e['y']), '\n'.join(lines), font=font, fill=e['color'], spacing=5)
        stream = io.BytesIO(); canvas.save(stream, format=fmt.upper(), resolution=96)
        raw = stream.getvalue()
        if len(raw) > 12*1024*1024: raise ValueError('Artifact too large')
        return raw

    def preview(self, identity, version):
        row = self._record(identity)
        if row['version'] != version: raise core.Conflict('Preview revision changed')
        scene = self.scene(identity, version)
        return self._render(row, scene, 'png'), core.preview_tuple(row, 'local-export')

    def approve(self, values, operation_id=None):
        strict(values, 'id version confirmed')
        self.preview(values['id'], values['version'])
        request=self._request('approve', destination='local-export', **values)
        if operation_id is not None:request['operation_id']=operation_id
        return self.content.act(request)

    def export(self, values, operation_id):
        strict(values, 'id version approval_id format')
        if values['format'] not in {'png', 'pdf'}: raise ValueError('PNG or PDF required')
        if str(uuid.UUID(operation_id)) != operation_id: raise ValueError('Canonical operation UUID required')
        # Exact replay is independent of the current post revision. It returns only
        # the retained job identity/state, never rebinds or executes old output.
        if self.path.exists():
            with self.db() as db:
                prior=db.execute('SELECT payload FROM jobs WHERE id=?',(operation_id,)).fetchone()
            if prior:
                prior=json.loads(prior[0])
                if prior['request']!=values:raise core.Conflict('Export operation reused with different payload')
                return prior
        row = self._record(values['id']); scene = self.scene(values['id'], values['version'])
        if row['version'] != values['version']: raise core.Conflict('Export revision changed')
        with self.content._lock():
            db = self.content._read()
            try: tuple_ = self.content._approved(db, row, 'local-export', values['approval_id'])
            finally: db.close()
        job = dict(id=operation_id, state='queued', version=1, request=values, tuple=tuple_, scene_hash=core.digest(scene), created_at=core.stamp(), external_write=False)
        with self.db() as db, db:
            old = db.execute('SELECT payload FROM jobs WHERE id=?', (operation_id,)).fetchone()
            if old:
                old = json.loads(old[0])
                if old['request'] != values: raise core.Conflict('Export operation reused with different payload')
                return old
            db.execute('INSERT INTO jobs VALUES(?,?,NULL)', (operation_id, core.canonical(job).decode()))
        return job

    def job(self, identity):
        with self.db() as db:
            found = db.execute('SELECT payload FROM jobs WHERE id=?', (identity,)).fetchone()
        if not found: raise ValueError('Job not found')
        return json.loads(found[0])

    def run(self, identity, cancel=False):
        job = self.job(identity)
        if job['state'] in {'complete','cancelled'}: return job
        raw = None
        if cancel: job.update(state='cancelled', error=None)
        else:
            try:
                values = job['request']; row = self._record(values['id'])
                if row['version'] != values['version']: raise core.Conflict('Revision changed; review and export current post')
                scene = self.scene(row['id'], row['version'])
                if core.digest(scene) != job['scene_hash']: raise core.Conflict('Scene changed')
                with self.content._lock():
                    db = self.content._read()
                    try: self.content._approved(db, row, 'local-export', values['approval_id'])
                    finally: db.close()
                raw = self._render(row, scene, values['format'])
                job.update(state='complete', sha256=hashlib.sha256(raw).hexdigest(), bytes=len(raw), error=None)
            except Exception as exc: job.update(state='failed', error=str(exc)[:300])
        job.update(version=job['version']+1, finished_at=core.stamp())
        with self.db() as db, db: db.execute('UPDATE jobs SET payload=?,bytes=? WHERE id=?', (core.canonical(job).decode(), raw, identity))
        return job

    def artifact(self, identity):
        job = self.job(identity)
        if job['state'] != 'complete': raise core.Conflict('Artifact is not ready')
        with self.db() as db: raw = db.execute('SELECT bytes FROM jobs WHERE id=?', (identity,)).fetchone()[0]
        if raw is None or hashlib.sha256(raw).hexdigest() != job['sha256']: raise core.Unavailable('Artifact integrity mismatch')
        return bytes(raw), 'image/png' if job['request']['format']=='png' else 'application/pdf'


def execute(store, tool, values, *, capability, operation_id=None):
    """Typed PA adapter. Caller derives capability from existing trusted actor context.
    Imported material cannot supply capability. No default mutation permission.
    """
    if tool not in TOOLS: raise ValueError('Unsupported content tool')
    required = TOOLS[tool]
    if required!='read' and getattr(store.content,'mutations_enabled',True) is not True:
        raise core.Unavailable('Content writes are disabled; retained records and downloads remain readable')
    if capability not in {'read','write','approve'} or required == 'approve' and capability != 'approve' or required == 'write' and capability not in {'write','approve'}:
        raise PermissionError('Content tool authority is insufficient')
    if not isinstance(values, dict): raise ValueError('Tool arguments must be an object')
    if tool.startswith('content.video.'):
        from api.content_video import VideoIntake
        return VideoIntake(store).dispatch(tool,values,operation_id)
    if tool.startswith('content.simple.'):
        from api.content_simple import dispatch
        return dispatch(store,tool,values,operation_id,capability)
    if tool == 'content.brief.save':
        from api.content_briefs import BriefSources
        return BriefSources(store).save(values)
    if tool == 'content.library.initialize':
        strict(values,'confirmed')
        if values['confirmed'] is not True:raise ValueError('Explicit initialization required')
        store.initialize();return store.library()
    if tool == 'content.source.adopt':
        strict(values,'id version source_ref')
        return store.content.act(dict(store._request('adopt_source', **values),operation_id=operation_id))
    if tool == 'content.create':
        strict(values,'source_ref headline body')
        return store.content.act(dict(store._request('create', **values), operation_id=operation_id))
    if tool == 'content.library': strict(values, ''); return store.library()
    if tool == 'content.asset.add': return store.add_asset(values)
    if tool == 'content.brand.save': return store.brand(values)
    if tool == 'content.template.save': return store.template(values)
    if tool in {'content.populate','content.compose'}: return store.compose(values, operation_id)
    if tool == 'content.read': strict(values,'id'); return store.read(values['id'])
    if tool == 'content.text.update':
        strict(values,'id version values')
        return store.content.act(dict(store._request('update_text', **values), operation_id=operation_id))
    if tool == 'content.preview':
        strict(values,'id version'); raw, tuple_ = store.preview(values['id'], values['version'])
        return {'png_base64':base64.b64encode(raw).decode(), 'tuple':tuple_}
    if tool == 'content.approve': return store.approve(values, operation_id)
    if tool == 'content.export': return store.export(values, operation_id)
    strict(values,'job_id')
    if tool == 'content.job.run': return store.run(values['job_id'])
    if tool == 'content.job.cancel': return store.run(values['job_id'], cancel=True)
    return store.job(values['job_id'])

class Adapter:
    """Mount inside existing authenticated router; no socket or parallel auth stack."""
    def __init__(self, content, *, capability=None, sources=None):
        self.store = Artifacts(content)
        self.capability = capability
        self.sources = sources

    def dispatch(self, tool_name, args):
        # Native tool envelope; operation ID remains separate from typed arguments.
        strict(args, 'operation_id values')
        return execute(self.store, tool_name, args['values'], capability=self.capability,
                       operation_id=args['operation_id'])

    def http(self, method, path, body=None, query=None):
        try:
            query = query or {}
            path = path.removeprefix('/api/biggy/shared')
            if self.capability not in {'read','write','approve'}: raise PermissionError('Trusted content actor required')
            if method == 'GET' and path == '/content/sources':
                refs=self.sources() if self.sources is not None else [self.store.content.current_source()['reference']]
                return 200, {'sources':refs}
            if method == 'GET' and path == '/content/library':
                return 200, execute(self.store,'content.library',{},capability=self.capability)
            if method == 'GET' and path == '/content/records':
                return 200, self.store.content.snapshot()
            if method == 'GET' and path == '/content/artifact':
                strict(query,'job_id')
                raw,mime = self.store.artifact(query['job_id'])
                return 200, {'bytes':raw,'content_type':mime}
            if method == 'GET' and path == '/content/view':
                raw = (Path(__file__).resolve().parents[1]/'static/content-artifacts.html').read_bytes()
                return 200, {'bytes':raw,'content_type':'text/html; charset=utf-8'}
            if method == 'GET' and path == '/content/app.js':
                raw = (Path(__file__).resolve().parents[1]/'static/content-artifacts.js').read_bytes()
                return 200, {'bytes':raw,'content_type':'application/javascript'}
            if method == 'GET' and path == '/content/app.css':
                raw = (Path(__file__).resolve().parents[1]/'static/content-artifacts.css').read_bytes()
                return 200, {'bytes':raw,'content_type':'text/css'}
            if method == 'POST' and path == '/content/tool':
                strict(body,'tool operation_id values')
                return 200, self.dispatch(body['tool'],{'operation_id':body['operation_id'],'values':body['values']})
            return 404, {'error':'Unknown content route'}
        except PermissionError as exc: return 403, {'error':str(exc)}
        except core.Conflict as exc: return 409, {'error':str(exc)}
        except core.Unavailable as exc: return 503, {'error':str(exc)}
        except sqlite3.Error: return 503, {'error':'Artifact storage unavailable; retain the exact operation identity for reconciliation'}
        except (ValueError,TypeError,KeyError) as exc: return 400, {'error':str(exc)[:300]}
