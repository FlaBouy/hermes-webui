"""Production task facade: existing upstream Workspace owner bridge + original Office DB.
No copied/local Workspace authority, credentials, listener, retry or substitute store.
"""
from __future__ import annotations
import contextlib,hashlib,json,re,sqlite3,uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode,parse_qs

def canonical(value):return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def digest(value):return hashlib.sha256(canonical(value).encode()).hexdigest()
class Unavailable(ValueError):pass
class Conflict(ValueError):pass

class WorkspaceRPC:
    def __init__(self,*,expected_binding=None,exchange=None):
        self.expected_binding=expected_binding;self.exchange=exchange or self._existing_exchange
    def _existing_exchange(self,method,path,body):
        from api import biggy_workspace_embed as embed
        origin=embed.load_upstream_origin()
        if not origin:raise Unavailable('Existing Workspace upstream is not configured')
        token=embed._owner_session_token() # Existing configured cookie path; never exposed.
        headers={'Cookie':'biggy_owner_session='+token,'Accept':'application/json','X-Biggy-Client':'api'}
        raw=b''
        if body is not None:headers['Content-Type']='application/json';raw=canonical(body).encode()
        request=embed._proxy_upstream_request(origin+path,method=method,headers=headers,body=raw)
        try:
            with embed._upstream_opener().open(request,timeout=30) as response:
                data=response.read(2*1024*1024+1);status=response.status
        except HTTPError as error:
            data=error.read(2*1024*1024+1);status=error.code
        if len(data)>2*1024*1024:raise Unavailable('Workspace response exceeds bound; outcome requires receipt reconciliation')
        try:value=json.loads(data)
        except (ValueError,UnicodeError):raise Unavailable('Workspace result unqualified; do not resend') from None
        if status not in {200,201}:
            if isinstance(value,dict) and value.get('state')=='rejected' and value.get('qualification')=='authoritative_no_effect_refusal':return value
            raise Unavailable('Workspace response unavailable or refused; no automatic resend')
        return value
    @property
    def binding(self):
        value=self.exchange('GET','/api/v1/shared/identity',None)
        binding=value.get('binding') if isinstance(value,dict) else None
        if not isinstance(binding,str) or not re.fullmatch('workspace:[a-f0-9]{32}',binding):raise Unavailable('Workspace authority identity is unqualified')
        if self.expected_binding is not None and binding!=self.expected_binding:raise Conflict('Workspace authority changed')
        return binding
    def catalog(self,*,limit=100,offset=0):
        value=self.exchange('GET','/api/v1/shared/catalog?'+urlencode({'limit':limit,'offset':offset}),None)
        if not isinstance(value,dict) or value.get('binding')!=self.binding:raise Unavailable('Workspace catalog authority changed')
        return value
    def mutate(self,request):
        if not isinstance(request,dict) or request.get('authority_binding')!=self.binding:raise Conflict('Exact observed Workspace authority binding required')
        value=self.exchange('POST','/api/v1/shared/action',request)
        if not isinstance(value,dict) or value.get('operation_id')!=request.get('operation_id') or value.get('payload_hash')!=digest(request) or value.get('binding')!=request['authority_binding']:
            raise Unavailable('Workspace mutation result unqualified; reconcile original operation, do not resend')
        return value
    def reconcile(self,operation_id,namespace,payload_hash,authority_binding):
        if authority_binding!=self.binding:raise Conflict('Original Workspace authority changed')
        return self.exchange('GET','/api/v1/shared/receipt/'+operation_id+'?'+urlencode({'namespace':namespace,'payload_hash':payload_hash,'authority_binding':authority_binding}),None)

OFFICE_DDL='''CREATE TABLE IF NOT EXISTS shared_office_authority(singleton INTEGER PRIMARY KEY CHECK(singleton=1),binding TEXT NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS shared_office_mutation_receipts(operation_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,result_json TEXT NOT NULL,created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);'''

