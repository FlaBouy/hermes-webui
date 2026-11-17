"""Profile-owned Content editor; immutable accepted packages stay in Content receipts.
No publication authority, automatic browser migration, provider call or pruning.
"""
import copy
import json
import os
import stat
import uuid
from pathlib import Path
from api import content_poc as core

MAX_EDITOR_BYTES = 6 * 1024 * 1024
MAX_DRAFT_BYTES = 6 * 1024 * 1024 - 16384

def metric(name, used, limit, unit, scope):
    return dict(name=name, used=used, limit=limit, unit=unit, scope=scope,
                warning=used * 5 >= limit * 4, full=used >= limit)

def package_identity(seed):
    p = seed.get('saved_preview')
    return {k:p[k] for k in ('id','version','preview_hash')} if p else None

class Editor:
    def __init__(self, content):
        self.content = content
        self.root = content.home / 'webui-state/content/simple-workflow'
        self.path = self.root / 'editor-state.json'

    def read(self):
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(self.path)
        if not self.path.exists():
            return dict(schema=1, binding_id=self.content.binding_id, revision=0,
                        package=None, draft=None, fresh=False, operation_id=None)
        fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) != 0o600 or info.st_nlink != 1 or info.st_size > MAX_EDITOR_BYTES:
                raise core.Unavailable('Private bounded editor state required')
            with os.fdopen(fd, 'rb', closefd=False) as stream:
                value = json.loads(stream.read(MAX_EDITOR_BYTES + 1))
        finally:
            os.close(fd)
        if value.get('schema') != 1 or value.get('binding_id') != self.content.binding_id or type(value.get('revision')) is not int:
            raise core.Unavailable('Editor state identity changed; original bytes kept')
        return value

    def save_locked(self, values, operation, package):
        """Caller holds Workflow.operation_lock, shared with preview/accept."""
        core.exact(values, 'expected_revision package draft fresh')
        core.integer(values['expected_revision'], 0)
        if str(uuid.UUID(operation)) != operation: raise ValueError('Canonical operation required')
        if type(values['fresh']) is not bool: raise ValueError('Fresh flag required')
        draft = values['draft']
        core.exact(draft, 'headline context mood mode description copy comment comments record_id selection reference_png')
        for k, bound in [('headline',160),('context',10000),('mood',1000),('description',1000),('copy',10000),('comment',2000),('reference_png',5600000)]:
            if not isinstance(draft[k], str) or len(draft[k]) > bound: raise ValueError('Invalid draft ' + k)
        if draft['mode'] not in ('bones','new','reference'): raise ValueError('Invalid draft style')
        if not isinstance(draft['comments'],list) or len(draft['comments']) > 100 or any(not isinstance(x,str) or len(x)>2000 for x in draft['comments']): raise ValueError('Draft comment history exceeds bound')
        from api.content_publication import Publication
        Publication.validate_target(draft['selection'])
        if draft['record_id'] is not None: core.ident(draft['record_id'])
        if len(core.canonical(draft)) > MAX_DRAFT_BYTES: raise core.Unavailable('Shared draft capacity reached; copy text before reducing it')
        old = self.read()
        digest = core.digest(values)
        if old.get('operation_id') == operation:
            if old.get('request_hash') != digest: raise core.Conflict('Editor operation reused with different input')
            return old
        if old['revision'] != values['expected_revision']: raise core.Conflict('Draft changed in another window. Copy your edits, then reload to review the shared draft.')
        if values['package'] != package: raise core.Conflict('Saved package changed. Copy your edits, then reload before saving.')
        if not values['fresh'] and draft['record_id'] != (package or {}).get('id'): raise core.Conflict('Draft belongs to another idea; explicitly clear for a new idea.')
        value = dict(schema=1, binding_id=self.content.binding_id, revision=old['revision']+1,
                     package=package, draft=copy.deepcopy(draft), fresh=values['fresh'],
                     operation_id=operation, request_hash=digest, updated_at=core.stamp())
        raw = core.canonical(value)
        if len(raw) > MAX_EDITOR_BYTES: raise core.Unavailable('Shared editor capacity reached; nothing saved')
        self.root.mkdir(parents=True,exist_ok=True,mode=0o700)
        temp = self.root / ('editor-' + uuid.uuid4().hex + '.tmp')
        fd = os.open(temp,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600)
        try:
            with os.fdopen(fd,'wb') as stream: stream.write(raw); stream.flush(); os.fsync(stream.fileno())
            os.replace(temp,self.path)
            parent = os.open(self.root,os.O_RDONLY)
            try: os.fsync(parent)
            finally: os.close(parent)
        finally: temp.unlink(missing_ok=True)
        return value

    def project(self, seed):
        value = self.read()
        same = value['package'] == package_identity(seed)
        return dict(revision=value['revision'], package=package_identity(seed),
                    draft=value['draft'] if same else None, fresh=value['fresh'] if same else False,
                    stale_draft_retained=bool(value['draft'] and not same), operation_id=value.get('operation_id'),
                    draft_storage=metric('Shared draft',len(core.canonical(value['draft'])) if value['draft'] else 0,MAX_DRAFT_BYTES,'bytes','one serialized draft inside shared editor'),
                    storage=metric('Shared editor',self.path.stat().st_size if self.path.exists() else 0,MAX_EDITOR_BYTES,'bytes','one profile editor JSON; replaced atomically'))

