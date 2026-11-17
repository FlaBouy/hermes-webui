"""Profile-bound shared-record service. Collection-owned data only; external authorities stay external.
All caller identity is injected by an authenticated server, never accepted from payloads.
"""
from __future__ import annotations
import contextlib, hashlib, json, math, os, re, shutil, sqlite3, stat, tempfile, uuid
from datetime import datetime, timezone
from pathlib import Path

KINDS={'text','number','datetime','checkbox','select','multi_select','relation'}
NAMESPACES={'workspace_task','workspace_project','biggy_note','office_planner_task','collection_record'}
def now(): return datetime.now(timezone.utc).isoformat()
def dump(v): return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False)
def uid(v):
    if not isinstance(v,str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,160}',v): raise ValueError('invalid identity')
    return v
def ref(v):
    if not isinstance(v,dict) or set(v)-{'namespace','id','revision','account_id'}: raise ValueError('invalid reference')
    if v.get('namespace') not in NAMESPACES: raise ValueError('unsupported authority')
    uid(v.get('id'))
    account=v.get('account_id')
    if not isinstance(account,str) or not account or len(account)>240 or any(ord(c)<32 for c in account): raise ValueError('account identity required')
    if not isinstance(v.get('revision'),(str,int)) or isinstance(v.get('revision'),bool) or (isinstance(v.get('revision'),int) and v['revision']<0) or (isinstance(v.get('revision'),str) and not 1<=len(v['revision'])<=100): raise ValueError('reference revision required')
    return v

