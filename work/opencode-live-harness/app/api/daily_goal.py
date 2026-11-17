"""Profile-local morning contribution metadata; never mutates task authorities."""
from __future__ import annotations
import hashlib,json,os,re,sqlite3,uuid
from contextlib import closing
from datetime import date,datetime,timezone
from pathlib import Path
from urllib.parse import quote

MAX_BYTES=128_000
class Conflict(ValueError): pass
def canonical(value): return json.dumps(value,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False)
def digest(value): return hashlib.sha256(canonical(value).encode()).hexdigest()
def valid_day(value):
    if not isinstance(value,str) or date.fromisoformat(value).isoformat()!=value: raise ValueError('Invalid Daily date')
    return value
def text(value,limit):
    if not isinstance(value,str) or len(value)>limit or any(ord(c)<32 and c not in '\n\t' for c in value): raise ValueError('Invalid contribution text')
    return value
def instant(value):
    parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
    if parsed.tzinfo is None: raise ValueError('Source clock requires timezone')
    return parsed

WORK_NAMESPACES={'hermes_kanban','worker_task','scheduled_job'}
WORK_DECISIONS={'keep_held','needs_work','reviewed'}
def work_ref(ref):
    if not isinstance(ref,dict) or set(ref)!={'namespace','account_id','id'} or ref['namespace'] not in WORK_NAMESPACES: raise ValueError('Exact production source identity required')
    for key in ref: text(ref[key],256)
    return ref

def work_source_version(task):
    return digest({key:task.get(key) for key in ['ref','title','status','held','revision','description']})

def work_requirements(value,tasks):
    if not isinstance(value,list) or len(value)>50: raise ValueError('Invalid work requirements')
    sources={canonical(t['ref']):t for t in tasks if t.get('synthetic') is False and t['status'] not in {'done','archived','cancelled'}};seen=set();out=[]
    for entry in value:
        if not isinstance(entry,dict) or set(entry)!={'ref','points'}: raise ValueError('Invalid requirement record')
        ref=work_ref(entry['ref']);key=canonical(ref)
        if key not in sources or key in seen: raise Conflict('Requirement source changed or duplicated')
        seen.add(key);points=entry['points']
        if not isinstance(points,list) or not 1<=len(points)<=8: raise ValueError('Bounded requirement points required')
        for point in points:
            if not isinstance(point,dict) or set(point)!={'stage','text'} or point['stage'] not in {'repair','verification','unbuilt','hold','decision'}: raise ValueError('Invalid requirement stage')
            text(point['text'],600)
        out.append({'ref':ref,'points':points})
    return out

