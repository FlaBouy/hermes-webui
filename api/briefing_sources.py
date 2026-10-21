"""Read-only current-source projections and server-qualified curation references."""
from pathlib import Path
from datetime import datetime,timezone,timedelta
import hashlib,json,os,sqlite3,stat,math
from contextlib import closing
from urllib.parse import quote
from email.utils import parsedate_to_datetime
from zoneinfo import ZoneInfo
from api.briefing_curation import Unavailable,Conflict,reference,digest
INTERNAL=('workspace_task','biggy_note','project_review','office_planner')
EXTERNAL=('calendar_event','mail_message','feed_item')

def stamp():return datetime.now(timezone.utc).isoformat()
def account(kind,value):return kind+':'+hashlib.sha256(str(value).encode()).hexdigest()[:24]
def readonly(path):
 from api.pa_planner_passive_cache import _safe_path
 path=Path(path);_safe_path(path)
 if not path.exists():raise Unavailable('Source is not initialized')
 info=path.lstat()
 if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_size>64*1024*1024:raise Unavailable('Source store unavailable')
 fd=os.open(path,os.O_RDONLY|os.O_NOFOLLOW)
 try:header=os.read(fd,100)
 finally:os.close(fd)
 if len(header)<100 or header[:16]!=b'SQLite format 3\x00' or header[18:20]!=b'\x01\x01' or any(os.path.lexists(str(path)+suffix) for suffix in ('-wal','-shm','-journal')):raise Unavailable('Source journal/header unqualified')
 db=sqlite3.connect('file:'+quote(str(path))+'?mode=ro',uri=True,timeout=10)
 db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF');db.execute('BEGIN');return db

def source_clock(value):
 try:
  if type(value) in (int,float) and math.isfinite(value):return datetime.fromtimestamp(value,timezone.utc).isoformat(),'unix_seconds'
  if isinstance(value,str):
   parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
   if parsed.tzinfo is not None and parsed.utcoffset() is not None:return parsed.isoformat(),'iso8601'
 except (ValueError,OverflowError,OSError):pass
 return None,'unavailable'

def calendar_window(now=None):
 zone=ZoneInfo('America/Chicago')
 start=(now or datetime.now(zone)).astimezone(zone).replace(hour=0,minute=0,second=0,microsecond=0)
 return start,start+timedelta(days=7)