def migrate_office(*,home=None):
    """Explicit root lifecycle operation; never invoked by constructors/reads."""
    from api import office_planner as office
    from api.profiles import get_active_hermes_home
    actual=get_active_hermes_home()
    if home is not None and Path(home).resolve()!=actual.resolve():raise Conflict('Original Office profile changed')
    planner,path,_=office._daily_context()
    if not path.exists():return {'state':'absent','migration_applied':False}
    with contextlib.closing(office._daily_read_connection(path)) as check:check.execute('SELECT count(*) FROM tasks').fetchone()
    before=office._daily_identity(path)
    with contextlib.closing(sqlite3.connect(path)) as conn:
        conn.executescript('BEGIN IMMEDIATE;'+OFFICE_DDL)
        try:
            conn.execute("INSERT OR IGNORE INTO shared_office_authority VALUES(1,?)",('office:'+uuid.uuid4().hex,))
            office._daily_bound(path,office._daily_context()[2],before);conn.commit()
        except Exception:conn.rollback();raise
    return {'state':'ready','migration_applied':True}

class OfficeAuthority:
    FIELDS={'title','notes','project','waiting_on','due','priority','status','recurrence','estimate','timezone','source','review_project_id'}
    def __init__(self,home):
        from api import office_planner as office
        from api.profiles import get_active_hermes_home
        if Path(home).resolve()!=get_active_hermes_home().resolve():raise Conflict('Office profile changed')
        self.home=Path(home);self.planner,self.path,self.profile_identity=office._daily_context();self.office=office
    @contextlib.contextmanager
    def connection(self,write=False):
        self.office._daily_bound(self.path,self.profile_identity,self.office._daily_identity(self.path))
        if not self.path.exists():raise Unavailable('Original Office authority is absent')
        identity=self.office._daily_identity(self.path)
        if write:
            conn=sqlite3.connect(self.path,timeout=10,isolation_level=None);conn.execute('BEGIN IMMEDIATE')
        else:conn=self.office._daily_read_connection(self.path)
        try:
            self.office._daily_bound(self.path,self.profile_identity,identity)
            yield conn
            self.office._daily_bound(self.path,self.profile_identity,identity)
            if write:conn.commit()
        except Exception:
            if write:conn.rollback()
            raise
        finally:conn.close()
    @property
    def binding(self):
        try:
            with self.connection() as conn:row=conn.execute('SELECT binding FROM shared_office_authority WHERE singleton=1').fetchone()
        except sqlite3.Error:raise Unavailable('Office compatibility migration has not been applied') from None
        if not row or not re.fullmatch('office:[a-f0-9]{32}',row[0]):raise Unavailable('Office authority identity unavailable')
        return row[0]
    def catalog(self,*,limit=100,offset=0):
        binding=self.binding
        with self.connection() as conn:
            rows=[json.loads(r[0]) for r in conn.execute('SELECT payload FROM tasks ORDER BY id LIMIT ? OFFSET ?',(limit,offset))]
            total=conn.execute('SELECT count(*) FROM tasks').fetchone()[0]
        return {'namespace':'office_planner_task','binding':binding,'rows':[{'ref':{'namespace':'office_planner_task','account_id':binding,'id':r['id'],'observed_revision':'revision:'+str(r['version'])},'record':r} for r in rows],'pagination':{'limit':limit,'offset':offset,'total':total,'next_offset':offset+limit if total>offset+limit else None}}
    def mutate(self,request):
        required={'operation_id','authority_binding','namespace','action','target_id','expected_revision','values'}
        if not isinstance(request,dict) or set(request)!=required or request['namespace']!='office_planner_task' or request['authority_binding']!=self.binding or str(uuid.UUID(request['operation_id']))!=request['operation_id']:raise Conflict('Exact original Office source/action identity required')
        action=request['action'];values=request['values']
        if action not in {'create','update','complete','reopen','archive','snooze','unsnooze'} or not isinstance(values,dict) or set(values)-(self.FIELDS if action in {'create','update'} else {'minutes'} if action=='snooze' else set()):raise ValueError('Unsupported Office command')
        if action=='create':
            if request['target_id'] is not None or request['expected_revision'] is not None:raise ValueError('Office create cannot choose original ID')
        elif not isinstance(request['target_id'],str) or type(request['expected_revision']) is not int or request['expected_revision']<1:raise ValueError('Original Office ID/version required')
        hashed=digest(request)
        with self.connection(write=True) as conn:
            prior=conn.execute('SELECT payload_hash,result_json FROM shared_office_mutation_receipts WHERE operation_id=?',(request['operation_id'],)).fetchone()
            if prior:
                if prior[0]!=hashed:raise Conflict('Operation identity already has different Office payload')
                return json.loads(prior[1])
            native={'action':action,'id':request['target_id'],'version':request['expected_revision']}
            if action=='update':
                old=conn.execute('SELECT payload FROM tasks WHERE id=?',(request['target_id'],)).fetchone()
                if not old:raise ValueError('Original Office task not found')
                native['task']={**json.loads(old[0]),**values} # Preserve recurrence/waiting/timezone/etc under original CAS.
            elif action=='create':native['task']=values
            elif action=='snooze':native['minutes']=values.get('minutes')
            row=self.planner._act_in_transaction(conn,native)['task']
            result={'state':'committed','binding':request['authority_binding'],'operation_id':request['operation_id'],'payload_hash':hashed,'actor':'owner-local-biggy-chat','record':row,'ref':{'namespace':'office_planner_task','account_id':request['authority_binding'],'id':row['id'],'observed_revision':'revision:'+str(row['version'])}}
            conn.execute('INSERT INTO shared_office_mutation_receipts(operation_id,payload_hash,result_json) VALUES(?,?,?)',(request['operation_id'],hashed,canonical(result)))
            return result
    def reconcile(self,operation_id,namespace,payload_hash,authority_binding):
        if namespace!='office_planner_task' or authority_binding!=self.binding:raise Conflict('Original Office authority changed')
        with self.connection() as conn:row=conn.execute('SELECT payload_hash,result_json FROM shared_office_mutation_receipts WHERE operation_id=?',(operation_id,)).fetchone()
        if row and row[0]!=payload_hash:return {'state':'identity_mismatch','resend':False,'operation_id':operation_id}
        return json.loads(row[1]) if row else {'state':'not_found','resend':False,'operation_id':operation_id}

