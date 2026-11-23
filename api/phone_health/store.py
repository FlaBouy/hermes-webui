"""Private owner/device Health admission and snapshots. No auth creation or logs."""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import hashlib,json,math,os,re,sqlite3,stat,uuid

MAX_BYTES=2*1024*1024
METRICS={'blood_pressure':('mmHg',1,500),'current_hr':('bpm',1,300),'oxygen_saturation':('%',0,100)}
READ_STATES={'read_complete','deadline_incomplete','page_bound_incomplete','sample_bound_incomplete'}
class Refused(Exception):
 def __init__(self,code,status=400):self.code=code;self.status=status
def reject(code,status=400):raise Refused(code,status)
def fields(d,keys):
 if not isinstance(d,dict)or set(d)!=set(keys):reject('schema_rejected')
def canonical(v):return json.dumps(v,sort_keys=True,separators=(',',':'),allow_nan=False)
def digest(v):return hashlib.sha256(v.encode()).hexdigest()
def stamp(v):
 try:
  d=datetime.fromisoformat(v.replace('Z','+00:00'))
  if d.tzinfo is None:reject('aware_time_required')
  return d.astimezone(timezone.utc)
 except (ValueError,TypeError,AttributeError):reject('aware_time_required')
def uid(v):
 try:
  if str(uuid.UUID(v))!=v:reject('canonical_uuid_required')
 except (ValueError,TypeError,AttributeError):reject('canonical_uuid_required')
 return v
def origin(v):
 if not isinstance(v,str)or len(v)>200 or not re.fullmatch(r'[A-Za-z0-9_]+(?:\.[A-Za-z0-9_]+)+',v):reject('origin_rejected')
 return v
@dataclass(frozen=True)
class Identity:
 owner:str
 device:str|None
 # Construct only after the existing host's authenticated boundary, never a body.
 def require(self,device=False):
  if not re.fullmatch('[a-f0-9]{64}',self.owner or '')or(device and not re.fullmatch('[a-f0-9]{64}',self.device or '')):reject('authenticated_owner_device_required',403)