class Conflict(ValueError): pass
class Denied(ValueError): pass
class Store:
    APP_ID=0x42475243
    VERSION=2
    def __init__(self,root, *, owner_binding, resolver=None, initialize=False,promoter=None,promotion_receipt=None,promotion_account=None):
        uid(owner_binding);self.client_operation=None;self.owner_binding=owner_binding;self.promotion_account=promotion_account;self.require_authority_binding=True
        self.root=Path(root).absolute(); self.files=self.root/'files'; self.intents=self.root/'intents'; self.imports=self.root/'imports'; self.promotions=self.root/'promotions'; self.requests=self.root/'requests'; self.resolver=resolver;self.promoter=promoter;self.promotion_receipt=promotion_receipt
        self._paths()
        database=self.root/'records.sqlite'
        if not database.exists():
            if initialize: self._initialize()
            else: return
        self._verify()
    def _paths(self):
        for p in (self.root,*self.root.parents):
            if p.is_symlink(): raise ValueError('symlink store path refused')
        if self.root.exists():
            st=self.root.stat()
            if not stat.S_ISDIR(st.st_mode) or st.st_uid!=os.getuid() or st.st_mode & 0o077: raise ValueError('store root must be private and owned')
        for p in (self.files,self.intents,self.imports,self.promotions,self.requests,self.root/'records.sqlite'):
            if p.is_symlink(): raise ValueError('symlink store entry refused')
            if p.exists():
                st=p.stat()
                if st.st_uid!=os.getuid() or st.st_mode & 0o077: raise ValueError('store entries must be private and owned')
                if p in (self.files,self.intents,self.imports,self.promotions,self.requests) and not stat.S_ISDIR(st.st_mode): raise ValueError('attachment directory required')
                if p not in (self.files,self.intents,self.imports,self.promotions,self.requests) and not stat.S_ISREG(st.st_mode): raise ValueError('regular database required')
    def _initialize(self):
        if self.root.exists() and any(self.root.iterdir()): raise ValueError('initialization requires empty new store')
        self.root.parent.mkdir(parents=True,mode=0o700,exist_ok=True)
        stage=Path(tempfile.mkdtemp(prefix='.'+self.root.name+'-initialize-',dir=self.root.parent))
        # Retained stage marker makes an interrupted initialization inspectable. The
        # empty store is published only after schema+binding commit and fsync.
        marker={'phase':'initializing','target':str(self.root),'binding':self.owner_binding}
        fd=os.open(stage/'initialization.json',os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        with os.fdopen(fd,'w') as f:f.write(dump(marker));f.flush();os.fsync(f.fileno())
        for folder in ('files','intents','imports','promotions','requests'):(stage/folder).mkdir(mode=0o700)
        c=sqlite3.connect(stage/'records.sqlite');os.chmod(stage/'records.sqlite',0o600)
        try:
            c.executescript("""PRAGMA application_id=1111970371; PRAGMA user_version=2;
            CREATE TABLE identity(binding TEXT PRIMARY KEY NOT NULL);
            CREATE TABLE objects(id TEXT PRIMARY KEY, profile TEXT NOT NULL, kind TEXT NOT NULL, revision INTEGER NOT NULL, body TEXT NOT NULL);
            CREATE TABLE revisions(id TEXT NOT NULL, revision INTEGER NOT NULL, body TEXT NOT NULL, PRIMARY KEY(id,revision));
            CREATE TABLE receipts(profile TEXT NOT NULL, operation_id TEXT NOT NULL, digest TEXT NOT NULL, result TEXT NOT NULL, PRIMARY KEY(profile,operation_id));
            CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT, profile TEXT NOT NULL, operation_id TEXT NOT NULL, target_id TEXT NOT NULL, revision INTEGER NOT NULL, actor TEXT NOT NULL, time TEXT NOT NULL, UNIQUE(profile,operation_id));
            """)
            c.execute('INSERT INTO identity VALUES(?)',(self.owner_binding,));c.commit()
        finally:c.close()
        fd=os.open(stage/'records.sqlite',os.O_RDONLY)
        try:os.fsync(fd)
        finally:os.close(fd)
        if self.root.exists() and any(self.root.iterdir()):raise Conflict('record initialization raced another writer; stage retained')
        os.replace(stage,self.root)
        parent=os.open(self.root.parent,os.O_RDONLY)
        try:os.fsync(parent)
        finally:os.close(parent)
    def _verify(self):
        self._paths()
        c=sqlite3.connect((self.root/'records.sqlite').as_uri()+'?mode=ro',uri=True)
        try:
            if c.execute('PRAGMA application_id').fetchone()[0]!=self.APP_ID or c.execute('PRAGMA user_version').fetchone()[0]!=self.VERSION: raise ValueError('unqualified records database')
            expected={'identity':['binding'],'objects':['id','profile','kind','revision','body'],'revisions':['id','revision','body'],'receipts':['profile','operation_id','digest','result'],'events':['seq','profile','operation_id','target_id','revision','actor','time']}
            tables={r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
            if tables!=set(expected): raise ValueError('unqualified records schema')
            identity=c.execute('SELECT binding FROM identity').fetchall()
            if identity!=[(self.owner_binding,)]: raise Denied('records profile binding mismatch')
            if any(kind not in {'table','index'} or kind=='index' and sql is not None for kind,sql in c.execute('SELECT type,sql FROM sqlite_master')): raise ValueError('unqualified records schema objects')
            for table,columns in expected.items():
                if [r[1] for r in c.execute('PRAGMA table_info('+table+')')]!=columns: raise ValueError('unqualified records schema')
            if c.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('records database corruption')
        finally: c.close()
    @contextlib.contextmanager
    def db(self,write=False):
        self._paths()
        if not (self.root/'records.sqlite').exists(): raise KeyError('shared records store not initialized')
        self._verify()
        c=sqlite3.connect((self.root/'records.sqlite').as_uri()+('?mode=rw' if write else '?mode=ro'),uri=True,timeout=10); c.row_factory=sqlite3.Row
        try:
            c.execute('PRAGMA foreign_keys=ON'); c.execute('BEGIN IMMEDIATE' if write else 'BEGIN'); yield c
            if write: c.commit()
        except BaseException:
            if write: c.rollback()
            raise
        finally: c.close()
    def _identity(self,profile,actor):
        uid(profile);uid(actor)
        if profile!=self.owner_binding: raise Denied('record profile changed')
    def _get(self,c,id,profile,revision=None):
        row=c.execute('SELECT * FROM objects WHERE id=? AND profile=?',(uid(id),profile)).fetchone()
        if not row: raise KeyError('record not found')
        if revision is None: return json.loads(row['body'])
        row=c.execute('SELECT body FROM revisions WHERE id=? AND revision=?',(id,revision)).fetchone()
        if not row: raise KeyError('revision not found')
        return json.loads(row['body'])
    def get(self,id,*,profile,actor,revision=None):
        self._identity(profile,actor)
        if revision is not None and (type(revision) is not int or revision<1): raise ValueError('revision must be positive integer')
        with self.db() as c: return self._get(c,id,profile,revision)
    def list(self,*,profile,actor,kind=None,offset=0,limit=50):
        self._identity(profile,actor)
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100: raise ValueError('pagination')
        with self.db() as c:
            rows=c.execute('SELECT body FROM objects WHERE profile=? AND (? IS NULL OR kind=?) ORDER BY id LIMIT ? OFFSET ?',(profile,kind,kind,limit,offset)).fetchall()
            return [json.loads(r[0]) for r in rows]
    def _schema(self,schema):
        if not isinstance(schema,dict) or len(schema)>40: raise ValueError('schema must contain at most 40 fields')
        for name,spec in schema.items():
            uid(name)
            if not isinstance(spec,dict) or set(spec)-{'type','required','options','namespace'} or spec.get('type') not in KINDS: raise ValueError('invalid field definition')
            if 'required' in spec and not isinstance(spec['required'],bool): raise ValueError('required must be boolean')
            if spec['type'] in {'select','multi_select'}:
                options=spec.get('options')
                if not isinstance(options,list) or not options or len(options)!=len(set(options)) or any(not isinstance(o,str) for o in options): raise ValueError('options required')
            if spec.get('namespace') is not None and spec['namespace'] not in NAMESPACES: raise ValueError('relation namespace')
    def _fields(self,schema,values):
        if not isinstance(values,dict) or set(values)-set(schema): raise ValueError('unknown field')
        for key,spec in schema.items():
            v=values.get(key)
            if v is None:
                if spec.get('required'): raise ValueError('required field: '+key)
                continue
            typ=spec['type']; valid=True
            if typ=='text': valid=isinstance(v,str) and len(v)<=20000
            elif typ=='number': valid=isinstance(v,(float,int)) and not isinstance(v,bool) and math.isfinite(v)
            elif typ=='checkbox': valid=isinstance(v,bool)
            elif typ=='datetime':
                try: valid=isinstance(v,str) and datetime.fromisoformat(v.replace('Z','+00:00')).tzinfo is not None
                except (ValueError,AttributeError): valid=False
            elif typ=='select': valid=isinstance(v,str) and v in spec['options']
            elif typ=='multi_select': valid=isinstance(v,list) and all(isinstance(x,str) and x in spec['options'] for x in v) and len(v)==len(set(v))
            elif typ=='relation':
                ref(v); valid=not spec.get('namespace') or v['namespace']==spec['namespace']
            if not valid: raise ValueError('invalid '+typ+' field: '+key)
    def _validate(self,c,obj,profile,actor,old=None,historical=False):
        if not isinstance(obj.get('title'),str) or not obj['title'].strip() or len(obj['title'])>500: raise ValueError('title required')
        if not isinstance(obj.get('body',''),str) or len(obj.get('body',''))>100000: raise ValueError('body size')
        if not isinstance(obj.get('tags',[]),list) or any(not isinstance(t,str) or len(t)>100 for t in obj.get('tags',[])): raise ValueError('tags')
        if obj.get('provenance') not in {'owner_statement','imported','pa_proposal','verified_fact','synthetic_fixture'}: raise ValueError('provenance required')
        if not isinstance(obj.get('links',[]),list): raise ValueError('links list')
        if not isinstance(obj.get('fields',{}),dict) or not isinstance(obj.get('children',[]),list): raise ValueError('fields object and child references list required')
        def references(o):
            return o.get('links',[])+o.get('children',[])+[v for v in o.get('fields',{}).values() if isinstance(v,dict) and 'namespace' in v]
        previous={dump(r) for r in references(old or {})}
        for link in references(obj):
            ref(link)
            if dump(link) in previous: continue
            if link['namespace']=='collection_record':
                if link['account_id']!=profile: raise Denied('foreign collection account')
                linked=self._get(c,link['id'],profile,link['revision'])
                if linked['kind']!='record': raise ValueError('relation target must be record')
            else:
                resolved=self.resolver(link,profile=profile,actor=actor) if self.resolver else None
                if not isinstance(resolved,dict) or resolved.get('state')!='resolved' or resolved.get('reference')!=link: raise Denied('external relation not qualified by authority')
        if obj['kind']=='collection': self._schema(obj.get('schema'))
        elif obj['kind']=='record':
            col=self._get(c,obj.get('collection_id'),profile,obj.get('collection_revision') if historical else None)
            obj['collection_revision']=col['revision']
            if col['kind']!='collection': raise ValueError('collection required')
            self._fields(col['schema'],obj.get('fields',{}))
            for section in obj.get('sections',[]):
                if not isinstance(section,dict) or set(section)-{'title','body','checked','children'}: raise ValueError('section fields')
                if not isinstance(section.get('title',''),str) or not isinstance(section.get('body',''),str): raise ValueError('section text')
                if 'children' in section: raise ValueError('use child page references; arbitrary nested instruction data is not executed')
                if 'checked' in section and not isinstance(section['checked'],bool): raise ValueError('checklist boolean')
            for child in obj.get('children',[]): ref(child)
        elif obj['kind']=='view':
            col=self._get(c,obj.get('collection_id'),profile,obj.get('collection_revision') if historical else None)
            obj['collection_revision']=col['revision']
            if col['kind']!='collection' or obj.get('layout') not in {'table','board'}: raise ValueError('view layout')
            field=obj.get('group_by')
            if obj['layout']=='board' and (field not in col['schema'] or col['schema'][field]['type']!='select'): raise ValueError('board requires select field')
            if set(obj.get('filters',{}))-set(col['schema']): raise ValueError('filter fields')
            for key,val in obj.get('filters',{}).items(): self._fields({key:{**col['schema'][key],'required':False}},{key:val})
            if 'descending' in obj and not isinstance(obj['descending'],bool): raise ValueError('descending boolean')
            if obj.get('sort_by') is not None and obj['sort_by'] not in {*col['schema'],'title','updated_at'}: raise ValueError('sort field')
        elif obj['kind']=='template':
            values=obj.get('template_values')
            if not isinstance(values,dict) or set(values)-{'kind','title','body','tags','schema','fields','sections','children','links'} or values.get('kind') not in {'collection','record'}: raise ValueError('invalid template')
            if values['kind']=='collection': self._schema(values.get('schema'))
            elif not isinstance(values.get('fields',{}),dict): raise ValueError('template fields')
        else: raise ValueError('unsupported kind')
        if obj.get('workflow_state','Discuss') not in {'Discuss','Explore','Park','Promote'}: raise ValueError('workflow state')
        if 'promotion' in obj:
            promotion=obj['promotion']
            if not isinstance(promotion,dict) or set(promotion)!={'operation_id','source_revision','target','payload_hash'}: raise ValueError('promotion metadata')
            ref(promotion['target']);uid(promotion['operation_id'])
            if promotion['target'] not in obj.get('links',[]): raise ValueError('promotion target must retain typed source link')
        if 'template_source' in obj:
            source=obj['template_source']
            if not isinstance(source,dict) or set(source)!={'id','revision','account_id'} or source['account_id']!=profile: raise ValueError('template source identity')
            uid(source['id'])
            original=self._get(c,source['id'],profile,source['revision'])
            if original['kind'] not in {'collection','record','template'}: raise ValueError('template source kind')
    def mutate(self,request,*,profile,actor):
        self._identity(profile,actor)
        if not isinstance(request,dict) or set(request)-{'operation_id','action','id','expected_revision','values'}: raise ValueError('request fields')
        op=uid(request.get('operation_id')); action=request.get('action'); digest=hashlib.sha256(dump(request).encode()).hexdigest()
        with self.db(write=True) as c:
            self._check_client_operation(op)
            receipt=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,op)).fetchone()
            if receipt:
                if receipt['digest']!=digest: raise Conflict('operation ID reused with different input')
                return json.loads(receipt['result'])
            values=request.get('values',{})
            if not isinstance(values,dict): raise ValueError('values')
            allowed={'kind','title','body','tags','provenance','links','schema','collection_id','fields','sections','children','layout','group_by','filters','sort_by','descending','template_values','template_source'}
            if set(values)-allowed: raise ValueError('immutable or unsupported field')
            old=None
            if action=='create':
                obj={'id':str(uuid.uuid4()),'created_at':now(),'revision':0,'archived':False,'attachments':[],'tags':[],'links':[],'body':'',**values}
            elif action in {'update','archive','restore'}:
                obj=self._get(c,request.get('id'),profile)
                old=json.loads(dump(obj))
                if type(request.get('expected_revision')) is not int or request.get('expected_revision')!=obj['revision']: raise Conflict('stale revision')
                if set(values)&{'kind','collection_id'}: raise ValueError('immutable record identity')
                if 'schema' in values: self._schema(values['schema'])
                if obj['kind']=='collection' and 'schema' in values and values['schema']!=obj['schema']:
                    for row in c.execute("SELECT body FROM objects WHERE profile=? AND kind='record'",(profile,)):
                        child=json.loads(row[0])
                        if child['collection_id']==obj['id']: self._fields(values['schema'],child.get('fields',{}))
                    for row in c.execute("SELECT body FROM objects WHERE profile=? AND kind='view'",(profile,)):
                        view=json.loads(row[0])
                        if view['collection_id']!=obj['id']: continue
                        candidate=values['schema']
                        if view['layout']=='board' and (view.get('group_by') not in candidate or candidate[view['group_by']]['type']!='select'): raise ValueError('schema invalidates saved board')
                        if set(view.get('filters',{}))-set(candidate) or (view.get('sort_by') not in (None,'title','updated_at') and view['sort_by'] not in candidate): raise ValueError('schema invalidates saved view')
                        for key,val in view.get('filters',{}).items(): self._fields({key:{**candidate[key],'required':False}},{key:val})
                obj.update(values)
                if action in {'archive','restore'}: obj['archived']=action=='archive'
            else: raise ValueError('action')
            self._validate(c,obj,profile,actor,old)
            obj.update(revision=obj['revision']+1,updated_at=now(),actor=actor)
            self._commit(c,obj,profile,actor,op,digest)
            return obj
    def _commit(self,c,obj,profile,actor,op,digest):
        self._check_client_operation(op)
        payload=dump(obj)
        c.execute('INSERT OR REPLACE INTO objects VALUES(?,?,?,?,?)',(obj['id'],profile,obj['kind'],obj['revision'],payload))
        c.execute('INSERT INTO revisions VALUES(?,?,?)',(obj['id'],obj['revision'],payload))
        c.execute('INSERT INTO receipts VALUES(?,?,?,?)',(profile,op,digest,payload))
        c.execute('INSERT INTO events(profile,operation_id,target_id,revision,actor,time) VALUES(?,?,?,?,?,?)',(profile,op,obj['id'],obj['revision'],actor,now()))
    def search(self,query,*,profile,actor,offset=0,limit=50,collection_id=None):
        self._identity(profile,actor)
        if not isinstance(query,str) or len(query)>1000: raise ValueError('query')
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100: raise ValueError('pagination')
        # Direct authoritative read: no asynchronous derivative to become stale.
        with self.db() as c:
            found=[]
            for row in c.execute('SELECT body FROM objects WHERE profile=? ORDER BY id',(profile,)):
                o=json.loads(row[0]); hay=json.dumps({k:o.get(k) for k in ('title','body','tags','fields','sections')},ensure_ascii=False,sort_keys=True,allow_nan=False).casefold()
                if not o['archived'] and (collection_id is None or o.get('collection_id')==collection_id) and query.casefold() in hay: found.append(o)
            return {'items':found[offset:offset+limit],'total':len(found),'index_state':'authoritative_current','offset':offset}
    def view(self,id,*,profile,actor,offset=0,limit=50):
        self._identity(profile,actor)
        if type(offset) is not int or offset<0 or type(limit) is not int or not 1<=limit<=100: raise ValueError('pagination')
        with self.db() as c:
            v=self._get(c,id,profile)
            if v['kind']!='view': raise ValueError('saved view required')
            items=[json.loads(r[0]) for r in c.execute("SELECT body FROM objects WHERE profile=? AND kind='record'",(profile,))]
            items=[o for o in items if o['collection_id']==v['collection_id'] and not o['archived'] and all(o.get('fields',{}).get(k)==val for k,val in v.get('filters',{}).items())]
            key=v.get('sort_by','title')
            def sortkey(o):
                value=o.get(key,o.get('fields',{}).get(key))
                return (value is None, value if isinstance(value,(int,float,str)) else dump(value))
            items.sort(key=sortkey,reverse=bool(v.get('descending')))
            page=items[offset:offset+limit]; groups={}
            if v['layout']=='board':
                for o in page: groups.setdefault(str(o.get('fields',{}).get(v['group_by'],'Unassigned')),[]).append(o)
            return {'view':v,'items':page,'groups':groups,'total':len(items),'offset':offset}
    def backlinks(self,target,*,profile,actor):
        ref(target); self._identity(profile,actor)
        with self.db() as c:
            found=[]
            for row in c.execute('SELECT body FROM objects WHERE profile=?',(profile,)):
                o=json.loads(row[0]); links=o.get('links',[])+[v for v in o.get('fields',{}).values() if isinstance(v,dict) and 'namespace' in v]+o.get('children',[])
                if any(l['namespace']==target['namespace'] and l['account_id']==target['account_id'] and l['id']==target['id'] for l in links): found.append(o)
            return found
    def resolve(self,reference,*,profile,actor):
        ref(reference); self._identity(profile,actor)
        if reference['namespace']=='collection_record' and reference['account_id']!=profile: raise Denied('foreign collection account')
        if reference['namespace']=='collection_record': return self.get(reference['id'],profile=profile,actor=actor,revision=reference['revision'])
        if self.resolver is None: return {'reference':reference,'state':'unresolved_external_authority'}
        return self.resolver(reference,profile=profile,actor=actor)
    def receipt(self,operation_id,*,profile,actor):
        self._identity(profile,actor);uid(operation_id)
        with self.db() as c:
            row=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,operation_id)).fetchone()
            return {'state':'committed','operation_id':operation_id,'digest':row['digest'],'result':json.loads(row['result'])} if row else {'state':'not_found','operation_id':operation_id,'resend':False}
    def events(self,after=0,*,profile,actor,limit=100):
        self._identity(profile,actor)
        if type(after) is not int or after<0 or type(limit) is not int or not 1<=limit<=100: raise ValueError('cursor')
        with self.db() as c: return [dict(r) for r in c.execute('SELECT * FROM events WHERE profile=? AND seq>? ORDER BY seq LIMIT ?',(profile,after,limit))]
    def attach(self,id,data,*,filename,expected_revision,operation_id,profile,actor):
        self._identity(profile,actor); uid(operation_id)
        if not isinstance(data,bytes) or not 0<len(data)<=8*1024*1024: raise ValueError('attachment size')
        if not isinstance(filename,str) or Path(filename).name!=filename or len(filename)>160 or filename in {'.','..'}: raise ValueError('filename')
        sha=hashlib.sha256(data).hexdigest(); key=hashlib.sha256((profile+':'+sha).encode()).hexdigest()
        digest=hashlib.sha256(dump([id,sha,filename,expected_revision]).encode()).hexdigest()
        with self.db(write=True) as c:
            self._check_client_operation(operation_id)
            receipt=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,operation_id)).fetchone()
            if receipt:
                if receipt['digest']!=digest: raise Conflict('operation ID reused')
                return json.loads(receipt['result'])
            o=self._get(c,id,profile)
            if type(expected_revision) is not int or o['revision']!=expected_revision: raise Conflict('stale revision')
            if o['kind']!='record': raise ValueError('attachments belong to collection records')
            intent={'format':'biggy-attachment-intent-v1','profile':profile,'operation_id':operation_id,'digest':digest,'target_id':id,'expected_revision':expected_revision,'attachment_id':key,'sha256':sha,'filename':filename,'size':len(data),'actor':actor,'created_at':now()}
            self.intents.mkdir(mode=0o700,exist_ok=True)
            intent_path=self.intents/(hashlib.sha256((profile+':'+operation_id).encode()).hexdigest()+'.json')
            if intent_path.is_symlink(): raise ValueError('symlink intent refused')
            if intent_path.exists():
                previous=json.loads(intent_path.read_text())
                if previous['digest']!=digest: raise Conflict('attachment intent payload changed')
            else:
                fd,tmp=tempfile.mkstemp(dir=self.intents)
                with os.fdopen(fd,'w') as f: f.write(dump(intent));f.flush();os.fsync(f.fileno())
                os.replace(tmp,intent_path)
                directory=os.open(self.intents,os.O_RDONLY)
                try: os.fsync(directory)
                finally: os.close(directory)
            dest=self.files/key; created=False
            if dest.is_symlink(): raise ValueError('symlink attachment refused')
            if not dest.exists():
                fd,tmp=tempfile.mkstemp(dir=self.files)
                try:
                    with os.fdopen(fd,'wb') as f: f.write(data); f.flush(); os.fsync(f.fileno())
                    os.replace(tmp,dest); created=True
                finally:
                    if os.path.exists(tmp): os.unlink(tmp)
            elif hashlib.sha256(dest.read_bytes()).hexdigest()!=sha: raise ValueError('attachment integrity failure')
            o['attachments'].append({'id':key,'filename':filename,'sha256':sha,'size':len(data)})
            o.update(revision=o['revision']+1,updated_at=now(),actor=actor)
            try: self._commit(c,o,profile,actor,operation_id,digest)
            except BaseException: raise
            return o
    def attachment(self,id,attachment_id,*,profile,actor):
        o=self.get(id,profile=profile,actor=actor)
        a=next((a for a in o['attachments'] if a['id']==attachment_id),None)
        if not a: raise KeyError('attachment not found')
        path=self.files/a['id']
        if path.is_symlink() or not path.is_file(): raise ValueError('regular attachment required')
        data=path.read_bytes()
        if hashlib.sha256(data).hexdigest()!=a['sha256']: raise ValueError('attachment corruption')
        return a,data
    def _read_import_intent(self,path):
        if path.is_symlink() or not re.fullmatch(r'[a-f0-9]{64}\.json',path.name): raise ValueError('import intent path')
        item=json.loads(path.read_text())
        if not isinstance(item,dict) or set(item)!={'format','profile','operation_id','digest','actor','packet'} or item['format']!='biggy-portable-intent-v1': raise ValueError('import intent format')
        self._identity(item['profile'],item['actor']);uid(item['operation_id'])
        if path.stem!=hashlib.sha256((item['profile']+':'+item['operation_id']).encode()).hexdigest(): raise ValueError('import intent identity')
        packet=item['packet']
        if not isinstance(packet,dict) or packet.get('format')!='biggy-collections-v1' or packet.get('profile')!=item['profile'] or item['digest']!=hashlib.sha256(dump(packet).encode()).hexdigest(): raise ValueError('import intent packet digest')
        return item
    def import_intents(self,*,profile,actor):
        self._identity(profile,actor);results=[]
        if not self.imports.exists(): return results
        with self.db() as c:
            for path in sorted(self.imports.glob('*.json')):
                item=self._read_import_intent(path)
                if item['profile']!=profile: continue
                receipt=c.execute('SELECT digest FROM receipts WHERE profile=? AND operation_id=?',(profile,item['operation_id'])).fetchone()
                if receipt and receipt['digest']!=item['digest']: raise ValueError('import intent receipt mismatch')
                results.append({'operation_id':item['operation_id'],'digest':item['digest'],'state':'committed' if receipt else 'pending_reconciliation','object_ids':[o['id'] for o in item['packet']['objects']],'packet_retained':True,'resend':False})
        return results
    def _read_intent(self,path,c):
        if path.is_symlink() or not re.fullmatch(r'[a-f0-9]{64}\.json',path.name): raise ValueError('intent path')
        item=json.loads(path.read_text())
        required={'format','profile','operation_id','digest','target_id','expected_revision','attachment_id','sha256','filename','size','actor','created_at'}
        if not isinstance(item,dict) or set(item)!=required or item['format']!='biggy-attachment-intent-v1': raise ValueError('unsupported attachment intent')
        self._identity(item['profile'],item['actor']);uid(item['operation_id']);uid(item['target_id'])
        if path.stem!=hashlib.sha256((item['profile']+':'+item['operation_id']).encode()).hexdigest(): raise ValueError('intent identity')
        if not re.fullmatch('[a-f0-9]{64}',item['sha256']) or item['attachment_id']!=hashlib.sha256((item['profile']+':'+item['sha256']).encode()).hexdigest(): raise ValueError('intent attachment identity')
        if item['digest']!=hashlib.sha256(dump([item['target_id'],item['sha256'],item['filename'],item['expected_revision']]).encode()).hexdigest(): raise ValueError('intent payload digest')
        self._get(c,item['target_id'],item['profile'],item['expected_revision'])
        return item
    def attachment_intents(self,*,profile,actor):
        self._identity(profile,actor);results=[]
        if not self.intents.exists(): return results
        with self.db() as c:
            for path in sorted(self.intents.glob('*.json')):
                if path.is_symlink(): raise ValueError('symlink intent refused')
                item=self._read_intent(path,c)
                if item.get('profile')!=profile: continue
                receipt=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,item['operation_id'])).fetchone()
                blob=self.files/item['attachment_id']
                available=blob.is_file() and not blob.is_symlink() and hashlib.sha256(blob.read_bytes()).hexdigest()==item['sha256']
                if receipt and receipt['digest']!=item['digest']: raise ValueError('intent receipt mismatch')
                item={**item,'state':'committed' if receipt else 'pending_reconciliation','bytes_available':available,'resend':False}
                if receipt: item['result']=json.loads(receipt['result'])
                results.append(item)
        return results
    def backup(self,destination):
        """Coordinator-only snapshot, never exposed as a payload path on HTTP."""
        dest=Path(destination)
        if dest.exists(): raise ValueError('backup destination must be new')
        dest.mkdir(parents=True,mode=0o700); (dest/'files').mkdir(mode=0o700); (dest/'intents').mkdir(mode=0o700); (dest/'imports').mkdir(mode=0o700); (dest/'promotions').mkdir(mode=0o700); (dest/'requests').mkdir(mode=0o700)
        try:
            # A single write lock prevents attachment mutation while DB/files are captured.
            with self.db(write=True) as c:
                target=sqlite3.connect(dest/'records.sqlite')
                reader=sqlite3.connect(self.root/'records.sqlite')
                try: reader.backup(target)
                finally: reader.close(); target.close()
                manifest={}
                for row in c.execute('SELECT body FROM revisions'):
                    for a in json.loads(row[0]).get('attachments',[]):
                        source=self.files/a['id']
                        if source.is_symlink() or not source.is_file(): raise ValueError('regular attachment required')
                        blob=source.read_bytes()
                        if hashlib.sha256(blob).hexdigest()!=a['sha256']: raise ValueError('attachment corruption')
                        shutil.copyfile(source,dest/'files'/a['id']); os.chmod(dest/'files'/a['id'],0o600); manifest[a['id']]=a['sha256']
                if self.intents.exists():
                    for intent_path in self.intents.glob('*.json'):
                        item=self._read_intent(intent_path,c)
                        key='intent.'+intent_path.stem
                        shutil.copyfile(intent_path,dest/'intents'/intent_path.name);os.chmod(dest/'intents'/intent_path.name,0o600)
                        manifest[key]=hashlib.sha256(intent_path.read_bytes()).hexdigest()
                        blob=self.files/item['attachment_id']
                        if blob.exists():
                            if blob.is_symlink() or hashlib.sha256(blob.read_bytes()).hexdigest()!=item['sha256']: raise ValueError('intent attachment corruption')
                            shutil.copyfile(blob,dest/'files'/item['attachment_id']);os.chmod(dest/'files'/item['attachment_id'],0o600)
                            manifest[item['attachment_id']]=item['sha256']
                if self.imports.exists():
                    for import_path in self.imports.glob('*.json'):
                        self._read_import_intent(import_path)
                        shutil.copyfile(import_path,dest/'imports'/import_path.name);os.chmod(dest/'imports'/import_path.name,0o600)
                        manifest['import.'+import_path.stem]=hashlib.sha256(import_path.read_bytes()).hexdigest()
                if self.promotions.exists():
                    for promotion_path in self.promotions.glob('*.json'):
                        self._read_promotion_intent(promotion_path,c)
                        shutil.copyfile(promotion_path,dest/'promotions'/promotion_path.name);os.chmod(dest/'promotions'/promotion_path.name,0o600)
                        manifest['promotion.'+promotion_path.stem]=hashlib.sha256(promotion_path.read_bytes()).hexdigest()
                if self.requests.exists():
                    for request_path in self.requests.glob('*.json'):
                        self.read_client_request(request_path)
                        shutil.copyfile(request_path,dest/'requests'/request_path.name);os.chmod(dest/'requests'/request_path.name,0o600)
                        manifest['request.'+request_path.stem]=hashlib.sha256(request_path.read_bytes()).hexdigest()
                os.chmod(dest/'records.sqlite',0o600)
                manifest['records.sqlite']=hashlib.sha256((dest/'records.sqlite').read_bytes()).hexdigest()
                (dest/'manifest.json').write_text(dump(manifest))
            return manifest
        except BaseException: shutil.rmtree(dest); raise
    @classmethod
    def restore_backup(cls,source,destination,*,owner_binding):
        src=Path(source); dest=Path(destination)
        if dest.exists(): raise ValueError('restore destination must be new')
        if src.is_symlink() or (src/'manifest.json').is_symlink(): raise ValueError('symlink backup refused')
        cls(src,owner_binding=owner_binding)._verify()
        manifest=json.loads((src/'manifest.json').read_text())
        for key,sha in manifest.items():
            if key!='records.sqlite' and not re.fullmatch(r'(?:(?:intent|import|promotion|request)\.)?[a-f0-9]{64}',key): raise ValueError('backup manifest identity')
            p=src/key if key=='records.sqlite' else src/'intents'/(key[7:]+'.json') if key.startswith('intent.') else src/'imports'/(key[7:]+'.json') if key.startswith('import.') else src/'promotions'/(key[10:]+'.json') if key.startswith('promotion.') else src/'requests'/(key[8:]+'.json') if key.startswith('request.') else src/'files'/key
            if p.is_symlink() or hashlib.sha256(p.read_bytes()).hexdigest()!=sha: raise ValueError('backup hash mismatch')
        if 'records.sqlite' not in manifest: raise ValueError('database missing')
        db=sqlite3.connect(src/'records.sqlite')
        try:
            if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok': raise ValueError('database corruption')
            for row in db.execute('SELECT body FROM revisions'):
                for a in json.loads(row[0]).get('attachments',[]):
                    if manifest.get(a['id'])!=a['sha256']: raise ValueError('unmanifested attachment')
            db.row_factory=sqlite3.Row
            validator=cls(src,owner_binding=owner_binding)
            for key in manifest:
                if key.startswith('import.'): validator._read_import_intent(src/'imports'/(key[7:]+'.json'))
                if key.startswith('promotion.'): validator._read_promotion_intent(src/'promotions'/(key[10:]+'.json'),db)
                if key.startswith('request.'): validator.read_client_request(src/'requests'/(key[8:]+'.json'))
                if key.startswith('intent.'):
                    item=validator._read_intent(src/'intents'/(key[7:]+'.json'),db)
                    if item['attachment_id'] in manifest and manifest[item['attachment_id']]!=item['sha256']: raise ValueError('intent attachment manifest mismatch')
        finally: db.close()
        stage=Path(tempfile.mkdtemp(prefix='records-restore-',dir=dest.parent))
        try:
            (stage/'files').mkdir(mode=0o700); (stage/'intents').mkdir(mode=0o700); (stage/'imports').mkdir(mode=0o700); (stage/'promotions').mkdir(mode=0o700); (stage/'requests').mkdir(mode=0o700); shutil.copyfile(src/'records.sqlite',stage/'records.sqlite')
            for key in manifest:
                if key.startswith('intent.'): shutil.copyfile(src/'intents'/(key[7:]+'.json'),stage/'intents'/(key[7:]+'.json'))
                elif key.startswith('import.'): shutil.copyfile(src/'imports'/(key[7:]+'.json'),stage/'imports'/(key[7:]+'.json'))
                elif key.startswith('promotion.'): shutil.copyfile(src/'promotions'/(key[10:]+'.json'),stage/'promotions'/(key[10:]+'.json'))
                elif key.startswith('request.'): shutil.copyfile(src/'requests'/(key[8:]+'.json'),stage/'requests'/(key[8:]+'.json'))
                elif key!='records.sqlite': shutil.copyfile(src/'files'/key,stage/'files'/key)
            os.chmod(stage/'records.sqlite',0o600)
            for folder in ('files','intents','imports','promotions','requests'):
                for file in (stage/folder).iterdir(): os.chmod(file,0o600)
            os.replace(stage,dest)
        except BaseException: shutil.rmtree(stage); raise
        return cls(dest,owner_binding=owner_binding)
    def export_packet(self,*,profile,actor):
        self._identity(profile,actor)
        with self.db() as c:
            objects=[json.loads(r[0]) for r in c.execute('SELECT body FROM objects WHERE profile=? ORDER BY id',(profile,))]
            if len(objects)>100: raise ValueError('portable POC export limit: 100 objects')
            revisions=[]; attachments={}
            for obj in objects:
                for row in c.execute('SELECT body FROM revisions WHERE id=? ORDER BY revision',(obj['id'],)):
                    old=json.loads(row[0]);revisions.append(old)
                    for a in old.get('attachments',[]):
                        path=self.files/a['id']
                        if path.is_symlink(): raise ValueError('regular attachment required')
                        blob=path.read_bytes()
                        if hashlib.sha256(blob).hexdigest()!=a['sha256']: raise ValueError('attachment corruption')
                        import base64
                        attachments[a['id']]={'sha256':a['sha256'],'data_base64':base64.b64encode(blob).decode()}
            packet={'format':'biggy-collections-v1','profile':profile,'objects':objects,'revisions':revisions,'attachments':attachments}
            if len(dump(packet).encode())>12*1024*1024: raise ValueError('portable POC packet limit: 12 MiB')
            return packet
    def import_packet(self,packet,*,operation_id,profile,actor):
        self._identity(profile,actor);uid(operation_id)
        if not isinstance(packet,dict) or set(packet)!={'format','profile','objects','revisions','attachments'} or packet['format']!='biggy-collections-v1' or packet['profile']!=profile: raise ValueError('unsupported portable packet or foreign profile')
        if len(dump(packet).encode())>12*1024*1024 or not isinstance(packet['objects'],list) or len(packet['objects'])>100: raise ValueError('packet limit')
        if not isinstance(packet['revisions'],list) or not isinstance(packet['attachments'],dict): raise ValueError('packet structure')
        digest=hashlib.sha256(dump(packet).encode()).hexdigest();created=[]
        with self.db(write=True) as c:
            self._check_client_operation(operation_id)
            receipt=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,operation_id)).fetchone()
            if receipt:
                if receipt['digest']!=digest: raise Conflict('operation ID reused')
                return json.loads(receipt['result'])
            ids=set(); histories={};allowed={'id','kind','title','body','tags','provenance','links','schema','collection_id','fields','sections','children','layout','group_by','filters','sort_by','descending','created_at','updated_at','revision','archived','actor','attachments','template_values','template_source','collection_revision','workflow_state','promotion'}
            for o in packet['objects']:
                if not isinstance(o,dict) or set(o)-allowed or not isinstance(o.get('revision'),int) or o['revision']<1: raise ValueError('unsupported portable object')
                id=uid(o.get('id'))
                if id in ids or c.execute('SELECT 1 FROM objects WHERE id=?',(id,)).fetchone(): raise Conflict('portable identity collision')
                ids.add(id)
                if not isinstance(o.get('attachments'),list) or not isinstance(o.get('archived'),bool): raise ValueError('portable object metadata')
                c.execute('INSERT INTO objects VALUES(?,?,?,?,?)',(id,profile,o.get('kind'),o['revision'],dump(o)))
            for o in packet['revisions']:
                if not isinstance(o,dict) or set(o)-allowed or o.get('id') not in ids or not isinstance(o.get('revision'),int) or o['revision']<1: raise ValueError('unsupported portable revision')
                histories.setdefault(o['id'],[]).append(o['revision'])
                c.execute('INSERT INTO revisions VALUES(?,?,?)',(o['id'],o['revision'],dump(o)))
            wanted={}
            for o in packet['revisions']:
                for a in o.get('attachments',[]):
                    if not isinstance(a,dict) or set(a)!={'id','sha256','filename','size'} or not re.fullmatch('[a-f0-9]{64}',a.get('id','')) or not re.fullmatch('[a-f0-9]{64}',a.get('sha256','')): raise ValueError('attachment metadata')
                    expected=hashlib.sha256((profile+':'+a['sha256']).encode()).hexdigest()
                    if a['id']!=expected or Path(a['filename']).name!=a['filename']: raise ValueError('attachment identity')
                    wanted[a['id']]=a
            if set(packet['attachments'])!=set(wanted): raise ValueError('attachment packet coverage')
            blobs={}
            import base64
            for key,a in wanted.items():
                entry=packet['attachments'][key]
                if not isinstance(entry,dict) or set(entry)!={'sha256','data_base64'}: raise ValueError('unsupported attachment content')
                blob=base64.b64decode(entry['data_base64'],validate=True)
                if len(blob)!=a['size'] or len(blob)>8*1024*1024 or hashlib.sha256(blob).hexdigest()!=a['sha256'] or entry['sha256']!=a['sha256']: raise ValueError('attachment hash mismatch')
                blobs[key]=blob
            for o in packet['objects']:
                if sorted(histories.get(o['id'],[]))!=list(range(1,o['revision']+1)): raise ValueError('revision coverage')
                if self._get(c,o['id'],profile,o['revision'])!=o: raise ValueError('latest revision mismatch')
                self._validate(c,o,profile,actor,historical=True)
            for historic in packet['revisions']:
                self._validate(c,historic,profile,actor,historical=True)
            self.imports.mkdir(mode=0o700,exist_ok=True)
            intent_path=self.imports/(hashlib.sha256((profile+':'+operation_id).encode()).hexdigest()+'.json')
            intent={'format':'biggy-portable-intent-v1','profile':profile,'operation_id':operation_id,'digest':digest,'actor':actor,'packet':packet}
            if intent_path.is_symlink(): raise ValueError('symlink import intent refused')
            if intent_path.exists():
                if self._read_import_intent(intent_path)['digest']!=digest: raise Conflict('import intent payload changed')
            else:
                fd,tmp=tempfile.mkstemp(dir=self.imports)
                with os.fdopen(fd,'w') as f: f.write(dump(intent));f.flush();os.fsync(f.fileno())
                os.replace(tmp,intent_path)
                directory=os.open(self.imports,os.O_RDONLY)
                try: os.fsync(directory)
                finally: os.close(directory)
            try:
                for key,blob in blobs.items():
                    dest=self.files/key
                    if dest.is_symlink(): raise ValueError('symlink attachment refused')
                    if dest.exists():
                        if dest.read_bytes()!=blob: raise ValueError('existing attachment corruption')
                    else:
                        fd,tmp=tempfile.mkstemp(dir=self.files)
                        with os.fdopen(fd,'wb') as f: f.write(blob);f.flush();os.fsync(f.fileno())
                        os.replace(tmp,dest);created.append(dest)
                result={'imported_ids':sorted(ids),'format':packet['format'],'source_profile':profile}
                c.execute('INSERT INTO receipts VALUES(?,?,?,?)',(profile,operation_id,digest,dump(result)))
                c.execute('INSERT INTO events(profile,operation_id,target_id,revision,actor,time) VALUES(?,?,?,?,?,?)',(profile,operation_id,'portable-import',1,actor,now()))
            except BaseException: raise
            return result
    def save_template(self,source_id,*,expected_revision,title,operation_id,profile,actor):
        source=self.get(source_id,profile=profile,actor=actor,revision=expected_revision)
        if source['revision']!=expected_revision: raise Conflict('stale template source')
        if source['kind'] not in {'collection','record'}: raise ValueError('collection or page source required')
        keys={'kind','title','body','tags','schema','fields','sections','children','links'}
        values={k:v for k,v in source.items() if k in keys}
        return self.mutate({'operation_id':operation_id,'action':'create','values':{'kind':'template','title':title,'provenance':'pa_proposal' if actor=='pa' else 'owner_statement','template_values':values,'template_source':{'id':source['id'],'revision':source['revision'],'account_id':profile}}},profile=profile,actor=actor)
    def populate_template(self,template_id,*,expected_revision,title,operation_id,profile,actor,collection_id=None):
        try: template=self.get(template_id,profile=profile,actor=actor,revision=expected_revision)
        except KeyError: raise Conflict('template revision unavailable')
        if template['kind']!='template' or template['revision']!=expected_revision: raise Conflict('stale or invalid template')
        values={**template['template_values'],'title':title,'provenance':'pa_proposal' if actor=='pa' else 'owner_statement','template_source':{'id':template['id'],'revision':template['revision'],'account_id':profile}}
        if values['kind']=='record': values['collection_id']=collection_id
        return self.mutate({'operation_id':operation_id,'action':'create','values':values},profile=profile,actor=actor)
    def workflow(self,id,*,state,expected_revision,operation_id,profile,actor,target_namespace='workspace_task',title=None):
        """Original compatibility POC; does not claim to be missing historic Scratchboard."""
        self._identity(profile,actor);uid(operation_id)
        if type(expected_revision) is not int or expected_revision<1: raise ValueError('positive source revision required')
        if state not in {'Discuss','Explore','Park','Promote'}: raise ValueError('workflow state')
        request={'id':id,'state':state,'expected_revision':expected_revision,'operation_id':operation_id,'target_namespace':target_namespace,'title':title}
        digest=hashlib.sha256(dump(request).encode()).hexdigest()
        with self.db() as c:
            self._check_client_operation(operation_id)
            prior=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,operation_id)).fetchone()
            if prior:
                if prior['digest']!=digest: raise Conflict('workflow operation payload changed')
                return json.loads(prior['result'])
            source=self._get(c,id,profile)
            if source['kind']!='record': raise ValueError('workflow requires collection record')
            if source['revision']!=expected_revision: raise Conflict('stale workflow source revision')
        target=None;envelope=None
        if state=='Promote':
            if self.promoter is None or self.promotion_receipt is None: raise Denied('canonical promotion authority unavailable')
            if target_namespace not in {'workspace_task','workspace_project'}: raise ValueError('promotion target authority')
            target_account=self.promotion_account() if callable(self.promotion_account) else self.promotion_account
            if not isinstance(target_account,str) or not target_account: raise Denied('canonical Workspace account unavailable')
            source_ref={'namespace':'collection_record','account_id':profile,'id':id,'revision':expected_revision}
            envelope={'operation_id':operation_id,'namespace':target_namespace,'action':'create','target_id':None,'expected_revision':None,'values':{('title' if target_namespace=='workspace_task' else 'name'):title or source['title'],'notes':'Source reference (data only): '+dump(source_ref)}}
            if self.require_authority_binding:envelope['authority_binding']=target_account
            payload_hash=hashlib.sha256(json.dumps(envelope,sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode()).hexdigest()
            self.promotions.mkdir(mode=0o700,exist_ok=True)
            intent_path=self.promotions/(hashlib.sha256((profile+':'+operation_id).encode()).hexdigest()+'.json')
            intent={'format':'biggy-promotion-intent-v1','profile':profile,'actor':actor,'operation_id':operation_id,'source_ref':source_ref,'source_digest':digest,'payload_hash':payload_hash,'envelope':envelope,'request':request,'target_account':target_account}
            # Hold local lock through admission so duplicate calls never dispatch twice.
            with self.db(write=True) as c:
                self._check_client_operation(operation_id)
                if intent_path.is_symlink(): raise ValueError('symlink promotion intent refused')
                existing=intent_path.exists()
                if existing:
                    old=self._read_promotion_intent(intent_path,c)
                    if old['source_digest']!=digest or old['payload_hash']!=payload_hash or old['target_account']!=target_account: raise Conflict('promotion intent payload changed')
                else:
                    current=self._get(c,id,profile)
                    if current['revision']!=expected_revision: raise Conflict('stale workflow admission')
                    fd,tmp=tempfile.mkstemp(dir=self.promotions)
                    with os.fdopen(fd,'w') as f: f.write(dump(intent));f.flush();os.fsync(f.fileno())
                    os.replace(tmp,intent_path)
                    directory=os.open(self.promotions,os.O_RDONLY)
                    try: os.fsync(directory)
                    finally: os.close(directory)
            if existing:
                receipt_args={'namespace':target_namespace,'payload_hash':payload_hash,'profile':profile,'actor':actor}
                if self.require_authority_binding:receipt_args['authority_binding']=target_account
                result=self.promotion_receipt(operation_id,**receipt_args)
            else: result=self.promoter(envelope,profile=profile,actor=actor)
            if not isinstance(result,dict) or result.get('state')!='committed': return {'state':'pending_reconciliation','operation_id':operation_id,'resend':False,'source_ref':source_ref}
            if result.get('operation_id')!=operation_id or result.get('payload_hash')!=payload_hash or result.get('binding')!=target_account: raise Denied('promotion receipt identity mismatch')
            raw=result.get('ref',{});revision=raw.get('revision')
            if revision is None and isinstance(raw.get('observed_revision'),str) and raw['observed_revision'].startswith('revision:'): revision=int(raw['observed_revision'][9:])
            target={'namespace':raw.get('namespace'),'account_id':raw.get('account_id'),'id':raw.get('id'),'revision':revision}
            ref(target)
            if target['namespace']!=target_namespace or target['account_id']!=target_account: raise Denied('foreign promotion target')
        with self.db(write=True) as c:
            self._check_client_operation(operation_id)
            prior=c.execute('SELECT digest,result FROM receipts WHERE profile=? AND operation_id=?',(profile,operation_id)).fetchone()
            if prior:
                if prior['digest']!=digest: raise Conflict('workflow operation payload changed')
                return json.loads(prior['result'])
            current=self._get(c,id,profile)
            if current['revision']!=expected_revision: raise Conflict('source changed; target receipt retained in promotion intent')
            old=json.loads(dump(current));current['workflow_state']=state
            if target is not None:
                if target not in current['links']: current['links'].append(target)
                current['promotion']={'operation_id':operation_id,'source_revision':expected_revision,'target':target,'payload_hash':payload_hash}
            self._validate(c,current,profile,actor,old)
            current.update(revision=current['revision']+1,updated_at=now(),actor=actor)
            self._commit(c,current,profile,actor,operation_id,digest)
            return current
    def _read_promotion_intent(self,path,c):
        if path.is_symlink() or not re.fullmatch(r'[a-f0-9]{64}\.json',path.name): raise ValueError('promotion intent path')
        item=json.loads(path.read_text())
        if not isinstance(item,dict) or set(item)!={'format','profile','actor','operation_id','source_ref','source_digest','payload_hash','envelope','request','target_account'} or item['format']!='biggy-promotion-intent-v1': raise ValueError('promotion intent format')
        self._identity(item['profile'],item['actor']);uid(item['operation_id']);ref(item['source_ref'])
        if not isinstance(item['target_account'],str) or not item['target_account']: raise ValueError('promotion canonical account')
        if item['source_ref']['namespace']!='collection_record' or item['source_ref']['account_id']!=item['profile']: raise ValueError('promotion source identity')
        if path.stem!=hashlib.sha256((item['profile']+':'+item['operation_id']).encode()).hexdigest(): raise ValueError('promotion intent identity')
        if item['envelope'].get('operation_id')!=item['operation_id'] or item['payload_hash']!=hashlib.sha256(json.dumps(item['envelope'],sort_keys=True,separators=(',',':'),allow_nan=False,ensure_ascii=False).encode()).hexdigest(): raise ValueError('promotion payload hash')
        if item['source_digest']!=hashlib.sha256(dump(item['request']).encode()).hexdigest(): raise ValueError('promotion request digest')
        self._get(c,item['source_ref']['id'],item['profile'],item['source_ref']['revision'])
        return item
    def promotion_intents(self,*,profile,actor):
        self._identity(profile,actor);results=[]
        if not self.promotions.exists(): return results
        with self.db() as c:
            for path in sorted(self.promotions.glob('*.json')):
                item=self._read_promotion_intent(path,c)
                if item['profile']!=profile: continue
                receipt=c.execute('SELECT digest FROM receipts WHERE profile=? AND operation_id=?',(profile,item['operation_id'])).fetchone()
                if receipt and receipt['digest']!=item['source_digest']: raise ValueError('promotion source receipt mismatch')
                results.append({**item,'state':'committed' if receipt else 'pending_reconciliation','resend':False})
        return results

    def reconcile_promotion(self,operation_id,*,profile,actor):
        self._identity(profile,actor);uid(operation_id)
        path=self.promotions/(hashlib.sha256((profile+':'+operation_id).encode()).hexdigest()+'.json')
        with self.db() as c: item=self._read_promotion_intent(path,c)
        client_path=self.client_request_path(operation_id)
        if client_path.exists():self.client_operation=self.read_client_request(client_path)
        return self.workflow(**item['request'],profile=profile,actor=actor)

    def _check_client_operation(self,operation_id):
        path=self.client_request_path(operation_id)
        if path.exists() or path.is_symlink():
            marker=self.read_client_request(path)
            if self.client_operation!=marker:raise Denied('Operation belongs to an original qualified owner request')
    def client_request_path(self,operation_id):
        uid(operation_id);return self.requests/(hashlib.sha256((self.owner_binding+':'+operation_id).encode()).hexdigest()+'.json')
    def read_client_request(self,path):
        path=Path(path)
        if path.is_symlink() or path.stat().st_mode&0o077 or path.stat().st_uid!=os.getuid():raise ValueError('Private client request marker required')
        item=json.loads(path.read_text())
        if not isinstance(item,dict) or set(item)!={'format','binding_id','operation_id','request_path','payload_hash'} or item['format']!='biggy.records.http-request.v1' or item['binding_id']!=self.owner_binding:raise ValueError('Client request identity unavailable')
        if path.name!=self.client_request_path(item['operation_id']).name or not re.fullmatch('[a-f0-9]{64}',item['payload_hash']) or not item['request_path'].startswith('/records/'):raise ValueError('Client request marker shape')
        return item
    def _existing_operation(self,operation_id):
        with self.db() as db:
            if db.execute('SELECT 1 FROM receipts WHERE profile=? AND operation_id=?',(self.owner_binding,operation_id)).fetchone():return True
        key=self.client_request_path(operation_id).name
        return any((folder/key).exists() or (folder/key).is_symlink() for folder in (self.intents,self.imports,self.promotions))
    def pin_client_request(self,path,body):
        operation=uid(body.get('operation_id'));digest=hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()).hexdigest()
        marker={'format':'biggy.records.http-request.v1','binding_id':self.owner_binding,'operation_id':operation,'request_path':path,'payload_hash':digest}
        target=self.client_request_path(operation)
        with self.db(write=True):
            self.requests.mkdir(mode=0o700,exist_ok=True)
            if target.exists() or target.is_symlink():
                if self.read_client_request(target)!=marker:raise Conflict('Operation already belongs to another original request')
                self.client_operation=marker;return marker
            if self._existing_operation(operation):raise Conflict('Operation already has a result or intent without this original request binding')
            fd,tmp=tempfile.mkstemp(dir=self.requests)
            with os.fdopen(fd,'w') as f:f.write(dump(marker));f.flush();os.fsync(f.fileno())
            os.replace(tmp,target);directory=os.open(self.requests,os.O_RDONLY)
            try:os.fsync(directory)
            finally:os.close(directory)
        self.client_operation=marker;return marker
