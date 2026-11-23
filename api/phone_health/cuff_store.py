"""Separate, explicitly chosen 1byone BP source. No collection or identity creation.

The host supplies the same authenticated owner/device identity as legacy Health.
Use only in a separate cuff-source directory; legacy Samsung tables are untouched.
No chart series is admitted before actual source qualification and review.
"""
from datetime import timedelta
from pathlib import Path
import json,math,uuid,os,stat
from .store import Store,canonical,digest,fields,reject,stamp,uid,READ_STATES,Refused

ORIGIN='com.quhwa.health'
SCHEMA='biggy.phone-health-cuff-export.v1'
METRIC='blood_pressure'
BASE_ROW={'transport','origin_package','metric','provider_record_id','revision','measured_at','unit','value'}
META_ROW={'original_offset_seconds','provider_device','recording_method'}

def record_metadata(row):
    offset=row['original_offset_seconds']
    if offset is not None and (type(offset)is not int or not -64800<=offset<=64800):reject('cuff_offset_rejected')
    method=row['recording_method']
    if type(method)is not int or method not in {0,1,2,3}:reject('cuff_recording_method_rejected')
    device=row['provider_device']
    if device is not None:
        fields(device,{'manufacturer','model','type'})
        if any(device[k]is not None and(not isinstance(device[k],str)or not 0<=len(device[k])<=200 or any(ord(c)<32 for c in device[k]))for k in ('manufacturer','model')):reject('cuff_device_metadata_rejected')
        if type(device['type'])is not int or not 0<=device['type']<=8:reject('cuff_device_metadata_rejected')
    return {'original_offset_seconds':offset,'provider_device':device,'recording_method':method,
            'source_type':'owner_reported_physical_bp_cuff','revision_basis':'health_connect_last_modified_epoch_ms','calibration_event':None}

def stored_record(row):
    # Recheck private row shape so a corrupt cuff row cannot invalidate another
    # source's complete Health history or owner-private table response.
    metadata=json.loads(row['source_metadata'])
    fields(metadata,{'original_offset_seconds','provider_device','recording_method','source_type','revision_basis','calibration_event'})
    if record_metadata(metadata)!=metadata:reject('stored_cuff_metadata_unqualified')
    value=json.loads(row['value']);at=stamp(row['at'])
    if(row['unit']!='mmHg'or not isinstance(row['rid'],str)or not 1<=len(row['rid'])<=512
       or type(row['revision'])is not int or not 0<=row['revision']<=2**53-1
       or not isinstance(value,dict)or set(value)!={'systolic','diastolic'}
       or any(type(v)not in(int,float)or not math.isfinite(v)or not 1<=v<=500 for v in value.values())):reject('stored_cuff_record_unqualified')
    return metadata,value,at

def validate_export(export,now):
    fields(export,{'schema','transport','origin_package','metric','window_days','start','end','complete','state','rows'})
    if(export['schema']!=SCHEMA or export['transport']!='health_connect' or export['origin_package']!=ORIGIN
       or export['metric']!=METRIC or type(export['window_days'])is not int or export['window_days']not in {7,30}
       or type(export['complete'])is not bool or export['state']not in READ_STATES
       or export['complete']!=(export['state']=='read_complete')):reject('cuff_export_contract_rejected')
    start,end=stamp(export['start']),stamp(export['end'])
    if abs((end-start).total_seconds()-export['window_days']*86400)>1 or not 0<=(now-end).total_seconds()<=300:reject('snapshot_window_rejected')
    if not isinstance(export['rows'],list)or len(export['rows'])>5000:reject('sample_bound_rejected')
    validated={}
    for row in export['rows']:
        fields(row,BASE_ROW|META_ROW)
        if(row['transport']!='health_connect' or row['origin_package']!=ORIGIN or row['metric']!=METRIC or row['unit']!='mmHg'):reject('mixed_source_rejected')
        at=stamp(row['measured_at']);rid=row['provider_record_id'];revision=row['revision'];value=row['value']
        if(not start<=at<end or not isinstance(rid,str)or not 1<=len(rid)<=512
           or type(revision)is not int or not 0<=revision<=2**53-1):reject('sample_identity_time_rejected')
        if(not isinstance(value,dict)or set(value)!={'systolic','diastolic'}
           or any(type(v)not in(int,float)or not math.isfinite(v)or not 1<=v<=500 for v in value.values())):reject('paired_bp_required')
        metadata=record_metadata(row);key=(rid,at.isoformat());item=(revision,canonical(value),canonical(metadata))
        prior=validated.get(key)
        if prior and prior[0]==revision and prior!=item:reject('conflicting_revision')
        if not prior or prior[0]<revision:validated[key]=item
    return start,end,validated

