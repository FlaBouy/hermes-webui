"""Owner-authenticated bounded table from the same Health databases. No writes/export."""
from pathlib import Path
from datetime import datetime,timezone
import sqlite3,json,os,stat
from .store import reject,Refused

def _cuff_metadata(row):
 from .cuff_store import stored_record
 metadata,value,at=stored_record(row)
 return metadata

def snapshot(root,who,*,offset=0,limit=100):
 who.require()
 if type(offset)is not int or not 0<=offset<=60000 or type(limit)is not int or not 1<=limit<=100:reject('table_bound_rejected')
 rows=[];counts={};admitted_devices={}
 now=__import__('time').time();cutoff=datetime.fromtimestamp(now-30*86400,timezone.utc).isoformat()
 for kind,path in [('health_connect',Path(root)/'health.sqlite3'),('health_connect_cuff',Path(root)/'cuff-source-v1'/'health.sqlite3'),('samsung_health_data',Path(root)/'samsung-direct'/'samsung-health.sqlite3')]:
  if kind=='samsung_health_data'and os.environ.get('BIGGY_SAMSUNG_DIRECT_ENABLED')!='1':continue
  if not path.exists():continue
  # Read-only inspection of established private files. Never follow a parent/file alias.
  for p in [Path(root),path.parent,path]:
   st=p.lstat()
   if stat.S_ISLNK(st.st_mode)or st.st_uid!=os.getuid()or stat.S_IMODE(st.st_mode)&0o077:reject('private_store_unavailable',503)
  db=sqlite3.connect(path.as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
  try:
   db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
   # Retained previous-phone sources (2026-11-22) count as shown sources, exactly like active ones.
   has_retained=bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='retained'").fetchone())
   adm=('(SELECT owner,device,origin,metrics,expires,active FROM admission UNION ALL SELECT owner,device,origin,metrics,NULL,1 FROM retained r WHERE NOT EXISTS (SELECT 1 FROM admission x WHERE x.owner=r.owner AND x.device=r.device AND x.origin=r.origin AND x.active=1))'
        if has_retained else 'admission')
   if kind=='health_connect':
    admitted_devices={r[0]:r[1]for r in db.execute("SELECT device,epoch FROM admission WHERE owner=? AND origin='com.sec.android.app.shealth' AND active=1 AND (expires IS NULL OR expires>?) AND 'blood_pressure' IN (SELECT value FROM json_each(metrics))",(who.owner,now))}
   columns={r[1]for r in db.execute('PRAGMA table_info(samples)')}
   extra=',s.end_at'if'end_at'in columns else',NULL as end_at'
   extra+=',s.provider_device'if'provider_device'in columns else',NULL as provider_device'
   extra+=',s.unit'if'unit'in columns else',NULL as unit'
   extra+=',s.ingested'if'ingested'in columns else',NULL as ingested'
   extra+=',s.source_metadata'if'source_metadata'in columns else',NULL as source_metadata'
   # Only admitted active owner/device sources that also supply chart display.
   query=' FROM samples s JOIN '+adm+' a ON a.owner=s.owner AND a.device=s.device AND a.origin=s.origin WHERE s.owner=? AND a.active=1 AND (a.expires IS NULL OR a.expires>?) AND s.at>=? AND s.metric IN (SELECT value FROM json_each(a.metrics))'
   if kind=='health_connect_cuff':query+=" AND s.origin='com.quhwa.health' AND s.metric='blood_pressure'"
   counts[kind]=db.execute('SELECT count(*)'+query,(who.owner,now,cutoff)).fetchone()[0]
   for r in db.execute('SELECT s.device,s.origin,s.metric,s.rid,s.at,s.revision,s.value,a.metrics'+extra+query+' ORDER BY s.at DESC LIMIT ?',(who.owner,now,cutoff,offset+limit)):
    if r['metric']not in json.loads(r['metrics']):continue
    if r['at']<datetime.fromtimestamp(__import__('time').time()-30*86400,timezone.utc).isoformat():continue
    item={'transport':kind,'source_package':r['origin'],'device_binding':r['device'],'provider_device_id':r['provider_device'],'metric':r['metric'],'unit':r['unit']or('mmHg'if r['metric']=='blood_pressure'else'%'if r['metric']=='oxygen_saturation'else'bpm'),'measurement_at':r['at'],'measurement_end_at':r['end_at'],'ingested_at':datetime.fromtimestamp(r['ingested'],timezone.utc).isoformat()if r['ingested']is not None else None,'private_record_id':r['rid'],'revision':r['revision'],'value':json.loads(r['value']),'provenance':kind+' / '+r['origin']}
    if kind=='health_connect_cuff':item.update(_cuff_metadata(r))
    rows.append(item)
  except (sqlite3.Error,ValueError,TypeError,KeyError,OverflowError,Refused):
   if kind!='health_connect_cuff':raise
   rows=[r for r in rows if r['transport']!='health_connect_cuff'];counts.pop(kind,None)
  finally:db.close()
 rows.sort(key=lambda r:(r['measurement_at'],r['transport'],r['private_record_id']),reverse=True)
 from .ui_records import read,SOURCE
 observations,count=read(root,who,maximum=offset+limit,now=now,admitted_devices=admitted_devices)
 # Distinct groups: never compare displayed local time or capture time to a
 # clinical UTC measurement. Sightings first, then existing UTC records.
 rows=observations+rows
 if count:counts[SOURCE]=count
 return {'schema':'biggy.health-private-records.v1','rows':rows[offset:offset+limit],'offset':offset,'limit':limit,'has_more':len(rows)>offset+limit or sum(counts.values())>offset+limit,'source_counts':counts,'storage':'private_sqlite','legacy_ingestion_times':'Unknown where not previously recorded','spreadsheet_workbook':False}
