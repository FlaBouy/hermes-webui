"""Indexed operation receipts; frozen legacy JSON is migration input, never replay fallback."""
import fcntl,hashlib,json,os,sqlite3,stat,time,uuid
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote
from api import content_poc as core
from api.pa_planner_passive_cache import _safe_path

MAX_ENTRY=64*1024*1024
CHUNK=1024*1024
SCHEMA=1

def private(path):
    _safe_path(path)
    info=path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600 or info.st_nlink!=1:
        raise core.Unavailable('Receipt file ownership or permissions need review')
    return info

def identity(path):
    s=private(path)
    return {k:getattr(s,k) for k in ('st_dev','st_ino','st_size','st_mtime_ns')}

def durable(value):
    # macOS assigns st_dev when a volume mounts, so it can change at a restart.
    # Anything compared against an identity saved on disk leaves it out.
    return {k:v for k,v in value.items() if k!='st_dev'}

def sync_directory(root):
    fd=os.open(root,os.O_RDONLY)
    try:os.fsync(fd)
    finally:os.close(fd)

def iter_legacy(path):
    """Parse one top-level receipt at a time; aggregate size has no limit."""
    _safe_path(path)
    if not path.exists():return
    before=identity(path);fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'r',encoding='utf-8',newline='') as stream:
        actual=os.fstat(stream.fileno())
        if any(getattr(actual,k)!=v for k,v in before.items()):raise core.Unavailable('Receipt archive changed before read')
        buffer='';position=0;eof=False;decoder=json.JSONDecoder()
        def more():
            nonlocal buffer,position,eof
            buffer=buffer[position:];position=0
            chunk=stream.read(CHUNK)
            if not chunk:eof=True
            buffer+=chunk
            if len(buffer)>MAX_ENTRY+CHUNK:raise core.Unavailable('One receipt exceeds the bounded entry size')
        def space():
            nonlocal position
            while True:
                while position<len(buffer) and buffer[position].isspace():position+=1
                if position<len(buffer) or eof:return
                more()
        def value():
            nonlocal position
            while True:
                try:item,end=decoder.raw_decode(buffer,position);raw=buffer[position:end];position=end;return item,raw
                except json.JSONDecodeError:
                    if eof:raise core.Unavailable('Receipt archive JSON is incomplete or malformed') from None
                    more()
        space()
        if position>=len(buffer) or buffer[position]!='{':raise core.Unavailable('Receipt archive must be an object')
        position+=1;space()
        if position<len(buffer) and buffer[position]=='}':position+=1
        else:
            while True:
                operation,_=value()
                if not isinstance(operation,str):raise core.Unavailable('Receipt operation key is invalid')
                space()
                if position>=len(buffer) or buffer[position]!=':':raise core.Unavailable('Receipt archive key separator is invalid')
                position+=1;space();receipt,raw=value()
                if not isinstance(receipt,dict):raise core.Unavailable('Receipt entry must be an object')
                if len(raw.encode())>MAX_ENTRY:raise core.Unavailable('One receipt exceeds the bounded entry size')
                yield operation,receipt,raw
                space()
                if position<len(buffer) and buffer[position]=='}':position+=1;break
                if position>=len(buffer) or buffer[position]!=',':raise core.Unavailable('Receipt archive entry separator is invalid')
                position+=1;space()
        space()
        if position!=len(buffer) or not eof:
            more();space()
            if position!=len(buffer) or not eof:raise core.Unavailable('Trailing receipt archive data')
        if identity(path)!=before:raise core.Unavailable('Receipt archive changed during read')

def projection(receipt):
    result=receipt.get('result') or {}
    if not isinstance(result,dict):raise core.Unavailable('Receipt result must be an object')
    version=result.get('version')
    return (receipt.get('action'),receipt.get('state'),result.get('id'),result.get('binding_id'),
        version if type(version) is int else None,result.get('headline'),result.get('preview_hash'),
        receipt.get('finished_at'),int(receipt.get('result') is not None),int(bool(result.get('png_base64'))),
        0 if result.get('mock') is False else 1 if result.get('mock') is True else None)