class CuffStore(Store):
    def __init__(self,root):
        # Reserved sibling directory: never migrate/open the legacy Samsung DB.
        root=Path(root)
        if root.name!='cuff-source-v1':reject('separate_cuff_store_required',503)
        parent=root.parent
        if parent.is_symlink():reject('private_store_unavailable',503)
        parent.mkdir(mode=0o700,parents=False,exist_ok=True)
        info=parent.stat()
        if info.st_uid!=os.getuid()or stat.S_IMODE(info.st_mode)&0o077:reject('private_store_unavailable',503)
        try:super().__init__(root)
        except BaseException:
            if getattr(self,'db',None) is not None:self.db.close()
            raise
        self.db.execute('CREATE TABLE IF NOT EXISTS cuff_source_context(owner TEXT,device TEXT,epoch TEXT,calibration_reference INTEGER,PRIMARY KEY(owner,device,epoch))')
        if 'source_metadata'not in {r[1]for r in self.db.execute('PRAGMA table_info(samples)')}:
            self.db.execute('ALTER TABLE samples ADD COLUMN source_metadata TEXT')
    def consent(self,who,data,now):
        who.require(True);fields(data,{'origin_package','metrics','purpose_accepted','calibration_reference_for_watch'})
        if(data['origin_package']!=ORIGIN or data['metrics']!=[METRIC]or data['purpose_accepted']is not True
           or type(data['calibration_reference_for_watch'])is not bool):reject('explicit_cuff_bp_purpose_required',403)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            self._rate(who,now);epoch=str(uuid.uuid4())
            self._retain_others(who,ORIGIN)       # previous phone's cuff readings stay on the charts (2026-11-22)
            self.db.execute('UPDATE admission SET active=0 WHERE owner=? AND origin=?',(who.owner,ORIGIN))
            self.db.execute('INSERT OR REPLACE INTO admission VALUES(?,?,?,?,?,?,1)',(who.owner,who.device,epoch,ORIGIN,canonical([METRIC]),None))
            self._unretain(who)
            self.db.execute('INSERT INTO cuff_source_context VALUES(?,?,?,?)',(who.owner,who.device,epoch,int(data['calibration_reference_for_watch'])))
            self.db.execute('COMMIT')
            return {'admission_epoch':epoch,'expires_at':None,'admission_mode':'until_revoked','metrics':[METRIC],
                    'origin_package':ORIGIN,'source_type':'owner_reported_physical_bp_cuff',
                    'calibration_reference_for_watch':data['calibration_reference_for_watch'],
                    'calibration_event':None,'platform_grant_verified_by_server':False}
        except BaseException:self.db.execute('ROLLBACK');raise
    def revoke(self,who,data,now):
        who.require(True);fields(data,{'admission_epoch','delete_data'});uid(data['admission_epoch'])
        if type(data['delete_data'])is not bool:reject('schema_rejected')
        self.db.execute('BEGIN IMMEDIATE')
        try:
            row=self.db.execute('SELECT epoch FROM admission WHERE owner=? AND device=?',(who.owner,who.device)).fetchone()
            if not row or row['epoch']!=data['admission_epoch']:reject('health_admission_unavailable',403)
            self.db.execute('UPDATE admission SET active=0 WHERE owner=? AND device=?',(who.owner,who.device))
            self._unretain(who)
            if data['delete_data']:
                for table in ('samples','coverage','batches','cuff_source_context'):
                    self.db.execute('DELETE FROM '+table+' WHERE owner=? AND device=?',(who.owner,who.device))
            self.db.execute('COMMIT');return {'revoked':True,'data_deleted':data['delete_data']}
        except BaseException:self.db.execute('ROLLBACK');raise
    def ingest(self,who,data,now):
        who.require(True)
        retain=isinstance(data,dict) and 'retain_unseen' in data
        fields(data,{'batch_id','admission_epoch','export','retain_unseen'} if retain else {'batch_id','admission_epoch','export'})
        batch=uid(data['batch_id'])
        if retain and (data['retain_unseen'] is not True or not isinstance(data['export'],dict) or
                       data['export'].get('complete') is not True):
            reject('automatic_cuff_scope_rejected')
        start,end,validated=validate_export(data['export'],now);fingerprint=digest(canonical(data))
        self.db.execute('BEGIN IMMEDIATE')
        try:
            admitted=self._admit(who,data['admission_epoch'],now)
            context=self.db.execute('SELECT calibration_reference FROM cuff_source_context WHERE owner=? AND device=? AND epoch=?',(who.owner,who.device,admitted['epoch'])).fetchone()
            if admitted['origin']!=ORIGIN or json.loads(admitted['metrics'])!=[METRIC]or context is None:reject('unadmitted_source_metric',403)
            prior=self.db.execute('SELECT fingerprint FROM batches WHERE owner=? AND device=? AND batch=?',(who.owner,who.device,batch)).fetchone()
            if prior:
                if prior['fingerprint']!=fingerprint:reject('batch_identity_conflict',409)
                self.db.execute('COMMIT');return {'accepted':True,'duplicate':True,'sample_count':len(validated),'complete':data['export']['complete']}
            self._rate(who,now)
            cov=self.db.execute('SELECT observed,days FROM coverage WHERE owner=? AND device=? AND origin=? AND metric=?',(who.owner,who.device,ORIGIN,METRIC)).fetchone()
            if cov and stamp(cov['observed'])>end:reject('older_snapshot_rejected',409)
            if retain and cov and cov['days']!=data['export']['window_days']:reject('automatic_health_window_changed',409)
            for(rid,at),(revision,value,metadata)in validated.items():
                prior=self.db.execute('SELECT revision,value,source_metadata FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND rid=? AND at=?',(who.owner,who.device,ORIGIN,METRIC,rid,at)).fetchone()
                if prior and(prior['revision']>revision or(prior['revision']==revision and(prior['value']!=value or prior['source_metadata']!=metadata))):reject('stored_revision_conflict',409)
            if data['export']['complete'] and not retain:
                self.db.execute('DELETE FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? AND at<?',(who.owner,who.device,ORIGIN,METRIC,start.isoformat(),end.isoformat()))
            for(rid,at),(revision,value,metadata)in validated.items():
                self.db.execute('INSERT INTO samples(owner,device,origin,metric,rid,at,revision,value,ingested,unit,source_metadata)VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(owner,device,origin,metric,rid,at)DO UPDATE SET revision=excluded.revision,value=excluded.value,ingested=excluded.ingested,unit=excluded.unit,source_metadata=excluded.source_metadata WHERE excluded.revision>=samples.revision',(who.owner,who.device,ORIGIN,METRIC,rid,at,revision,value,now.timestamp(),'mmHg',metadata))
            if not retain:self.db.execute('DELETE FROM samples WHERE owner=? AND at<? AND NOT EXISTS (SELECT 1 FROM retained r WHERE r.owner=samples.owner AND r.device=samples.device AND r.origin=samples.origin)',(who.owner,(now-timedelta(days=90)).isoformat()))  # previous phone kept (2026-11-22)
            if self.db.execute('SELECT count(*) FROM samples WHERE owner=?',(who.owner,)).fetchone()[0]>30000:reject('owner_storage_bound',429)
            self.db.execute('INSERT OR REPLACE INTO coverage VALUES(?,?,?,?,?,?,?,?)',(who.owner,who.device,ORIGIN,METRIC,end.isoformat(),data['export']['window_days'],int(data['export']['complete']),data['export']['state']))
            self.db.execute('INSERT INTO batches VALUES(?,?,?,?,?)',(who.owner,who.device,batch,fingerprint,now.timestamp()))
            self.db.execute('DELETE FROM batches WHERE owner=? AND received<?',(who.owner,now.timestamp()-86400))
            self.db.execute('COMMIT')
            return {'accepted':True,'duplicate':False,'sample_count':len(validated),'complete':data['export']['complete'],
                    'source_type':'owner_reported_physical_bp_cuff','qualification_state':'validated_source_record_metadata'if validated else'no_qualified_records'}
        except BaseException:self.db.execute('ROLLBACK');raise
    def display(self,who,now):
        # UTC measurement Instants, not inferred local clocks. Exact IDs stay in
        # private records; colliding clocks are withheld, never deduped/averaged.
        who.require();sources=[];series=[]
        for admission in self._shown(who,now,ORIGIN):
            device=admission['device'];ident='phone_cuff_hc_'+digest(device+ORIGIN)[:12]
            coverage=self.db.execute('SELECT * FROM coverage WHERE owner=? AND device=? AND origin=? AND metric=?',(who.owner,device,ORIGIN,METRIC)).fetchone()
            if not coverage:continue
            days=self._window(who,device,ORIGIN,METRIC,coverage['days'],now)   # all readings on disk up to 90 days (2026-11-22)
            rows=self.db.execute('SELECT * FROM samples WHERE owner=? AND device=? AND origin=? AND metric=? AND at>=? ORDER BY at,rid',(who.owner,device,ORIGIN,METRIC,(now-timedelta(days=days)).isoformat())).fetchall()
            clocks={};metadata_missing=0;offset_unknown=0;manual=0;unknown_method=0
            for row in rows:
                try:
                    m,value,at=stored_record(row)
                    if not now-timedelta(days=coverage['days'])<=at<=now or at>=stamp(coverage['observed']):raise ValueError()
                    offset_unknown+=m['original_offset_seconds']is None;manual+=m['recording_method']==3;unknown_method+=m['recording_method']==0
                except (TypeError,ValueError,KeyError,OverflowError,Refused):metadata_missing+=1;continue
                item=dict(row);item['_qualified_value']=value
                clocks.setdefault(at.isoformat(),[]).append(item)
            collision=any(len(items)>1 for items in clocks.values())
            points=[{'measured_at':at,'value':items[0]['_qualified_value']}for at,items in clocks.items()if len(items)==1]
            complete=bool(coverage['complete'])and not collision and not metadata_missing
            state='conflict_omitted'if collision or metadata_missing else'partial'if not complete else'complete_empty'if not rows else'complete'
            context=self.db.execute('SELECT calibration_reference FROM cuff_source_context WHERE owner=? AND device=? AND epoch=?',(who.owner,device,admission['epoch'])).fetchone()
            age=max(0,int((now-stamp(coverage['observed'])).total_seconds()))
            archived=admission['archived']     # previous phone: shown, never flagged as an old sync (2026-11-22)
            sources.append({'id':ident,'label':('Previous phone' if archived else 'Phone')+' · 1byone Health · cuff source (owner reported)',
                'state':'archived'if archived else'stale'if age>3600 else'available'if points else'empty','archived':archived,
                'observed_at':coverage['observed'],'last_sync_at':coverage['observed'],'age_seconds':age,'stale_after_seconds':None if archived else 3600,
                'reason':'cuff_clock_collision_or_metadata_omitted'if collision or metadata_missing else'phone_snapshot_partial'if not complete else'phone_snapshot_empty'if not rows else None})
            series.append({'metric':METRIC,'source_id':ident,'origin_package':ORIGIN,'unit':'mmHg','time_basis':'measurement',
                'coverage_days':days,'previous_phone':bool(admission['archived']),'points':points,'complete':complete,'sync_observed_at':coverage['observed'],
                'reader_state':coverage['state'],'sync_state':state,'provenance_label':'1byone Health via Health Connect',
                'source_type':'owner_reported_physical_bp_cuff','calibration_reference_for_watch':bool(context and context[0]),
                'calibration_event':None,'original_offset_unknown_count':offset_unknown,'manual_entry_count':manual,'recording_method_unknown_count':unknown_method,
                'clock_collision_record_count':sum(len(items)for items in clocks.values()if len(items)>1),'metadata_omitted_count':metadata_missing,
                'qualification_state':'validated_source_record_metadata'if clocks else'no_qualified_records',
                'revision_basis':'health_connect_last_modified_epoch_ms','charts_eligible':True,'clock_note':'Chart uses recorded UTC Instants; original local offsets may be unknown. Manual/unknown recording methods do not prove device capture.'})
        return {'sources':sources,'series':series}