class GoalStore:
    def __init__(self,home):
        self.home=Path(home).absolute()
        self.path=self.home/'webui-state/briefing/daily-goal.sqlite'
        self.binding='biggy:'+digest(str(self.home))[:32]
    def safe(self):
        from api.pa_planner_passive_cache import _safe_path
        _safe_path(self.path)
        if self.path.exists():
            info=self.path.stat()
            if not self.path.is_file() or info.st_uid!=os.getuid() or info.st_mode&0o077 or info.st_size>32*1024*1024: raise ValueError('Goal store is unqualified')
    def empty(self,day,identity='absent'):
        return {'schema':'biggy.daily.goal.v1','binding_id':self.binding,'store_identity':identity,'profile':'biggy','date':day,'revision':0,'owner_revision':0,'owner_text':'','generated':None,'display_text':'','owner_edit_present':False}
    def _read(self,db,day):
        identity=db.execute('SELECT identity FROM goal_config WHERE singleton=1').fetchone()[0]
        row=db.execute('SELECT payload FROM daily_goals WHERE day=?',(day,)).fetchone()
        value=json.loads(row[0]) if row else self.empty(day,identity)
        if value.get('binding_id')!=self.binding or value.get('store_identity')!=identity or value.get('date')!=day or value.get('profile')!='biggy': raise Conflict('Stored Goal profile/date identity changed')
        return value
    def read(self,day):
        valid_day(day);self.safe()
        if not self.path.exists(): return self.empty(day)
        with closing(sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=3)) as db:
            db.execute('PRAGMA query_only=ON');db.execute('BEGIN')
            return self._read(db,day)
    def receipt(self,operation,payload_hash):
        if not isinstance(operation,str) or str(uuid.UUID(operation))!=operation or not isinstance(payload_hash,str) or not re.fullmatch('[a-f0-9]{64}',payload_hash): raise ValueError('Exact Goal receipt identity required')
        self.safe()
        if not self.path.exists(): return {'state':'not_found','resend':False}
        with closing(sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=3)) as db:
            db.execute('PRAGMA query_only=ON')
            row=db.execute('SELECT payload_hash,receipt FROM goal_operations WHERE operation_id=?',(operation,)).fetchone()
        if row and row[0]!=payload_hash: raise Conflict('Operation identity has a different payload')
        return json.loads(row[1]) if row else {'state':'not_found','resend':False}
    def latest_work_requirements(self):
        self.safe()
        if not self.path.exists(): return []
        with closing(sqlite3.connect('file:'+quote(str(self.path))+'?mode=ro',uri=True,timeout=3)) as db:
            db.execute('PRAGMA query_only=ON')
            for raw, in db.execute('SELECT payload FROM daily_goals ORDER BY day DESC LIMIT 30'):
                record=json.loads(raw)
                if record.get('profile')!='biggy' or record.get('binding_id')!=self.binding: raise Conflict('Work requirement binding changed')
                value=(record.get('generated') or {}).get('coverage',{}).get('work_requirements')
                if value is not None: return value
        return []

    def write(self,request,*,generated=None):
        required={'operation_id','binding_id','store_identity','date','revision','owner_revision','action','text'}
        if not isinstance(request,dict) or set(request)-required-({'fleet_report','work_requirements'} if request.get('action')=='contribute' else {'source_reference','source_version','decision'} if request.get('action')=='work_decision' else set()) or required-set(request) or len(canonical(request).encode())>MAX_BYTES: raise ValueError('Invalid Goal request')
        if str(uuid.UUID(request['operation_id']))!=request['operation_id']: raise ValueError('Canonical operation UUID required')
        valid_day(request['date']);text(request['text'],8000)
        if request['binding_id']!=self.binding: raise Conflict('Goal profile changed')
        if request['action'] not in {'owner_edit','contribute','work_decision'} or any(type(request[k]) is not int or request[k]<0 for k in ['revision','owner_revision']): raise ValueError('Invalid Goal action/revision')
        if request['action'] in {'contribute','work_decision'}:
            if not isinstance(generated,dict) or set(generated)!={'observed_at','tasks','coverage'}: raise ValueError('Server source snapshot required')
            age=(datetime.now(timezone.utc)-instant(generated['observed_at'])).total_seconds()
            if not 0<=age<=3600: raise ValueError('Contribution source snapshot is stale or future')
            coverage=generated['coverage']
            if not isinstance(coverage,dict) or type(coverage.get('complete')) is not bool or not isinstance(coverage.get('gaps'),list) or any(not isinstance(g,str) or len(g)>120 for g in coverage['gaps']): raise ValueError('Invalid source coverage')
            if not isinstance(generated['tasks'],list) or len(generated['tasks'])>500 or len(canonical(generated).encode())>MAX_BYTES: raise ValueError('Contribution source limit reached')
            # Validate the server snapshot before a transaction; no client-supplied source rows.
            tracking_rows(generated['tasks'])
            generated={**generated,'tasks':[t for t in generated['tasks'] if t.get('synthetic') is False and t['status'] not in {'done','archived','cancelled'}]}
            if request['action']=='contribute' and 'work_requirements' in request:
                generated['coverage']={**generated['coverage'],'work_requirements':work_requirements(request['work_requirements'],generated['tasks'])}
            if request['action']=='work_decision':
                if set(request)!=required|{'source_reference','source_version','decision'}: raise ValueError('Exact owner decision required')
                ref=work_ref(request['source_reference']);text(request['text'],2000)
                source=next((t for t in generated['tasks'] if t['ref']==ref),None)
                if not source or request['source_version']!=work_source_version(source): raise Conflict('Work source changed; refresh before deciding')
                if request['decision'] not in WORK_DECISIONS: raise ValueError('Unsupported owner decision')
                if request['decision']=='keep_held' and not (source.get('held') is True or source['status'] in {'held','paused','blocked','waiting'}): raise Conflict('This source is not held; no hold was changed')

        hashed=digest(request);self.safe();self.path.parent.mkdir(parents=True,exist_ok=True)
        if not self.path.exists():
            try:
                fd=os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY|os.O_NOFOLLOW,0o600);os.close(fd)
            except FileExistsError: pass
        self.safe();identity_before=(self.path.stat().st_dev,self.path.stat().st_ino)
        with closing(sqlite3.connect(self.path,timeout=10)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS goal_config(singleton INTEGER PRIMARY KEY,identity TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS daily_goals(day TEXT PRIMARY KEY,payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS goal_operations(operation_id TEXT PRIMARY KEY,payload_hash TEXT NOT NULL,receipt TEXT NOT NULL)')
            db.execute('INSERT OR IGNORE INTO goal_config VALUES(1,?)',('goal:'+uuid.uuid4().hex,))
            prior=db.execute('SELECT payload_hash,receipt FROM goal_operations WHERE operation_id=?',(request['operation_id'],)).fetchone()
            if prior:
                if prior[0]!=hashed: raise Conflict('Operation identity has a different payload')
                return json.loads(prior[1])
            row=self._read(db,request['date'])
            initial=request['store_identity']=='absent' and row['revision']==0 and db.execute('SELECT count(*) FROM daily_goals').fetchone()[0]==0
            if request['store_identity']!=row['store_identity'] and not initial: raise Conflict('Goal store changed; refresh before saving')
            if request['revision']!=row['revision'] or request['owner_revision']!=row['owner_revision']: raise Conflict('Goal changed on another screen; refresh before saving')
            if request['action']=='owner_edit':
                row.update(owner_text=request['text'],owner_revision=row['owner_revision']+1,owner_edit_present=True)
            elif request['action']=='work_decision':
                decisions=dict(row.get('work_decisions') or {})
                decisions[digest(ref)]={'ref':ref,'source_version':request['source_version'],'decision':request['decision'],'note':request['text'],'at':datetime.now(timezone.utc).isoformat(),'author':'owner','source_state_unchanged':True}
                row['work_decisions']=decisions
            else:
                row['generated']={**generated,'text':request['text'],'content_hash':digest({'text':request['text'],**generated}),'author':'smedley','contributed_at':datetime.now(timezone.utc).isoformat()}
            row['revision']+=1;row['updated_at']=datetime.now(timezone.utc).isoformat()
            row['display_text']=row['owner_text'] if row['owner_edit_present'] else row['generated']['text'] if row['generated'] else ''
            receipt={'schema':'biggy.daily.goal.receipt.v1','state':'saved','operation_id':request['operation_id'],'payload_hash':hashed,'binding_id':self.binding,'record':row,'owner_conflict':request['action']=='contribute' and row['owner_edit_present']}
            db.execute('INSERT OR REPLACE INTO daily_goals VALUES(?,?)',(request['date'],canonical(row)))
            db.execute('INSERT INTO goal_operations VALUES(?,?,?)',(request['operation_id'],hashed,canonical(receipt)))
            self.safe()
            if identity_before!=(self.path.stat().st_dev,self.path.stat().st_ino): raise Conflict('Goal store changed during save')
        return receipt

def tracking_rows(tasks):
    """Preserve source identities/states; display projection is never a worker command."""
    out={}
    for task in tasks:
        if not isinstance(task,dict): raise ValueError('Invalid task evidence')
        ref=task['ref']
        if set(ref)!={'namespace','account_id','id'} or any(not isinstance(v,str) or not v or len(v)>256 for v in ref.values()): raise ValueError('Exact source identity required')
        if task.get('synthetic') is not False: continue
        if task['status'] in {'done','archived','cancelled'}: continue
        if task['status'] not in {'triage','open','waiting','scheduled','active','blocked','held','paused','ready','in_progress','todo','review','attention'}: raise ValueError('Unqualified task lifecycle')
        text(task['title'],240);instant(task['observed_at'])
        key=canonical(ref)
        if key in out and out[key]!=task: raise Conflict('Conflicting duplicate task identity')
        out[key]=task
    result=[]
    for key,task in sorted(out.items()):
        ref=task['ref']
        if ref['namespace'] not in {'hermes_kanban','worker_task','scheduled_job'}: continue # Existing Planner recipe owns Office/Workspace rows.
        held=task.get('held') is True or task['status'] in {'held','paused','blocked','waiting'}
        status='waiting' if held else 'open'
        row={'kind':'fact','source_id':ref['namespace']+':'+digest(ref),'namespace':ref['namespace'],'record_id':ref['id'],'source_reference':ref,'status':status,'source_status':task.get('source_status',task['status']),'priority':'normal','due':'','held':held,'recently_created':False,'source_observed_at':task['observed_at'],'text':task['title']+' | '+status+' | normal | source '+task['status']+('; held — no execution authorized' if held else '; tracking only — no dispatch')}
        for field in ['needs_review','description','source_url','board','source_name','created_at']:
            if field in task: row[field]=task[field]
        if task.get('updated_at'): instant(task['updated_at']);row['source_updated_at']=task['updated_at']
        result.append(row)
    return result

def merge_tracking(rows,record,day,now):
    native=[r for r in rows if r.get('namespace') not in {'hermes_kanban','worker_task','scheduled_job'}]
    if record['date']!=valid_day(day) or not record.get('generated'): return native,{'complete':False,'gaps':['morning_contribution_missing']}
    generated=record['generated'];age=(now-instant(generated['observed_at'])).total_seconds()
    if not 0<=age<=3600: return native,{'complete':False,'gaps':['morning_contribution_stale']}
    # Production follow-ups live in Daily Planner, never augment Brief Tasks.
    # Also remove legacy production projection rows while preserving native captures.
    native=[r for r in rows if r.get('namespace') not in {'hermes_kanban','worker_task','scheduled_job'}]
    return native,{'complete':generated['coverage']['complete'],'gaps':generated['coverage']['gaps'],'observed_at':generated['observed_at'],'revision':generated['content_hash']}