class Receipts:
    def __init__(self,root):
        self.root=Path(root);self.legacy=self.root/'receipts.json';self.path=self.root/'receipts.sqlite';self.marker=self.root/'receipts-authority.json'
        _safe_path(self.root)

    @contextmanager
    def database(self,write=False):
        if not (self.marker.exists() or self.marker.is_symlink()):
            if self.path.exists() or self.path.is_symlink():raise core.Unavailable('Receipt migration publication is incomplete')
            raise core.Unavailable('Receipt index has not been initialized')
        private(self.marker)
        if self.marker.stat().st_size>16384:raise core.Unavailable('Receipt authority marker exceeds bound')
        db=None
        try:
            authority=json.loads(self.marker.read_text());info=private(self.path)
            if authority['schema']!=SCHEMA or info.st_ino!=authority['inode']:
                raise core.Unavailable('Receipt index identity changed')
            if durable(identity(self.legacy))!=durable(authority['legacy_identity']):raise core.Unavailable('Frozen receipt archive changed; old writer must be stopped')
            db=sqlite3.connect('file:'+quote(str(self.path))+'?mode='+('rw' if write else 'ro'),uri=True,timeout=2)
            db.execute('PRAGMA trusted_schema=OFF')
            meta=dict(db.execute('SELECT key,value FROM meta'))
            if (private(self.path).st_dev,private(self.path).st_ino)!=(info.st_dev,info.st_ino):raise core.Unavailable('Receipt index changed while opening')
            if meta.get('generation')!=authority['generation'] or meta.get('schema')!=str(SCHEMA):
                db.close();raise core.Unavailable('Receipt authority generation changed')
        except core.Unavailable:
            if db is not None:db.close()
            raise
        except (OSError,ValueError,KeyError,TypeError,sqlite3.Error):
            if db is not None:db.close()
            raise core.Unavailable('Canonical receipt index unavailable; legacy replay is forbidden') from None
        try:yield db
        except sqlite3.Error:raise core.Unavailable('Canonical receipt index read failed; legacy replay is forbidden') from None
        finally:
            try:
                current=private(self.path)
                if (current.st_dev,current.st_ino)!=(info.st_dev,info.st_ino):raise core.Unavailable('Receipt index changed during operation')
            finally:db.close()

    def indexed(self):
        if self.marker.exists() or self.marker.is_symlink() or self.path.exists() or self.path.is_symlink():
            with self.database():pass
            return True
        return False

    def get(self,operation,default=None):
        if not self.indexed():
            found=default
            for key,value,_ in iter_legacy(self.legacy):
                if key==operation:found=value
            return found
        with self.database() as db:
            row=db.execute('SELECT CASE WHEN length(CAST(payload AS BLOB))<=? THEN payload END,payload_sha256 FROM receipts WHERE operation=?',(MAX_ENTRY,operation)).fetchone()
        if row is None:return default
        if row[0] is None or hashlib.sha256(row[0].encode()).hexdigest()!=row[1]:raise core.Unavailable('Canonical receipt integrity failed')
        if len(row[0].encode())>MAX_ENTRY:raise core.Unavailable('Canonical receipt exceeds bounded entry size')
        try:return json.loads(row[0])
        except (ValueError,TypeError):raise core.Unavailable('Canonical receipt JSON is malformed') from None

    def __getitem__(self,operation):
        result=self.get(operation)
        if result is None:raise KeyError(operation)
        return result

    def items(self):
        if not self.indexed():
            for op,value,_ in iter_legacy(self.legacy):yield op,value
            return
        with self.database() as db:
            for (op,) in db.execute('SELECT operation FROM receipts ORDER BY seq'):
                yield op,self[op]

    def preview_candidates(self,record,binding,version):
        if not self.indexed():
            for op,value in self.items():
                result=value.get('result') or {}
                if result.get('id')==record and result.get('binding_id')==binding:yield op,value
            return
        with self.database() as db:
            for (op,) in db.execute('SELECT operation FROM receipts WHERE record_id=? AND binding_id=? AND version<=? AND has_png=1 ORDER BY version DESC,seq',(record,binding,version)):
                yield op,self[op]

    def history(self,record,binding):
        if not self.indexed():
            rows=[]
            for op,value in self.items():
                result=value.get('result') or {}
                if value.get('action')=='preview' and value.get('state')=='complete' and result.get('id')==record and result.get('binding_id')==binding and result.get('mock') is False:
                    rows.append({k:result.get(k) for k in ('version','headline','preview_hash')}|{'operation_id':op,'created_at':value.get('finished_at')})
            return sorted(rows,key=lambda v:v['version'],reverse=True)
        with self.database() as db:
            return [dict(zip(('operation_id','version','headline','preview_hash','created_at'),row)) for row in db.execute("SELECT operation,version,headline,preview_hash,finished_at FROM receipts WHERE record_id=? AND binding_id=? AND action='preview' AND state='complete' AND mock=0 ORDER BY version DESC,seq",(record,binding))]

    def unresolved(self,exclude):
        if not self.indexed():return any(op!=exclude and value.get('result') is None and value.get('state')!='failed' for op,value in self.items())
        with self.database() as db:return db.execute("SELECT 1 FROM receipts WHERE operation!=? AND has_result=0 AND (state IS NULL OR state!='failed') LIMIT 1",(exclude,)).fetchone() is not None

    def require_writable(self):
        with self.database(write=True):pass

    def prepare(self,held_lock):
        if self.marker.exists() or self.marker.is_symlink():self.require_writable()
        else:migrate(self.root,held_lock=held_lock)

    def put(self,operation,value):
        """Caller holds workflow.lock. Commit each intent before external work."""
        payload=json.dumps(value,ensure_ascii=False,separators=(',',':'))
        if len(payload.encode())>MAX_ENTRY:raise core.Unavailable('Receipt exceeds bounded entry size')
        fields=projection(value)
        with self.database(write=True) as db,db:
            db.execute('BEGIN IMMEDIATE')
            old=db.execute('SELECT payload FROM receipts WHERE operation=?',(operation,)).fetchone()
            if old:
                prior=json.loads(old[0])
                if prior.get('hash')!=value.get('hash') or prior.get('result') is not None and prior.get('result')!=value.get('result'):
                    raise core.Conflict('Committed receipt identity/result cannot be replaced')
            db.execute('INSERT INTO receipts(operation,payload,payload_sha256,action,state,record_id,binding_id,version,headline,preview_hash,finished_at,has_result,has_png,mock) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(operation) DO UPDATE SET payload=excluded.payload,payload_sha256=excluded.payload_sha256,action=excluded.action,state=excluded.state,record_id=excluded.record_id,binding_id=excluded.binding_id,version=excluded.version,headline=excluded.headline,preview_hash=excluded.preview_hash,finished_at=excluded.finished_at,has_result=excluded.has_result,has_png=excluded.has_png,mock=excluded.mock',(operation,payload,hashlib.sha256(payload.encode()).hexdigest(),*fields))