def accepted_projection(store, seed):
    """Read-only proof from existing exact completed acceptance; never infer from a draft."""
    from api.content_receipts import Receipts
    p = seed.get('saved_preview')
    if not p: return None
    entries = Receipts(store.content.home/'webui-state/content/simple-workflow')
    if entries.indexed():
        with entries.database() as db:
            ids = [r[0] for r in db.execute("SELECT operation FROM receipts WHERE record_id=? AND binding_id=? AND version=? AND action='accept' AND state='complete' AND has_result=1 ORDER BY seq DESC",(p['id'],store.content.binding_id,p['version']))]
        source = ((op,entries[op]) for op in ids)
    else: source = entries.items()
    for operation, receipt in source:
        result = receipt.get('result') or {}
        if receipt.get('action') != 'accept' or receipt.get('state') != 'complete' or result.get('accepted') is not True: continue
        if (result.get('id'),result.get('version'),result.get('binding_id')) != (p['id'],p['version'],store.content.binding_id): continue
        # Bind the export's text/version/approval tuple, not only its pixels.
        job=store.job(result['job_id'])
        request=job.get('request') or {}
        if request.get('id')!=p['id'] or request.get('version')!=p['version'] or request.get('approval_id')!=result.get('approval_id') or core.digest(job.get('tuple'))!=p['preview_hash']:
            raise core.Unavailable('Accepted job does not cover this exact package')
        raw, _ = store.artifact(result['job_id'])
        import hashlib
        if hashlib.sha256(raw).hexdigest() != result.get('graphic_sha256'): raise core.Unavailable('Accepted graphic integrity changed')
        return dict(result, operation_id=operation, preview_hash=p['preview_hash'])
    return None

def storage_status(store):
    from api.content_artifacts import MAX_LIBRARY_BYTES,MAX_LIBRARY_OBJECTS
    result=[]
    if store.path.exists():
        # Read at capacity too: observation must survive a blocked write.
        import sqlite3
        from urllib.parse import quote
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(store.path)
        info=store.path.stat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600: raise core.Unavailable('Private artifact store required')
        db=sqlite3.connect('file:'+quote(str(store.path))+'?mode=ro',uri=True)
        try: count=db.execute('SELECT count(*) FROM objects').fetchone()[0]
        finally: db.close()
        result += [metric('Artifact library',info.st_size,MAX_LIBRARY_BYTES,'bytes','artifacts.sqlite allocated file'),metric('Artifact objects',count,MAX_LIBRARY_OBJECTS,'objects','objects table; scenes/jobs/operations excluded')]
    if store.content.path.exists():
        store.content._safe()
        result.append(metric('Content database',store.content.path.stat().st_size,core.MAX_DB,'bytes','content.sqlite allocated file'))
        import sqlite3
        from urllib.parse import quote
        db=sqlite3.connect('file:'+quote(str(store.content.path))+'?mode=ro',uri=True)
        try:
            for table,limit in core.CAPACITY_COUNTS.items():
                count=db.execute('SELECT count(*) FROM '+table).fetchone()[0]
                result.append(metric('Content '+table,count,limit,'rows','content.sqlite '+table+' table; not artifact jobs'))
        finally:db.close()
    root=store.content.home/'webui-state/content/simple-workflow'
    from api.content_receipts import Receipts,MAX_ENTRY
    receipts=Receipts(root)
    if receipts.indexed():
        with receipts.database() as db: largest=db.execute('SELECT coalesce(max(length(CAST(payload AS BLOB))),0) FROM receipts').fetchone()[0]
        result.append(metric('Largest workflow receipt',largest,MAX_ENTRY,'bytes','maximum individual receipt; aggregate receipt archive has no configured cap'))
    report=root/'owner-reported-publications.json'
    if report.exists():result.append(metric('Owner publication reports',report.stat().st_size,65536,'bytes','owner-reported-publications.json; statements remain separate from provider evidence'))
    return result


def state_token(store):
    """Cheap invalidation only; never evidence of a saved or accepted result."""
    paths=[store.content.path,store.path,store.content.home/'webui-state/content/simple-workflow/editor-state.json',store.content.home/'webui-state/content/simple-workflow/receipts.sqlite',store.content.home/'webui-state/content/simple-workflow/receipts.json',store.content.home/'webui-state/content/simple-workflow/owner-reported-publications.json',store.content.home/'webui-state/content/simple-workflow/receipts-authority.json']
    observed=[]
    from api.pa_planner_passive_cache import _safe_path
    for path in paths:
        _safe_path(path)
        if path.exists():
            info=path.stat();observed.append([info.st_ino,info.st_size,info.st_mtime_ns])
        else:observed.append(None)
    return core.digest(observed)


def current_package(store):
    """Editor CAS needs current image identity, not the entire library/acceptance UI."""
    from api.content_receipts import Receipts
    from api.content_simple import retained_preview
    rows=store.content.snapshot()['records']
    row=max(rows,key=lambda r:r['updated_at']) if rows else None
    preview=retained_preview(store,row,Receipts(store.content.home/'webui-state/content/simple-workflow')) if row else None
    return package_identity({'saved_preview':preview})
