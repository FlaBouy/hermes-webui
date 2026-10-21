"""First-party Notes: profile-owned storage shared by Planner and PA tools."""
from __future__ import annotations
import json
import hashlib
import re
import sqlite3
import stat
try:
    import fcntl
except ImportError:
    fcntl=None
import os
import uuid
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs

LINK_CATEGORIES={'task':'task','workspace_task':'task','project':'project','workspace_project':'project'}

class Conflict(ValueError):
    pass

def text(value, name, limit, required=False):
    if not isinstance(value, str) or len(value) > limit or (required and not value.strip()):
        raise ValueError('Invalid '+name)
    return value.strip() if name != 'body' else value

class Notes:
    def __init__(self, path, *, task_reader=None, project_reader=None, workspace_task_reader=None, workspace_project_reader=None):
        self.path=Path(path)
        self.task_reader=task_reader or (lambda: [])
        self.project_reader=project_reader or (lambda: [])
        self.workspace_task_reader=workspace_task_reader or (lambda: [])
        self.workspace_project_reader=workspace_project_reader or (lambda: [])

    def connect(self):
        if fcntl is None:raise ValueError('Biggy Notes writes require the Smedley backend')
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(self.path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        _safe_path(self.path)
        lock_path=self.path.with_suffix('.lock')
        _safe_path(lock_path)
        fd=os.open(lock_path,os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
        try:
            if not stat.S_ISREG(os.fstat(fd).st_mode): raise ValueError('Invalid Notes lock')
            fcntl.flock(fd,fcntl.LOCK_EX)
            return self._connect_locked()
        finally:
            os.close(fd)

    def _connect_locked(self):
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(self.path)
        existing=self.path.exists()
        if existing and (not stat.S_ISREG(self.path.lstat().st_mode) or self.path.stat().st_size>64*1024*1024):
            raise ValueError('Notes store is not a bounded regular file')
        if not existing:
            fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|getattr(os,'O_NOFOLLOW',0),0o600)
            os.close(fd)
        identity=self.path.stat()
        db=sqlite3.connect(self.path, timeout=10)
        try:
            db.execute('PRAGMA trusted_schema=OFF')
            if existing:
                if db.execute('PRAGMA user_version').fetchone()!=(1,): raise ValueError('Unsupported Notes store; existing bytes preserved')
                for table in ('notes','folders','operations'):
                    if db.execute('SELECT type FROM sqlite_master WHERE name=?',(table,)).fetchone()!=('table',): raise ValueError('Invalid Notes schema')
                db.execute('BEGIN')
                try: self._validate(db)
                finally: db.rollback()
            else:
                with db:
                    db.execute('CREATE TABLE notes (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
                    db.execute('CREATE TABLE folders (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
                    db.execute('CREATE TABLE operations (id TEXT PRIMARY KEY, payload_hash TEXT NOT NULL, receipt TEXT NOT NULL)')
                    db.execute('PRAGMA user_version=1')
                    db.execute('INSERT INTO folders VALUES (?,?)', ('default',json.dumps({'id':'default','name':'Notes','version':1})))
            _safe_path(self.path)
            current=self.path.stat()
            if (current.st_dev,current.st_ino)!=(identity.st_dev,identity.st_ino): raise ValueError('Notes store identity changed')
            os.chmod(self.path,0o600,follow_symlinks=False)
            return db
        except Exception:
            db.close()
            raise

    @staticmethod
    def _validate(db):
        folders={}
        for ident,raw in db.execute('SELECT id,payload FROM folders'):
            row=json.loads(raw)
            if not isinstance(row,dict) or row.get('id')!=ident or type(row.get('version')) is not int or row['version']<1:
                raise ValueError('Invalid stored folder')
            text(row.get('name'),'folder name',80,True)
            folders[ident]=row
        if 'default' not in folders: raise ValueError('Default folder missing')
        for ident,raw in db.execute('SELECT id,payload FROM notes'):
            row=json.loads(raw)
            if (not isinstance(row,dict) or row.get('id')!=ident or not re.fullmatch(r'[a-f0-9]{32}',ident)
                    or type(row.get('version')) is not int or row['version']<1 or row.get('folder_id') not in folders):
                raise ValueError('Invalid stored note')
            text(row.get('title'),'title',240);text(row.get('body'),'body',100000)
            if not isinstance(row.get('links'),list): raise ValueError('Invalid stored links')
            for field in ('created','updated'):
                stamp=datetime.fromisoformat(row[field])
                if stamp.tzinfo is None: raise ValueError('Invalid note clock')
            if row.get('deleted_at') is not None and datetime.fromisoformat(row['deleted_at']).tzinfo is None:
                raise ValueError('Invalid trash clock')

    def snapshot(self, *, query='', folder_id='', deleted=False):
        query=text(query,'query',240).casefold()
        if type(deleted) is not bool: raise ValueError('Invalid trash selection')
        with closing(self.connect()) as db:
            db.execute('BEGIN')
            folders=[json.loads(r[0]) for r in db.execute('SELECT payload FROM folders ORDER BY id')]
            rows=[json.loads(r[0]) for r in db.execute('SELECT payload FROM notes ORDER BY id')]
        rows=[r for r in rows if bool(r['deleted_at']) == deleted and (not folder_id or r['folder_id']==folder_id)
              and (not query or query in (r['title']+'\n'+r['body']).casefold())]
        return {'schema':'biggy.notes.v1','folders':folders,'notes':sorted(rows,key=lambda r:(r['updated'],r['id']),reverse=True)}

    def read(self, ident):
        with closing(self.connect()) as db:
            row=db.execute('SELECT payload FROM notes WHERE id=?',(str(ident),)).fetchone()
        if not row: raise ValueError('Note not found')
        return json.loads(row[0])

    def _links(self, value, previous=()):
        links=value.get('links',[])
        if not isinstance(links,list) or len(links)>2:raise ValueError('Invalid note links')
        result=[];categories=set();sources={}
        readers={'task':self.task_reader,'project':self.project_reader,
                 'workspace_task':self.workspace_task_reader,'workspace_project':self.workspace_project_reader}
        for link in links:
            if (not isinstance(link,dict) or set(link)!={'kind','id'} or not isinstance(link.get('kind'),str)
                    or link['kind'] not in LINK_CATEGORIES or not isinstance(link.get('id'),str)
                    or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',link['id'])):raise ValueError('Invalid note link')
            kind=link['kind'];category=LINK_CATEGORIES[kind]
            if category in categories:raise ValueError('Keep one linked task and one linked project per note')
            categories.add(category)
            # Existing references are preserved exactly even if another source is
            # temporarily unavailable or its record has since been removed.
            if link not in previous:
                if kind not in sources:
                    rows=readers[kind]()
                    if not isinstance(rows,list) or len(rows)>1000:raise ValueError('Linked source is unavailable')
                    sources[kind]={row['id'] for row in rows if isinstance(row,dict) and isinstance(row.get('id'),str)
                        and row.get('deleted_at') is None and row.get('status')!='archived'}
                if link['id'] not in sources[kind]:raise ValueError('Linked task or project is unavailable')
            result.append(dict(link))
        return result

    def act(self, request, *, operation=None):
        if not isinstance(request,dict): raise ValueError('Invalid Notes request')
        action=request.get('action')
        if action not in {'create','update','delete','restore','folder_create','folder_rename','folder_delete'}:
            raise ValueError('Unknown Notes action')
        stamp=datetime.now(timezone.utc).isoformat()
        folder_action=action.startswith('folder_'); table='folders' if folder_action else 'notes'
        with closing(self.connect()) as db, db:
            db.execute('BEGIN IMMEDIATE')
            if operation is not None:
                if not isinstance(operation,str) or not re.fullmatch(r'[a-f0-9]{64}',operation): raise ValueError('Invalid operation identity')
                digest=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
                prior=db.execute('SELECT payload_hash,receipt FROM operations WHERE id=?',(operation,)).fetchone()
                if prior:
                    if prior[0]!=digest: raise Conflict('This operation identity has different content')
                    return json.loads(prior[1])
            old=None
            if action not in {'create','folder_create'}:
                raw=db.execute(f'SELECT payload FROM {table} WHERE id=?',(str(request.get('id','')),)).fetchone()
                if not raw: raise ValueError('Note or folder not found')
                old=json.loads(raw[0])
                if type(request.get('version')) is not int or request['version']!=old['version']:
                    raise Conflict('This item changed on another screen. Your draft is retained. Copy any text you need, then reload the saved note before merging changes.')
            if folder_action:
                if action=='folder_delete':
                    if old['id']=='default': raise ValueError('Keep the default Notes folder')
                    if any(json.loads(r[0])['folder_id']==old['id'] for r in db.execute('SELECT payload FROM notes')):
                        raise ValueError('Move all notes, including trash, before removing this folder')
                    db.execute('DELETE FROM folders WHERE id=?',(old['id'],))
                    result={'deleted_folder_id':old['id']}
                    if operation is not None:
                        result.update(operation_id=operation,payload_hash=digest)
                        db.execute('INSERT INTO operations VALUES (?,?,?)',(operation,digest,json.dumps(result,ensure_ascii=False)))
                    return result
                name=text(request.get('name'),'folder name',80,True)
                if any(json.loads(r[0])['name'].casefold()==name.casefold() and (not old or json.loads(r[0])['id']!=old['id']) for r in db.execute('SELECT payload FROM folders')):
                    raise ValueError('A folder with that name already exists')
                row={'id':old['id'] if old else uuid.uuid4().hex,'name':name,'version':old['version']+1 if old else 1}
            else:
                if action in {'create','update'}:
                    if old and old['deleted_at']: raise ValueError('Restore this note before editing')
                    data=request.get('note')
                    if not isinstance(data,dict): raise ValueError('Invalid note')
                    folder=text(data.get('folder_id',old['folder_id'] if old else 'default'),'folder',128,True)
                    if not db.execute('SELECT 1 FROM folders WHERE id=?',(folder,)).fetchone(): raise ValueError('Folder not found')
                    row={'id':old['id'] if old else uuid.uuid4().hex,
                         'title':text(data.get('title',''),'title',240), 'body':text(data.get('body',''),'body',100000),
                         'folder_id':folder,'links':self._links({**data,'links':data.get('links',old.get('links',[]) if old else [])},old.get('links',[]) if old else []),'created':old['created'] if old else stamp,'deleted_at':None}
                else:
                    if (action=='restore') != bool(old['deleted_at']): raise ValueError('Note is already in that state')
                    row=dict(old);row['deleted_at']=stamp if action=='delete' else None
                row.update(updated=stamp,version=old['version']+1 if old else 1)
            db.execute(f'INSERT OR REPLACE INTO {table} VALUES (?,?)',(row['id'],json.dumps(row,ensure_ascii=False)))
            result={'folder' if folder_action else 'note':row}
            if operation is not None:
                result['operation_id']=operation;result['payload_hash']=digest
                db.execute('INSERT INTO operations VALUES (?,?,?)',(operation,digest,json.dumps(result,ensure_ascii=False)))
        return result

def store(*, profile_home=None):
    from api.profiles import get_active_hermes_home
    from api.office_planner import store as planner_store
    root=(profile_home if profile_home is not None else get_active_hermes_home())/'webui-state'
    def tasks():
        planner=planner_store()
        if planner.path.parent.parent != root:
            raise ValueError('Planner links are unavailable for this profile')
        return planner.snapshot()['tasks']
    def projects():
        # Explicit Project Review identities are already carried on planner tasks.
        return [{'id':ident} for ident in {r.get('review_project_id') for r in tasks()} if ident]
    def workspace(resource):
        if root.parent.name!='biggy':raise ValueError('Workspace links require the Biggy profile')
        from api.core_record_runtime import workspace_snapshot_via_existing_proxy
        snapshot=workspace_snapshot_via_existing_proxy(resource)
        if not isinstance(snapshot,dict) or set(snapshot)!={resource} or not isinstance(snapshot[resource],list):
            raise ValueError('Workspace source is unavailable')
        return snapshot[resource]
    return Notes(root/'biggy-notes/notes.sqlite',task_reader=tasks,project_reader=projects,
        workspace_task_reader=lambda:workspace('tasks'),workspace_project_reader=lambda:workspace('projects'))

def _receipt_shape(receipt, operation, payload_hash):
    if not isinstance(receipt,dict) or receipt.get('operation_id')!=operation or receipt.get('payload_hash')!=payload_hash or not isinstance(payload_hash,str) or not re.fullmatch(r'[a-f0-9]{64}',payload_hash):raise sqlite3.DatabaseError('Receipt identity unavailable')
    kinds=set(receipt)-{'operation_id','payload_hash'}
    if len(kinds)!=1 or not kinds<={'note','folder','deleted_folder_id'}:raise sqlite3.DatabaseError('Receipt result unavailable')
    kind=next(iter(kinds));value=receipt[kind]
    if kind=='deleted_folder_id':
        if not isinstance(value,str) or not re.fullmatch(r'[a-f0-9]{32}',value):raise sqlite3.DatabaseError('Receipt folder unavailable')
        return
    if not isinstance(value,dict) or not isinstance(value.get('id'),str) or not (re.fullmatch(r'[a-f0-9]{32}',value['id']) or kind=='folder' and value['id']=='default') or type(value.get('version')) is not int or value['version']<1:raise sqlite3.DatabaseError('Receipt row unavailable')
    if kind=='folder':text(value.get('name'),'receipt folder',80,True);return
    text(value.get('title'),'receipt title',240);text(value.get('body'),'receipt body',100000)
    if not isinstance(value.get('folder_id'),str) or not isinstance(value.get('links'),list) or len(value['links'])>2:raise sqlite3.DatabaseError('Receipt links unavailable')
    categories=set()
    for link in value['links']:
        if not isinstance(link,dict) or set(link)!={'kind','id'} or link.get('kind') not in LINK_CATEGORIES or not isinstance(link.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',link['id']) or LINK_CATEGORIES[link['kind']] in categories:raise sqlite3.DatabaseError('Receipt link unavailable')
        categories.add(LINK_CATEGORIES[link['kind']])
    for field in ('created','updated'):
        if datetime.fromisoformat(value[field]).tzinfo is None:raise sqlite3.DatabaseError('Receipt clock unavailable')
    if value.get('deleted_at') is not None and datetime.fromisoformat(value['deleted_at']).tzinfo is None:raise sqlite3.DatabaseError('Receipt trash clock unavailable')

def _operation_receipt(path, operation):
    """Passive receipt reconciliation: never initialize a missing Notes store."""
    from api.briefing_sources import readonly
    if not os.path.lexists(path):return None
    if path.lstat().st_mode & 0o077:raise sqlite3.DatabaseError('Private receipt store required')
    with closing(readonly(path)) as db:
        if db.execute('PRAGMA user_version').fetchone()!=(1,):raise sqlite3.DatabaseError('Receipt store schema unavailable')
        if set(db.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall())!={('notes',),('folders',),('operations',)}:raise sqlite3.DatabaseError('Receipt schema unavailable')
        for table,columns in {'notes':['id','payload'],'folders':['id','payload'],'operations':['id','payload_hash','receipt']}.items():
            info=db.execute('PRAGMA table_info('+table+')').fetchall()
            if [r[1] for r in info]!=columns or any(r[2]!='TEXT' or r[3]!=(0 if i==0 else 1) or r[5]!=(1 if i==0 else 0) for i,r in enumerate(info)):
                raise sqlite3.DatabaseError('Receipt columns unavailable')
        Notes._validate(db)
        row=db.execute('SELECT payload_hash,receipt FROM operations WHERE id=?',(operation,)).fetchone()
        if not row:return None
        receipt=json.loads(row[1])
        _receipt_shape(receipt,operation,row[0])
        return receipt

def handle(handler, parsed, *, post=False):
    from api.helpers import j
    from api.profiles import get_active_hermes_home,get_active_profile_name
    # Capture once; optional constraints never choose another store/profile.
    home=get_active_hermes_home();profile_name=get_active_profile_name()
    expected=handler.headers.get('X-Biggy-Notes-Binding')
    expected_profile=handler.headers.get('X-Biggy-Notes-Profile')
    guarded=expected is not None or expected_profile is not None
    binding='profile:'+hashlib.sha256(str(home).encode()).hexdigest()[:24]
    def reply(value,status=200):
        return j(handler,{**value,'binding_id':binding,'profile':profile_name} if guarded else value,status=status)
    try:
        if guarded and (not expected or expected!=binding or not expected_profile or expected_profile!=profile_name):
            raise Conflict('The Notes profile changed. Return to the original profile before saving this draft.')
        operation=handler.headers.get('X-Biggy-Notes-Operation')
        if operation is not None and (not guarded or not re.fullmatch(r'[a-f0-9]{64}',operation)):
            raise ValueError('Invalid Notes operation identity')
        if post:
            length=int(handler.headers.get('Content-Length','0'))
            if not 0<length<=512000: raise ValueError('Invalid Notes request size')
            request=json.loads(handler.rfile.read(length))
            if operation is not None:
                expected_hash=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False,allow_nan=False).encode()).hexdigest()
                try:prior=_operation_receipt(home/'webui-state/biggy-notes/notes.sqlite',operation)
                except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):return reply({'error':'Saved Notes result is unavailable. Its status remains unconfirmed.'},status=503)
                if prior is not None:
                    if prior['payload_hash']!=expected_hash:raise Conflict('This operation identity has different content')
                    return reply(prior)
            try:result=store(profile_home=home).act(request,operation=operation)
            except json.JSONDecodeError:
                if operation is not None:return reply({'error':'Saved Notes result is unavailable. Its status remains unconfirmed.'},status=503)
                raise
            if operation is not None:
                try:_receipt_shape(result,operation,expected_hash)
                except (sqlite3.Error,ValueError,TypeError,KeyError):return reply({'error':'Saved Notes result is unavailable. Its status remains unconfirmed.'},status=503)
            return reply(result)
        q=parse_qs(parsed.query or '',keep_blank_values=True)
        if 'operation_id' in q:
            if not guarded or set(q)!={'operation_id'} or len(q['operation_id'])!=1 or not re.fullmatch(r'[a-f0-9]{64}',q['operation_id'][0]):
                raise ValueError('Exact guarded Notes operation required')
            try:receipt=_operation_receipt(home/'webui-state/biggy-notes/notes.sqlite',q['operation_id'][0])
            except (OSError,sqlite3.Error,ValueError,TypeError,KeyError):return reply({'error':'Saved Notes result is unavailable. Its status remains unconfirmed.'},status=503)
            return reply({'state':'retained' if receipt else 'unknown','receipt':receipt})
        if 'id' in q: return reply({'note':store(profile_home=home).read(q['id'][0])})
        return reply(store(profile_home=home).snapshot(query=q.get('q',[''])[0],folder_id=q.get('folder_id',[''])[0],deleted=q.get('trash',['0'])[0]=='1'))
    except (OSError,sqlite3.Error):
        if guarded:return reply({'error':'Notes storage is unavailable. Check the retained save result before retrying.'},status=503)
        raise
    except Conflict as exc: return reply({'error':str(exc)},status=409)
    except (ValueError,TypeError) as exc: return reply({'error':str(exc)},status=400)