@contextmanager
def maintenance_lock(root):
    path=Path(root)/'workflow.lock';fd=os.open(path,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW,0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)!=0o600:raise core.Unavailable('Unsafe receipt maintenance lock')
        try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise core.Unavailable('Receipt writer is active; migration refused') from None
        yield
    finally:os.close(fd)

@contextmanager
def migration_lock(root,held_lock):
    if held_lock is None:
        with maintenance_lock(root):yield
        return
    path=Path(root)/'workflow.lock';info=os.fstat(held_lock);current=private(path)
    if (info.st_dev,info.st_ino)!=(current.st_dev,current.st_ino):raise core.Unavailable('Receipt writer lock identity changed')
    try:fcntl.flock(held_lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except BlockingIOError:raise core.Unavailable('Receipt writer lock is unavailable') from None
    yield  # Caller retains/releases this same descriptor; no second-FD lock.

def publish_marker(store,meta):
    if meta.get('schema')!=str(SCHEMA):raise core.Unavailable('Receipt index schema is unsupported')
    try:
        uuid.UUID(meta['generation']);before=json.loads(meta['legacy_identity'])
        if durable(identity(store.legacy))!=durable(before) or _hash_file(store.legacy)!=meta['legacy_sha256']:
            raise core.Unavailable('Receipt archive changed before authority publication')
    except (ValueError,KeyError,TypeError):raise core.Unavailable('Receipt index migration metadata is invalid') from None
    info=private(store.path);authority={'schema':SCHEMA,'generation':meta['generation'],'device':info.st_dev,'inode':info.st_ino,'legacy_identity':before,'entries':int(meta['count'])}
    marker=store.marker.with_name(store.marker.name+'.'+uuid.uuid4().hex+'.tmp')
    fd=os.open(marker,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
    with os.fdopen(fd,'w') as stream:json.dump(authority,stream);stream.flush();os.fsync(stream.fileno())
    os.replace(marker,store.marker);sync_directory(store.root)
    with store.database():pass
    return authority

def migrate(root,*,checkpoint=None,held_lock=None):
    """Explicit maintenance or first write under existing lock; readers never migrate."""
    store=Receipts(root)
    with migration_lock(root,held_lock):
        if store.marker.exists() or store.marker.is_symlink():
            with store.database():return {'state':'already_indexed'}
        if store.path.exists() or store.path.is_symlink():
            private(store.path)
            try:
                db=sqlite3.connect('file:'+quote(str(store.path))+'?mode=ro',uri=True)
                try:
                    db.execute('PRAGMA trusted_schema=OFF');meta=dict(db.execute('SELECT key,value FROM meta'))
                    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or int(meta['count'])!=db.execute('SELECT COUNT(*) FROM receipts').fetchone()[0]:
                        raise core.Unavailable('Interrupted receipt index is not complete')
                finally:db.close()
                publish_marker(store,meta)
            except (sqlite3.Error,ValueError,KeyError,OSError):raise core.Unavailable('Interrupted receipt index needs review; no legacy replay') from None
            return {'state':'publication_resumed','entries':int(meta['count'])}
        if not store.legacy.exists() and not store.legacy.is_symlink():
            fd=os.open(store.legacy,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600)
            with os.fdopen(fd,'w') as stream:stream.write('{}');stream.flush();os.fsync(stream.fileno())
            sync_directory(store.root)
        before=identity(store.legacy);generation=str(uuid.uuid4());temp=store.root/('receipts-'+generation+'.tmp')
        fd=os.open(temp,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600);os.close(fd)
        db=sqlite3.connect(temp)
        try:
            db.execute('PRAGMA journal_mode=DELETE');db.execute('PRAGMA synchronous=FULL')
            db.executescript('CREATE TABLE meta(key TEXT PRIMARY KEY,value TEXT NOT NULL); CREATE TABLE receipts(seq INTEGER PRIMARY KEY,operation TEXT UNIQUE NOT NULL,payload TEXT NOT NULL,payload_sha256 TEXT NOT NULL,action TEXT,state TEXT,record_id TEXT,binding_id TEXT,version INTEGER,headline TEXT,preview_hash TEXT,finished_at TEXT,has_result INTEGER NOT NULL,has_png INTEGER NOT NULL,mock INTEGER); CREATE INDEX receipt_preview ON receipts(record_id,binding_id,has_png,version DESC); CREATE INDEX receipt_history ON receipts(record_id,binding_id,action,state,mock,version DESC);')
            db.execute('BEGIN IMMEDIATE');count=0
            for op,value,raw in iter_legacy(store.legacy):
                try:db.execute('INSERT INTO receipts(operation,payload,payload_sha256,action,state,record_id,binding_id,version,headline,preview_hash,finished_at,has_result,has_png,mock) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(op,raw,hashlib.sha256(raw.encode()).hexdigest(),*projection(value)))
                except sqlite3.IntegrityError:raise core.Unavailable('Duplicate receipt operation in legacy archive; migration refused') from None
                count+=1
                if checkpoint:checkpoint('entry',count)
            if identity(store.legacy)!=before:raise core.Unavailable('Receipt archive changed during migration')
            meta={'schema':str(SCHEMA),'generation':generation,'legacy_sha256':_hash_file(store.legacy),'legacy_identity':json.dumps(before),'count':str(count)}
            db.executemany('INSERT INTO meta VALUES(?,?)',list(meta.items()));db.commit()
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise core.Unavailable('Receipt index validation failed')
        finally:db.close()
        if checkpoint:checkpoint('before_publish',count)
        if identity(store.legacy)!=before:raise core.Unavailable('Receipt archive changed before publication')
        os.replace(temp,store.path);sync_directory(store.root)
        if checkpoint:checkpoint('before_marker',count)
        publish_marker(store,meta)
        return {'state':'indexed','entries':count,'generation':generation,'legacy_unchanged':True}

def _hash_file(path):
    before=identity(path);digest=hashlib.sha256();fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
    with os.fdopen(fd,'rb') as stream:
        if any(getattr(os.fstat(stream.fileno()),key)!=value for key,value in before.items()):raise core.Unavailable('Receipt archive handle changed')
        while chunk:=stream.read(CHUNK):digest.update(chunk)
    if identity(path)!=before:raise core.Unavailable('Receipt archive changed while hashing')
    return digest.hexdigest()