class Store:
 def __init__(self,root):
  root=Path(root)
  if root.is_symlink():reject('private_store_unavailable',503)
  root.mkdir(mode=0o700,parents=False,exist_ok=True)
  info=root.stat()
  if info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)&0o077:reject('private_store_unavailable',503)
  path=root/'health.sqlite3'
  if path.is_symlink():reject('private_store_unavailable',503)
  if not path.exists():
   try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
   except FileExistsError:pass
  info=path.stat()
  if not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)&0o077:reject('private_store_unavailable',503)
  self.db=sqlite3.connect(path,timeout=2,isolation_level=None);self.db.row_factory=sqlite3.Row
  self.db.execute('PRAGMA trusted_schema=OFF');self.db.execute('PRAGMA synchronous=FULL')
  self.db.executescript('''
   CREATE TABLE IF NOT EXISTS admission(owner TEXT,device TEXT,epoch TEXT,origin TEXT,metrics TEXT,expires REAL,active INTEGER,PRIMARY KEY(owner,device));
   CREATE TABLE IF NOT EXISTS samples(owner TEXT,device TEXT,origin TEXT,metric TEXT,rid TEXT,at TEXT,revision INTEGER,value TEXT,PRIMARY KEY(owner,device,origin,metric,rid,at));
   CREATE TABLE IF NOT EXISTS coverage(owner TEXT,device TEXT,origin TEXT,metric TEXT,observed TEXT,days INTEGER,complete INTEGER,state TEXT,PRIMARY KEY(owner,device,origin,metric));
   CREATE TABLE IF NOT EXISTS batches(owner TEXT,device TEXT,batch TEXT,fingerprint TEXT,received REAL,PRIMARY KEY(owner,device,batch));
   CREATE TABLE IF NOT EXISTS attempts(owner TEXT,device TEXT,at REAL);
   CREATE TABLE IF NOT EXISTS retained(owner TEXT,device TEXT,origin TEXT,epoch TEXT,metrics TEXT,PRIMARY KEY(owner,device,origin));
  ''')
  if 'ingested' not in {r[1]for r in self.db.execute('PRAGMA table_info(samples)')}:self.db.execute('ALTER TABLE samples ADD COLUMN ingested REAL')
  if 'unit' not in {r[1]for r in self.db.execute('PRAGMA table_info(samples)')}:self.db.execute('ALTER TABLE samples ADD COLUMN unit TEXT')
 def close(self):self.db.close()
 # Retained history (Rick 2026-11-22: "Do not drop the history of the S25; if they are on the disk they should be
 # displayed"). Switching phones stops the old phone SENDING (active=0) but its saved readings stay on the charts as
 # a previous-phone source. Only an explicit revoke takes them off.
 def _retain_others(self,who,origin_only=None):
  q='INSERT OR REPLACE INTO retained SELECT owner,device,origin,epoch,metrics FROM admission WHERE owner=? AND active=1 AND device!=?'
  args=[who.owner,who.device]
  if origin_only:q+=' AND origin=?';args.append(origin_only)
  self.db.execute(q,args)
 def _unretain(self,who):self.db.execute('DELETE FROM retained WHERE owner=? AND device=?',(who.owner,who.device))
 def _shown(self,who,now,origin_only=None):
  """Active admissions, then retained previous-phone sources not shadowed by an active one."""
  q='SELECT * FROM admission WHERE owner=? AND active=1 AND (expires IS NULL OR expires>?)'+(' AND origin=?'if origin_only else'')
  rows=[dict(r,archived=False)for r in self.db.execute(q,(who.owner,now.timestamp())+((origin_only,)if origin_only else()))]
  live={(r['device'],r['origin'])for r in rows}
  q='SELECT * FROM retained WHERE owner=?'+(' AND origin=?'if origin_only else'')
  for r in self.db.execute(q,(who.owner,)+((origin_only,)if origin_only else())):
   if (r['device'],r['origin'])not in live:rows.append(dict(r,archived=True,expires=None,active=0))
  return rows
 def _rate(self,who,now):
  self.db.execute('DELETE FROM attempts WHERE at<?',(now.timestamp()-60,))
  n=self.db.execute('SELECT count(*) FROM attempts WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()[0]
  if n>=30:reject('rate_limited',429)   # one sync posts several metrics (2026-11-22)
  self.db.execute('INSERT INTO attempts VALUES(?,?,?)',(who.owner,who.device,now.timestamp()))
 def consent(self,who,d,now):
  who.require(True);fields(d,{'origin_package','metrics','purpose_accepted'})
  selected=d['metrics'];app=origin(d['origin_package'])
  if d['purpose_accepted']is not True or not isinstance(selected,list)or not 1<=len(selected)<=3 or len(set(selected))!=len(selected)or any(m not in METRICS for m in selected):reject('explicit_health_purpose_required',403)
  self.db.execute('BEGIN IMMEDIATE')
  try:
   self._rate(who,now);epoch=str(uuid.uuid4());expiry=None # Health-purpose choice, not a timed credential
   # A single selected phone source per owner. Switching never heuristically merges.
   self._retain_others(who)
   self.db.execute('UPDATE admission SET active=0 WHERE owner=?',(who.owner,))
   self.db.execute('INSERT OR REPLACE INTO admission VALUES(?,?,?,?,?,?,1)',(who.owner,who.device,epoch,app,canonical(sorted(selected)),expiry))
   self._unretain(who)
   self.db.execute('COMMIT')
   return {'admission_epoch':epoch,'expires_at':None,'admission_mode':'until_revoked','metrics':sorted(selected),'origin_package':app,'platform_grant_verified_by_server':False}
  except BaseException:self.db.execute('ROLLBACK');raise
 def _admit(self,who,epoch,now):
  who.require(True);uid(epoch)
  row=self.db.execute('SELECT * FROM admission WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()
  if not row or not row['active']or row['epoch']!=epoch or(row['expires']is not None and row['expires']<=now.timestamp()):reject('health_admission_expired_or_revoked',403)
  return row
 def revoke(self,who,d,now):
  who.require(True);fields(d,{'admission_epoch','delete_data'});uid(d['admission_epoch'])
  if type(d['delete_data'])is not bool:reject('schema_rejected')
  self.db.execute('BEGIN IMMEDIATE')
  try:
   row=self.db.execute('SELECT epoch FROM admission WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()
   if not row or row['epoch']!=d['admission_epoch']:reject('health_admission_unavailable',403)
   self.db.execute('UPDATE admission SET active=0 WHERE owner=? AND device=?',(who.owner,who.device))
   self._unretain(who)       # an explicit revoke takes this phone off the charts
   if d['delete_data']:
    for table in ('samples','coverage','batches'):self.db.execute('DELETE FROM '+table+' WHERE owner=? AND device=?',(who.owner,who.device))
   self.db.execute('COMMIT');return {'revoked':True,'data_deleted':d['delete_data']}
  except BaseException:self.db.execute('ROLLBACK');raise
 def ingest(self,who,d,now):
  who.require(True)
  retain=isinstance(d,dict) and 'retain_unseen' in d
  fields(d,{'batch_id','admission_epoch','export','retain_unseen'} if retain else {'batch_id','admission_epoch','export'})
  batch=uid(d['batch_id']);e=d['export']
  fields(e,{'schema','transport','origin_package','metric','window_days','start','end','complete','state','rows'})
  app=origin(e['origin_package']);metric=e['metric'];days=e['window_days']
  if e['schema']!='biggy.phone-health-export.v1'or e['transport']!='health_connect'or metric not in METRICS or type(days)is not int or days not in(7,30)or type(e['complete'])is not bool or e['state']not in READ_STATES or e['complete']!=(e['state']=='read_complete'):reject('export_contract_rejected')
  if retain and (d['retain_unseen'] is not True or app!='com.sec.android.app.shealth' or
                 metric not in {'current_hr','oxygen_saturation'} or (not e['complete'] and not e['rows'])):
   reject('automatic_health_scope_rejected')
  start,end=stamp(e['start']),stamp(e['end'])
  if abs((end-start).total_seconds()-days*86400)>1 or not 0<=(now-end).total_seconds()<=300:reject('snapshot_window_rejected')
  rows=e['rows']
  if not isinstance(rows,list)or len(rows)>5000:reject('sample_bound_rejected')
  unit,low,high=METRICS[metric];validated={}
  for r in rows:
   fields(r,{'transport','origin_package','metric','provider_record_id','revision','measured_at','unit','value'})
   if r['transport']!='health_connect'or r['origin_package']!=app or r['metric']!=metric or r['unit']!=unit:reject('mixed_source_rejected')
   at=stamp(r['measured_at']);rid=r['provider_record_id'];rev=r['revision'];value=r['value']
   if not start<=at<end or not isinstance(rid,str)or not 1<=len(rid)<=512 or type(rev)is not int or not 0<=rev<=2**63-1:reject('sample_identity_time_rejected')
   def numeric(v):return type(v)in(int,float)and math.isfinite(v)and low<=v<=high
   if metric=='blood_pressure':
    if not isinstance(value,dict)or set(value)!={'systolic','diastolic'}or not all(numeric(v)for v in value.values()):reject('paired_bp_required')
   elif not numeric(value):reject('source_value_rejected')
   key=(rid,at.isoformat());previous=validated.get(key);v=canonical(value)
   if previous and previous[0]==rev and previous[1]!=v:reject('conflicting_revision')
   if not previous or previous[0]<rev:validated[key]=(rev,v)
  fingerprint=digest(canonical(d))
  self.db.execute('BEGIN IMMEDIATE')
  try:
   admitted=self._admit(who,d['admission_epoch'],now)
   if admitted['origin']!=app or metric not in json.loads(admitted['metrics']):reject('unadmitted_source_metric',403)
   prior=self.db.execute('SELECT fingerprint FROM batches WHERE owner=? AND device=? AND batch=?',(who.owner,who.device,batch)).fetchone()
   if prior:
    if prior['fingerprint']!=fingerprint:reject('batch_identity_conflict',409)
    self.db.execute('COMMIT');return {'accepted':True,'duplicate':True,'sample_count':len(validated),'complete':e['complete']}
   self._rate(who,now)
   # Refuse older overlapping snapshots rather than resurrect deleted/revised rows.
   cov=self.db.execute('SELECT observed,days FROM coverage WHERE owner=? AND device=? AND origin=? AND metric=?',(who.owner,who.device,app,metric)).fetchone()
   if cov and stamp(cov['observed'])>end:reject('older_snapshot_rejected',409)
   if retain and cov and cov['days']!=days:reject('automatic_health_window_changed',409)
   for (rid,at),(rev,value)in validated.items():
    old=self.db.execute('SELECT revision,value FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND rid=? AND at=?',(who.owner,who.device,app,metric,rid,at)).fetchone()
    if old and (old['revision']>rev or(old['revision']==rev and old['value']!=value)):reject('stored_revision_conflict',409)
   if e['complete'] and not retain:
    self.db.execute('DELETE FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? AND at<?',(who.owner,who.device,app,metric,start.isoformat(),end.isoformat()))
   for (rid,at),(rev,value)in validated.items():
    self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,device,origin,metric,rid,at) DO UPDATE SET revision=excluded.revision,value=excluded.value,ingested=excluded.ingested,unit=excluded.unit WHERE excluded.revision>=samples.revision',(who.owner,who.device,app,metric,rid,at,rev,value,now.timestamp(),unit))
   # 30-day limit applies to current phones; a previous phone's retained history is kept (2026-11-22, Rick: do not drop S25 history).
   if not retain:self.db.execute('DELETE FROM samples WHERE at<? AND NOT EXISTS (SELECT 1 FROM retained r WHERE r.owner=samples.owner AND r.device=samples.device AND r.origin=samples.origin)',((now-timedelta(days=90)).isoformat(),))
   count=self.db.execute('SELECT count(*) FROM samples WHERE owner=?',(who.owner,)).fetchone()[0]
   if count>30000:reject('owner_storage_bound',429)
   self.db.execute('INSERT OR REPLACE INTO coverage VALUES(?,?,?,?,?,?,?,?)',(who.owner,who.device,app,metric,end.isoformat(),days,int(e['complete']),e['state']))
   self.db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(who.owner,who.device,batch,fingerprint,now.timestamp()))
   self.db.execute('DELETE FROM batches WHERE received<?',(now.timestamp()-86400,))
   self.db.execute('COMMIT');return {'accepted':True,'duplicate':False,'sample_count':len(validated),'complete':e['complete']}
  except BaseException:self.db.execute('ROLLBACK');raise
 def _window(self,who,device,origin,metric,days,now):
  # Every lane shows all readings on disk up to the 90-day chart range, not just the phone's sync window (2026-11-22).
  first=self.db.execute('SELECT min(at) FROM samples WHERE owner=? AND device=? AND origin=? AND metric=?',(who.owner,device,origin,metric)).fetchone()[0]
  return 90 if first else days   # 7D, 30D and 90D all usable whenever readings exist
 def display(self,who,now):
  who.require();output=[];sources=[]
  admissions=self._shown(who,now)
  for a in admissions:
   ident='phone_hc_'+digest(a['device']+a['origin'])[:12]
   cover=self.db.execute('SELECT * FROM coverage WHERE owner=? AND device=? AND origin=?',(who.owner,a['device'],a['origin'])).fetchall()
   for c in cover:
    if c['metric']not in json.loads(a['metrics']):continue
    days=self._window(who,a['device'],a['origin'],c['metric'],c['days'],now)
    rows=self.db.execute('SELECT at,value FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? ORDER BY at',(who.owner,a['device'],a['origin'],c['metric'],(now-timedelta(days=days)).isoformat())).fetchall()
    # Conflicting same-clock provider rows are not combined into invented values.
    points={};conflict=set()
    for r in rows:
     if r['at']in points and points[r['at']]!=r['value']:conflict.add(r['at'])
     points[r['at']]=r['value']
    values=[{'measured_at':at,'value':json.loads(v)}for at,v in points.items()if at not in conflict]
    metric='phone_current_hr'if c['metric']=='current_hr'else c['metric']
    snapshot_rows=self.db.execute('SELECT count(*) FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? AND at<?',(who.owner,a['device'],a['origin'],c['metric'],(stamp(c['observed'])-timedelta(days=c['days'])).isoformat(),c['observed'])).fetchone()[0]
    empty_proven=not snapshot_rows and stamp(c['observed'])>=now-timedelta(days=30)
    # Accepted empty coverage is evidence, not an absent/disconnected adapter.
    output.append({'metric':metric,'source_id':ident,'unit':METRICS[c['metric']][0],
      'time_basis':'measurement','coverage_days':days,'points':values,'previous_phone':bool(a['archived']),
      'complete':bool(c['complete'])and not conflict,'sync_observed_at':c['observed'],
      'reader_state':c['state'],'provenance_label':'Samsung Health via Health Connect'if a['origin']=='com.sec.android.app.shealth'else'Phone Health Connect',
      'sync_state':'conflict_omitted'if conflict else'partial'if not c['complete']else'complete_empty'if empty_proven else'complete'})
   if cover:
    observed=max(c['observed']for c in cover);age=max(0,int((now-stamp(observed)).total_seconds()))
    selected=[s for s in output if s['source_id']==ident]
    has_values=any(s['points']for s in selected)
    partial=any(not s['complete']for s in selected)
    label='Phone · Samsung Health via Health Connect'if a['origin']=='com.sec.android.app.shealth'else'Phone · Health Connect'
    if a['archived']:      # previous phone: saved readings shown, never flagged as an old sync
     sources.append({'id':ident,'label':label.replace('Phone ·','Previous phone ·',1),'state':'archived','archived':True,
       'observed_at':observed,'last_sync_at':observed,'age_seconds':age,'stale_after_seconds':None,'reason':'previous_phone'})
    else:
     sources.append({'id':ident,'label':label,
      'state':'stale'if age>3600 else'available'if has_values else'empty',
      'observed_at':observed,'last_sync_at':observed,'age_seconds':age,'stale_after_seconds':3600,
      'reason':'phone_snapshot_partial'if partial else'phone_snapshot_empty'if not has_values else None})
  return {'sources':sources,'series':output}
