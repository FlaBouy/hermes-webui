"""Private owner/device Health admission and snapshots. No auth creation or logs."""
from dataclasses import dataclass
from datetime import datetime,timezone,timedelta
from pathlib import Path
import hashlib,json,math,os,re,sqlite3,stat,uuid

from .store import Identity,Refused,MAX_BYTES,READ_STATES,reject,fields,canonical,digest,stamp,uid,origin
MONITOR_BP_ORIGIN="com.samsung.android.shealthmonitor"
METRICS={'blood_pressure':('mmHg',1,500),'oxygen_saturation':('%',0,100),
 # S26 daily Samsung Health feeds (2026-11-22)
 'sleep_duration':('s',0,86400),'sleep_score':('score',0,100),'energy_score':('score',0,100),
 'skin_temperature':('°C',20,45),'steps':('steps',0,200000),'active_calories':('kcal',0,20000),'active_time':('s',0,86400)}
class SamsungStore:
 def __init__(self,root):
  root=Path(root)
  if root.is_symlink():reject('private_store_unavailable',503)
  root.mkdir(mode=0o700,parents=False,exist_ok=True)
  info=root.stat()
  if info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)&0o077:reject('private_store_unavailable',503)
  path=root/'samsung-health.sqlite3'
  if path.is_symlink():reject('private_store_unavailable',503)
  if not path.exists():
   try:fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
   except FileExistsError:pass
  info=path.stat()
  if not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)&0o077:reject('private_store_unavailable',503)
  self.db=sqlite3.connect(path,timeout=2,isolation_level=None);self.db.row_factory=sqlite3.Row
  self.db.execute('PRAGMA trusted_schema=OFF');self.db.execute('PRAGMA synchronous=FULL')
  self.db.executescript('''
   CREATE TABLE IF NOT EXISTS admission(owner TEXT,device TEXT,epoch TEXT,origin TEXT,metrics TEXT,expires REAL,active INTEGER,PRIMARY KEY(owner,device,origin));
   CREATE TABLE IF NOT EXISTS samples(owner TEXT,device TEXT,origin TEXT,metric TEXT,rid TEXT,at TEXT,end_at TEXT,revision INTEGER,value TEXT,ingested REAL,provider_device TEXT,unit TEXT,PRIMARY KEY(owner,device,origin,metric,rid,at));
   CREATE TABLE IF NOT EXISTS coverage(owner TEXT,device TEXT,origin TEXT,metric TEXT,observed TEXT,days INTEGER,complete INTEGER,state TEXT,PRIMARY KEY(owner,device,origin,metric));
   CREATE TABLE IF NOT EXISTS batches(owner TEXT,device TEXT,batch TEXT,fingerprint TEXT,received REAL,origin TEXT,PRIMARY KEY(owner,device,batch));
   CREATE TABLE IF NOT EXISTS attempts(owner TEXT,device TEXT,at REAL);
   CREATE TABLE IF NOT EXISTS retained(owner TEXT,device TEXT,origin TEXT,epoch TEXT,metrics TEXT,PRIMARY KEY(owner,device,origin));
  ''')
 def close(self):self.db.close()
 def _rate(self,who,now):
  self.db.execute('DELETE FROM attempts WHERE at<?',(now.timestamp()-60,))
  n=self.db.execute('SELECT count(*) FROM attempts WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()[0]
  if n>=30:reject('rate_limited',429)   # one sync posts consent + BP + 7 daily feeds
  self.db.execute('INSERT INTO attempts VALUES(?,?,?)',(who.owner,who.device,now.timestamp()))
 def consent(self,who,d,now):
  who.require(True);fields(d,{'origin_package','metrics','purpose_accepted'})
  selected=d['metrics'];app=origin(d['origin_package'])
  if d['purpose_accepted']is not True or not isinstance(selected,list)or not 1<=len(selected)<=len(METRICS) or len(set(selected))!=len(selected)or any(m not in METRICS for m in selected):reject('explicit_health_purpose_required',403)
  self.db.execute('BEGIN IMMEDIATE')
  try:
   self._rate(who,now);epoch=str(uuid.uuid4());expiry=None # Health-purpose choice, not a timed credential
   # A single selected phone source per owner. Switching never heuristically merges.
   # One active origin per metric; different BP/O2 origins remain separate.
   self._retain_others(who)    # previous phone's readings stay on the charts, with their full metrics (2026-11-22)
   for old in self.db.execute('SELECT device,origin,metrics FROM admission WHERE owner=? AND active=1',(who.owner,)).fetchall():
    if old['device']==who.device and old['origin']==app:continue
    remaining=set(json.loads(old['metrics']))-set(selected)
    self.db.execute('UPDATE admission SET metrics=?,active=? WHERE owner=? AND device=? AND origin=?',(canonical(sorted(remaining)),int(bool(remaining)),who.owner,old['device'],old['origin']))
   self.db.execute('INSERT OR REPLACE INTO admission VALUES(?,?,?,?,?,?,1)',(who.owner,who.device,epoch,app,canonical(sorted(selected)),expiry))
   self._unretain(who)
   self.db.execute('COMMIT')
   return {'admission_epoch':epoch,'expires_at':None,'admission_mode':'until_revoked','metrics':sorted(selected),'origin_package':app,'platform_grant_verified_by_server':False}
  except BaseException:self.db.execute('ROLLBACK');raise
 def _admit(self,who,epoch,now):
  who.require(True);uid(epoch)
  row=self.db.execute('SELECT * FROM admission WHERE owner=? AND device=? AND epoch=?',(who.owner,who.device,epoch)).fetchone()
  if not row or not row['active']or row['epoch']!=epoch or(row['expires']is not None and row['expires']<=now.timestamp()):reject('health_admission_expired_or_revoked',403)
  return row
 def revoke(self,who,d,now):
  who.require(True);fields(d,{'admission_epoch','delete_data'});uid(d['admission_epoch'])
  if type(d['delete_data'])is not bool:reject('schema_rejected')
  self.db.execute('BEGIN IMMEDIATE')
  try:
   row=self.db.execute('SELECT epoch,origin FROM admission WHERE owner=? AND device=? AND epoch=?',(who.owner,who.device,d['admission_epoch'])).fetchone()
   if not row or row['epoch']!=d['admission_epoch']:reject('health_admission_unavailable',403)
   self.db.execute('UPDATE admission SET active=0 WHERE owner=? AND device=? AND epoch=?',(who.owner,who.device,d['admission_epoch']))
   self._unretain(who)
   if d['delete_data']:
    for table in ('samples','coverage','batches'):self.db.execute('DELETE FROM '+table+' WHERE owner=? AND device=?'+(' AND origin=?'if table in('samples','coverage','batches')else''),(who.owner,who.device,row['origin'])if table in('samples','coverage','batches')else(who.owner,who.device))
   self.db.execute('COMMIT');return {'revoked':True,'data_deleted':d['delete_data']}
  except BaseException:self.db.execute('ROLLBACK');raise
 def ingest(self,who,d,now):
  who.require(True)
  retain_unseen=isinstance(d,dict) and 'retain_unseen' in d
  keys={'batch_id','admission_epoch','export'}
  fields(d,keys|{'retain_unseen'} if retain_unseen else keys)
  if retain_unseen and d['retain_unseen'] is not True:reject('schema_rejected')
  batch=uid(d['batch_id']);e=d['export']
  fields(e,{'schema','transport','origin_package','metric','window_days','start','end','complete','state','rows'})
  app=origin(e['origin_package']);metric=e['metric'];days=e['window_days']
  if e['schema']!='biggy.phone-health-export.v1'or e['transport']!='samsung_health_data'or metric not in METRICS or type(days)is not int or days not in(7,30)or type(e['complete'])is not bool or e['state']not in READ_STATES or e['complete']!=(e['state']=='read_complete'):reject('export_contract_rejected')
  if retain_unseen and (app!=MONITOR_BP_ORIGIN or metric!='blood_pressure' or not e['complete']):
   reject('automatic_bp_scope_rejected')
  start,end=stamp(e['start']),stamp(e['end'])
  if abs((end-start).total_seconds()-days*86400)>1 or not 0<=(now-end).total_seconds()<=300:reject('snapshot_window_rejected')
  rows=e['rows']
  if not isinstance(rows,list)or len(rows)>5000:reject('sample_bound_rejected')
  unit,low,high=METRICS[metric];validated={}
  for r in rows:
   fields(r,{'transport','origin_package','metric','provider_record_id','provider_device_id','revision','measured_at','measurement_end_at','unit','value'})
   if r['transport']!='samsung_health_data'or r['origin_package']!=app or r['metric']!=metric or r['unit']!=unit:reject('mixed_source_rejected')
   at=stamp(r['measured_at']);end_at=stamp(r['measurement_end_at']);rid=r['provider_record_id'];provider_device=r['provider_device_id'];rev=r['revision'];value=r['value']
   if not isinstance(provider_device,str)or not 1<=len(provider_device)<=512 or not start<=at<end or not at<=end_at<=end or (metric=='blood_pressure' and end_at!=at) or not isinstance(rid,str)or not 1<=len(rid)<=512 or type(rev)is not int or not 0<=rev<=2**63-1:reject('sample_identity_time_rejected')
   def numeric(v):return type(v)in(int,float)and math.isfinite(v)and low<=v<=high
   if metric=='blood_pressure':
    if not isinstance(value,dict)or set(value)!={'systolic','diastolic'}or not all(numeric(v)for v in value.values()):reject('paired_bp_required')
   elif not numeric(value):reject('source_value_rejected')
   key=(rid,at.isoformat());previous=validated.get(key);v=canonical(value)
   if previous and previous[0]==rev and (previous[1]!=v or previous[2]!=end_at.isoformat() or previous[3]!=provider_device):reject('conflicting_revision')
   if not previous or previous[0]<rev:validated[key]=(rev,v,end_at.isoformat(),provider_device)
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
   if retain_unseen and cov and cov['days']!=days:reject('automatic_bp_window_changed',409)
   for (rid,at),(rev,value,end_at,provider_device)in validated.items():
    versions=self.db.execute('SELECT at,revision FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND rid=?',(who.owner,who.device,app,metric,rid)).fetchall()
    if any(v['revision']>rev or(v['revision']==rev and v['at']!=at)for v in versions):reject('stored_revision_conflict',409)
    if not e['complete']and any(v['at']!=at for v in versions):reject('revision_clock_change_requires_complete_snapshot',409)
    old=self.db.execute('SELECT revision,value,end_at,provider_device FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND rid=? AND at=?',(who.owner,who.device,app,metric,rid,at)).fetchone()
    if old and (old['revision']>rev or(old['revision']==rev and (old['value']!=value or old['end_at']!=end_at or old['provider_device']!=provider_device))):reject('stored_revision_conflict',409)
   if e['complete'] and not retain_unseen:
    self.db.execute('DELETE FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? AND at<?',(who.owner,who.device,app,metric,start.isoformat(),end.isoformat()))
   for (rid,at),(rev,value,end_at,provider_device)in validated.items():
    self.db.execute('DELETE FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND rid=? AND revision<?',(who.owner,who.device,app,metric,rid,rev))
    self.db.execute('INSERT INTO samples VALUES(?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,device,origin,metric,rid,at) DO UPDATE SET revision=excluded.revision,value=excluded.value,end_at=excluded.end_at,ingested=excluded.ingested,provider_device=excluded.provider_device,unit=excluded.unit WHERE excluded.revision>=samples.revision',(who.owner,who.device,app,metric,rid,at,end_at,rev,value,now.timestamp(),provider_device,unit))
   if not retain_unseen:
    self.db.execute('DELETE FROM samples WHERE at<? AND NOT EXISTS (SELECT 1 FROM retained r WHERE r.owner=samples.owner AND r.device=samples.device AND r.origin=samples.origin)',((now-timedelta(days=90)).isoformat(),))  # previous phone kept (2026-11-22)
   count=self.db.execute('SELECT count(*) FROM samples WHERE owner=?',(who.owner,)).fetchone()[0]
   if count>30000:reject('owner_storage_bound',429)
   self.db.execute('INSERT OR REPLACE INTO coverage VALUES(?,?,?,?,?,?,?,?)',(who.owner,who.device,app,metric,end.isoformat(),days,int(e['complete']),e['state']))
   self.db.execute('INSERT INTO batches VALUES(?,?,?,?,?,?)',(who.owner,who.device,batch,fingerprint,now.timestamp(),app))
   self.db.execute('DELETE FROM batches WHERE received<?',(now.timestamp()-86400,))
   self.db.execute('COMMIT');return {'accepted':True,'duplicate':False,'sample_count':len(validated),'complete':e['complete']}
  except BaseException:self.db.execute('ROLLBACK');raise
 def display(self,who,now):
  who.require();output=[];sources=[]
  admissions=self._shown(who,now)
  for a in admissions:
   ident='phone_samsung_sdk_'+digest(a['device']+a['origin'])[:12]
   cover=self.db.execute('SELECT * FROM coverage WHERE owner=? AND device=? AND origin=?',(who.owner,a['device'],a['origin'])).fetchall()
   for c in cover:
    if c['metric']not in json.loads(a['metrics']):continue
    days=self._window(who,a['device'],a['origin'],c['metric'],c['days'],now)   # all readings on disk up to 90 days (2026-11-22)
    rows=self.db.execute('SELECT at,end_at,value FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? ORDER BY at',(who.owner,a['device'],a['origin'],c['metric'],(now-timedelta(days=days)).isoformat())).fetchall()
    # Conflicting same-clock provider rows are not combined into invented values.
    points={};conflict=set()
    for r in rows:
     if r['at']in points and points[r['at']]!=(r['value'],r['end_at']):conflict.add(r['at'])
     points[r['at']]=(r['value'],r['end_at'])
    values=[{'measured_at':at,'measurement_end_at':v[1],'value':json.loads(v[0])}for at,v in points.items()if at not in conflict]
    metric='samsung_sdk_'+c['metric']
    snapshot_rows=self.db.execute('SELECT count(*) FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? AND at<?',(who.owner,a['device'],a['origin'],c['metric'],(stamp(c['observed'])-timedelta(days=c['days'])).isoformat(),c['observed'])).fetchone()[0]
    empty_proven=not snapshot_rows and stamp(c['observed'])>=now-timedelta(days=30)
    # Accepted empty coverage is evidence, not an absent/disconnected adapter.
    output.append({'metric':metric,'source_id':ident,'unit':METRICS[c['metric']][0],
      'time_basis':'measurement','coverage_days':days,'points':values,'previous_phone':bool(a['archived']),
      'complete':bool(c['complete'])and not conflict,'sync_observed_at':c['observed'],
      'reader_state':c['state'],'provenance_label':'Samsung Health Data SDK',
      'sync_state':'conflict_omitted'if conflict else'partial'if not c['complete']else'complete_empty'if empty_proven else'complete'})
   if cover:
    observed=max(c['observed']for c in cover);age=max(0,int((now-stamp(observed)).total_seconds()))
    selected=[s for s in output if s['source_id']==ident]
    has_values=any(s['points']for s in selected)
    partial=any(not s['complete']for s in selected)
    archived=a['archived']      # previous phone: shown, never flagged as an old sync (2026-11-22)
    sources.append({'id':ident,'label':('Previous phone' if archived else 'Phone')+' · Samsung Health Data SDK','archived':archived,
      'state':'archived'if archived else'stale'if age>3600 else'available'if has_values else'empty',
      'observed_at':observed,'last_sync_at':observed,'age_seconds':age,'stale_after_seconds':None if archived else 3600,
      'reason':'phone_snapshot_partial'if partial else'phone_snapshot_empty'if not has_values else None})
  # Sleep score is for the main sleep: Samsung also scores naps (e.g. 6 for an hour nap). Keep scores of sleeps of 3 h or more (2026-11-22).
  long_sleep={(s['source_id'],p['measured_at'])for s in output if s['metric']=='samsung_sdk_sleep_duration' for p in s['points']if p['value']>=10800}
  for s in output:
   if s['metric']=='samsung_sdk_sleep_score':s['points']=[p for p in s['points']if(s['source_id'],p['measured_at'])in long_sleep]
  # Sleep duration: one main sleep per night (wake-up day, Chicago). Samsung keeps one record per recording
  # device, so overlapping records are the same sleep (count once, longest); naps are separate shorter blocks.
  from zoneinfo import ZoneInfo
  zone=ZoneInfo('America/Chicago')
  for s in output:
   if s['metric']!='samsung_sdk_sleep_duration':continue
   blocks=[]
   for p in sorted(s['points'],key=lambda p:p['measured_at']):
    a,b=stamp(p['measured_at']),stamp(p['measurement_end_at']or p['measured_at'])
    if blocks and a<blocks[-1]['end']:
     blocks[-1]['end']=max(blocks[-1]['end'],b)
     if p['value']>blocks[-1]['point']['value']:blocks[-1]['point']=p
    else:blocks.append({'end':b,'point':p})
   nights={}
   for block in blocks:
    day=block['end'].astimezone(zone).date()
    if day not in nights or block['point']['value']>nights[day]['value']:nights[day]=block['point']
   s['points']=[nights[day]for day in sorted(nights)]
  return {'sources':sources,'series':output}


# Retained previous-phone history (2026-11-22): same helpers as the Health Connect store.
from .store import Store as _HCStore
SamsungStore._retain_others = _HCStore._retain_others
SamsungStore._unretain = _HCStore._unretain
SamsungStore._shown = _HCStore._shown
SamsungStore._window = _HCStore._window