class Sources:
 def __init__(self,profile_home,*,workspace=None,projects=None):
  self.home=Path(profile_home);self.root=self.home/'webui-state';self.cache={};self.resolved={};self.workspace=workspace;self.projects=projects
 @property
 def binding_id(self):return account('profile',self.home)
 def _row(self,namespace,ident,revision,caption,summary,status,source_time,binding):
  ref=reference({'namespace':namespace,'account_id':binding,'id':str(ident),'observed_revision':revision})
  normalized,encoding=source_clock(source_time)
  return {**ref,'caption':str(caption)[:240],'summary':str(summary or '')[:180],'status':str(status or 'unknown'),'source_time':normalized,'source_clock_encoding':encoding,'observed_at':stamp(),
          '_detail':{'title':str(caption)[:240],'body':str(summary or '')[:100000],'body_truncated':len(str(summary or ''))>100000,'status':str(status or 'unknown'),'ref':ref,'source_time':normalized,'source_clock_encoding':encoding}}
 def _load(self,namespace):
  profile_account=account('profile',self.home)
  if namespace=='workspace_task':
   if self.home.name!='biggy':raise Unavailable('Workspace owner source requires the Biggy profile')
   if self.workspace is None:
    from api.profiles import get_hermes_home_for_profile
    if self.home.resolve()!=get_hermes_home_for_profile('biggy').resolve():raise Unavailable('Workspace profile binding unqualified')
   from api import biggy_workspace_embed as embed
   origin=embed.load_upstream_origin()
   if not origin:raise Unavailable('Workspace source is not configured')
   from api.core_record_runtime import workspace_snapshot_via_existing_proxy
   snapshot=(self.workspace or workspace_snapshot_via_existing_proxy)('tasks')
   if not isinstance(snapshot,dict) or set(snapshot)!={'tasks'} or not isinstance(snapshot['tasks'],list) or len(snapshot['tasks'])>1000:raise Unavailable('Workspace snapshot unqualified')
   rows=[]
   for row in snapshot['tasks']:
    if not isinstance(row,dict) or type(row.get('revision')) is not int or row['revision']<1 or not isinstance(row.get('title'),str) or not row['title'].strip() or row.get('deleted_at') is not None:raise Unavailable('Workspace row unqualified')
    rows.append(self._row(namespace,row['id'],'revision:'+str(row['revision']),row['title'],row.get('notes'),row.get('status'),row.get('updated_at'),account('workspace',origin)))
   return rows,'Current owner-auth Workspace records; active view excludes done/archived'
  if namespace=='biggy_note':
   path=self.root/'biggy-notes/notes.sqlite'
   with closing(readonly(path)) as db:
    if db.execute('PRAGMA user_version').fetchone()!=(1,):raise Unavailable('Notes schema unqualified')
    from api.biggy_notes import Notes
    Notes._validate(db)
    raw=[json.loads(r[0]) for r in db.execute('SELECT payload FROM notes')]
   if len(raw)>5000:raise Unavailable('Notes source limit')
   return [self._row(namespace,row['id'],'version:'+str(row['version']),row['title'] or 'Untitled note',row['body'], 'saved',row.get('updated'),profile_account) for row in raw if not row.get('deleted_at')],'Saved Notes; recoverable trash excluded'
  if namespace=='office_planner':
   with closing(readonly(self.root/'office-planner/tasks.sqlite')) as db:
    from api.pa_planner_passive_cache import _schema
    if not _schema(db):raise Unavailable('Office source schema unqualified')
    raw=[json.loads(r[0]) for r in db.execute('SELECT payload FROM tasks')]
   if len(raw)>5000:raise Unavailable('Office source limit')
   rows=[]
   for row in raw:
    if type(row.get('version')) is not int or row['version']<1 or not isinstance(row.get('title'),str):raise Unavailable('Office row unqualified')
    rows.append(self._row(namespace,row['id'],'version:'+str(row['version']),row['title'],row.get('notes'),row.get('status'),row.get('updated'),profile_account))
   return rows,'Office compatibility source; recurrence/snooze lifecycle preserved'
  if namespace=='project_review':
   if self.home.name!='biggy':raise Unavailable('Review source requires Biggy profile')
   if self.projects is None:
    from api.profiles import get_hermes_home_for_profile
    if self.home.resolve()!=get_hermes_home_for_profile('biggy').resolve():raise Unavailable('Review profile binding unqualified')
    from api.config import PROJECTS_FILE
    from api.models import load_projects
    if Path(PROJECTS_FILE).parent!=self.root:raise Unavailable('Review profile binding unqualified')
    projects=load_projects(_migrate=False)
    if getattr(projects,'revision',None) is None:raise Unavailable('Review source uninitialized')
   else:projects=self.projects()
   rows=[]
   for row in projects:
    review=row.get('review')
    if row.get('profile')!='biggy' or not isinstance(review,dict) or review.get('review_owner')!='smedley':continue
    # Hash the authoritative saved record; never treat folder readiness as review completion.
    rows.append(self._row(namespace,row['project_id'],'sha256:'+digest(row),row.get('name') or 'Unnamed review',review.get('scope'),review.get('state') or 'unknown',row.get('updated_at'),profile_account))
   return rows,'Saved review metadata only; documents/evidence/conversation not refreshed'
  if namespace in {'calendar_event','mail_message'}:
   from api import biggy_pa_sources as google
   # The adapter's process profile must exactly match the captured request home.
   if self.home.resolve()!=google._hermes_home().resolve():raise Unavailable('Google source profile unqualified')
   if namespace=='mail_message':
    packet=google.briefing_snapshot('mail',self.home);binding=packet['briefing_account_id'];rows=[]
    for item in packet.get('messages',[]):
     value=None
     try:
      date=parsedate_to_datetime(item.get('date') or '')
      if date.tzinfo is not None:value=date.isoformat()
     except (ValueError,TypeError):pass
     rows.append(self._row(namespace,item['id'],'sha256:'+digest(item),item.get('subject') or '(no subject)',item.get('snippet'),'unread' if item.get('unread') else 'read',value,binding))
    coverage='Inbox · last 7 days · up to 10 messages · snippets only; additional messages may exist'
   else:
    start,end=calendar_window()
    packet=google.briefing_snapshot('calendar',self.home,start.isoformat(),end.isoformat());binding=packet['briefing_account_id'];rows=[]
    for item in packet.get('events',[]):
     calendar_id=packet['briefing_primary_calendar_id'] if item.get('calendar_id')=='primary' else item.get('calendar_id')
     if not calendar_id:raise Unavailable('Calendar identity unqualified')
     ident=json.dumps([calendar_id,item['id']],separators=(',',':'))
     context=' · '.join(str(v) for v in (item.get('start'),item.get('end'),packet.get('briefing_timezone'),item.get('description')) if v)
     rows.append(self._row(namespace,ident,'sha256:'+digest(item),item.get('summary') or 'Untitled event',context,item.get('status') or 'unknown',None,binding))
    coverage='Primary calendar · 7 days from today’s America/Chicago midnight · '+packet['range']['start']+' to '+packet['range']['end']+' · '+str(packet.get('briefing_timezone') or 'timezone unavailable')
    if not packet.get('coverage',{}).get('complete'):coverage+=' · partial results'
   coverage+=' · cached up to 30 seconds; provider fetch time unavailable'
   for row in rows:
    row['source_clock_meaning']='message_date_header' if namespace=='mail_message' else 'update_time_unavailable'
    row['_detail'].update({'source_clock_meaning':row['source_clock_meaning'],'acquisition_checked_at':packet.get('briefing_acquired_at'),'provider_fetch_clock':None,'cache_ttl_seconds':packet.get('briefing_cache_ttl_seconds'),'window':packet.get('range')})
   return rows,coverage
  raise Unavailable('No blog/feed source has been qualified')
 def source(self,namespace):
  if namespace not in INTERNAL+EXTERNAL:raise ValueError('Unsupported briefing source')
  if namespace not in self.cache:
   try:
    rows,coverage=self._load(namespace)
    if len({(r['account_id'],r['id']) for r in rows})!=len(rows):raise Unavailable('Duplicate source identity')
    self.cache[namespace]={'namespace':namespace,'state':'ready','rows':rows,'coverage':coverage,'checked_at':stamp()}
   except Exception as exc:
    # Error class only; provider/config/path/private content must not leak into the UI.
    self.cache[namespace]={'namespace':namespace,'state':'unavailable','rows':[],'reason':'Source unavailable ('+type(exc).__name__+')','coverage':'Source was not qualified','checked_at':stamp()}
  return self.cache[namespace]
 def resolve(self,namespace,*,calendar_id=None,event_id=None,ident=None):
  if namespace=='calendar_event':
   from api import biggy_pa_sources as google
   if self.home.resolve()!=google._hermes_home().resolve():raise Unavailable('Google source profile unqualified')
   if not isinstance(calendar_id,str) or not 0<len(calendar_id)<=512 or not isinstance(event_id,str) or not 0<len(event_id)<=256:raise ValueError('Exact calendar and event IDs required')
   try:packet=google.briefing_snapshot('calendar',self.home,calendar_id=calendar_id,event_id=event_id)
   except Exception:raise Unavailable('Calendar event is unavailable. Refresh before trying again.') from None
   events=packet.get('events',[])
   if len(events)!=1 or events[0].get('id')!=event_id or events[0].get('calendar_id')!=calendar_id:raise Unavailable('Calendar event identity changed')
   item=events[0];key=json.dumps([calendar_id,event_id],separators=(',',':'));context=' · '.join(str(v) for v in (item.get('start'),item.get('end'),packet.get('briefing_timezone'),item.get('description')) if v)
   row=self._row(namespace,key,'sha256:'+digest(item),item.get('summary') or 'Untitled event',context,item.get('status') or 'unknown',None,packet['briefing_account_id'])
   row['source_clock_meaning']='update_time_unavailable';row['_detail'].update({'source_clock_meaning':'update_time_unavailable','acquisition_checked_at':packet.get('briefing_acquired_at'),'provider_fetch_clock':None,'cache_ttl_seconds':packet.get('briefing_cache_ttl_seconds'),'window':None})
   self.resolved[(namespace,key)]=row
   return row
  if namespace not in {'workspace_task','office_planner'} or not isinstance(ident,str) or not 0<len(ident)<=256:raise ValueError('Unsupported exact source query')
  source=self.source(namespace)
  if source['state']!='ready':raise Unavailable('Source is unavailable')
  found=[row for row in source['rows'] if row['id']==ident]
  if len(found)!=1:raise Unavailable('Source reference is not authorized or no longer available')
  return found[0]
 def resolved_snapshot(self,namespace,**identity):
  row=self.resolve(namespace,**identity)
  return {'schema':'biggy.briefing.sources.v1','binding_id':self.binding_id,'sources':[{'namespace':namespace,'state':'ready','rows':[{k:v for k,v in row.items() if k!='_detail'}],'coverage':'Exact selected source; cached up to 30 seconds','checked_at':stamp(),'total':1,'truncated':False}],'checked_at':stamp()}
 def qualify(self,ref):
  reference(ref)
  if ref['namespace']=='calendar_event':
   try:pair=json.loads(ref['id'])
   except (ValueError,TypeError):raise ValueError('Invalid calendar identity')
   if not isinstance(pair,list) or len(pair)!=2 or any(not isinstance(value,str) or not value for value in pair) or json.dumps(pair,separators=(',',':'))!=ref['id']:raise ValueError('Invalid calendar identity')
   row=self.resolve('calendar_event',calendar_id=pair[0],event_id=pair[1]);actual={key:row[key] for key in ('namespace','account_id','id','observed_revision')}
   if actual!=ref:raise Conflict('Source revision or account changed; refresh before selecting')
   return actual
  self.cache.pop(ref['namespace'],None);source=self.source(ref['namespace'])
  if source['state']!='ready':raise Unavailable('Source is unavailable; no selection changed')
  found=next((row for row in source['rows'] if row['id']==ref['id'] and row['account_id']==ref['account_id']),None)
  if found is None:raise Unavailable('Source reference is not authorized or no longer available')
  actual={key:found[key] for key in ('namespace','account_id','id','observed_revision')}
  if actual!=ref:raise Conflict('Source revision changed; refresh before selecting')
  return actual
 def detail(self,ref):
  actual=self.qualify(ref)
  row=self.resolved.get((ref['namespace'],ref['id'])) if ref['namespace']=='calendar_event' else next(row for row in self.cache[ref['namespace']]['rows'] if row['id']==ref['id'] and row['account_id']==ref['account_id'])
  coverage='Exact selected calendar event; cached up to 30 seconds' if ref['namespace']=='calendar_event' else self.cache[ref['namespace']]['coverage']
  return {'schema':'biggy.briefing.source-detail.v1','binding_id':self.binding_id,'record':row['_detail'],'coverage':coverage,'checked_at':stamp()}
 def snapshot(self,namespace=None):
  if namespace is None:return {'schema':'biggy.briefing.sources.v1','binding_id':self.binding_id,'sources':[{'namespace':name,'state':'loading','rows':[],'coverage':'Not checked yet','checked_at':None,'total':None,'truncated':False} for name in INTERNAL+EXTERNAL],'checked_at':stamp()}
  if namespace not in INTERNAL+EXTERNAL:raise ValueError('Unsupported briefing source')
  out=[]
  for namespace in (namespace,):
   source=self.source(namespace);rows=source['rows']
   if namespace in {'workspace_task','office_planner'}:rows=[row for row in rows if row['status'] not in {'done','archived'}]
   out.append({**source,'rows':[{key:value for key,value in row.items() if key!='_detail'} for row in rows[:50]],'total':len(rows),'truncated':len(rows)>50})
  return {'schema':'biggy.briefing.sources.v1','binding_id':self.binding_id,'sources':out,'checked_at':stamp()}