class Facade:
    def __init__(self,home,*,workspace=None):self.home=Path(home);self.workspace=workspace or WorkspaceRPC();self.office=OfficeAuthority(home)
    @property
    def binding(self):return self.workspace.binding
    def catalog(self,*,limit=100,offset=0):
        if type(limit) is not int or not 1<=limit<=200 or type(offset) is not int or offset<0:raise ValueError('Invalid task pagination')
        result=self.workspace.catalog(limit=limit,offset=offset)
        try:result['office']={'snapshot':self.office.catalog(limit=limit,offset=offset)}
        except (Unavailable,ValueError,sqlite3.Error) as error:result['office']={'state':'unavailable','reason':str(error),'rows':[]}
        return result
    def mutate(self,request):
        if not isinstance(request,dict):raise ValueError('Task mutation object required')
        return (self.office if request.get('namespace')=='office_planner_task' else self.workspace).mutate(request)
    def reconcile(self,operation_id,namespace,payload_hash,authority_binding):return (self.office if namespace=='office_planner_task' else self.workspace).reconcile(operation_id,namespace,payload_hash,authority_binding)
    def dispatch(self,tool,args):
        if tool=='pa_workspace_catalog':return self.catalog(**args)
        if tool=='pa_workspace_mutate':return self.mutate(args)
        if tool=='pa_workspace_receipt':return self.reconcile(**args)
        raise ValueError('Unknown explicit Workspace tool')
