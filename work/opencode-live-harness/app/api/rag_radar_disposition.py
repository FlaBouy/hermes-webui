"""Reversible, version-bound owner radar decisions; never document readiness."""
from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import uuid

SCHEMA = 'argus.radar.dispositions.v1'
MAX_BYTES = 1024 * 1024
MAX_EVENTS = 4096

def state_root():
    return Path(os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')

def _empty():
    return {'schema':SCHEMA,'revision':0,'entries':{},'history':[],'operations':{}}

def _load(root):
    path=Path(root)/'radar-dispositions.json'
    try:
        fd=os.open(path,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    except FileNotFoundError:return _empty()
    with os.fdopen(fd,'rb') as stream:
        info=os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_size>MAX_BYTES:raise ValueError('Radar disposition state is unavailable')
        raw=stream.read(MAX_BYTES+1)
    if len(raw)>MAX_BYTES:raise ValueError('Radar disposition state exceeds capacity')
    value=json.loads(raw)
    if not isinstance(value,dict) or value.get('schema')!=SCHEMA or type(value.get('revision')) is not int or value['revision']<0:raise ValueError('Radar disposition state is unqualified')
    if not isinstance(value.get('entries'),dict) or not isinstance(value.get('history'),list) or not isinstance(value.get('operations'),dict) or len(value['history'])>MAX_EVENTS:raise ValueError('Radar disposition state is unqualified')
    for source,row in value['entries'].items():
        if not isinstance(source,str) or not isinstance(row,dict) or row.get('disposition') not in {'active','deferred'} or type(row.get('revision')) is not int or not isinstance(row.get('source_hash'),str) or not re.fullmatch('[a-f0-9]{64}',row['source_hash']):raise ValueError('Radar disposition row is unqualified')
    return value

def snapshot(root=None):
    try:
        x=_load(root or state_root())
        return {'available':True,'revision':x['revision'],'entries':x['entries']}
    except (OSError,ValueError,TypeError):
        # Invalid presentation decisions can never hide a genuine source hold.
        return {'available':False,'revision':None,'entries':{},'reason':'Radar disposition state unavailable; source holds remain active'}

def qualify(row, decisions):
    result=dict(row);source=result.get('source');entry=decisions.get('entries',{}).get(source,{})
    result['radar_disposition']='active';result['radar_disposition_revision']=entry.get('revision',0)
    if result.get('project_review_outcome') not in {'review_required','parked_owner_decision'}:return result
    if entry.get('disposition')=='deferred' and entry.get('source_hash')==result.get('review_source_hash') and result.get('review_version_qualified') is True:
        result.update(state='deferred',radar_disposition='deferred',radar_disposition_at=entry.get('at'),radar_disposition_note=entry.get('note',''))
    return result

@contextmanager
def _locked(root):
    import fcntl
    root=Path(root)
    if root.is_symlink() or not root.is_dir() or root.stat().st_uid!=os.getuid():raise ValueError('Owned radar state directory unavailable')
    fd=os.open(root/'radar-dispositions.lock',os.O_CREAT|os.O_RDWR|getattr(os,'O_NOFOLLOW',0),0o600)
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid():raise ValueError('Radar lock is unqualified')
        deadline=time.monotonic()+1
        while True:
            try:fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB);break
            except BlockingIOError:
                if time.monotonic()>=deadline:raise ValueError('Another radar decision is saving; retry shortly')
                time.sleep(.025)
        yield
    finally:
        fcntl.flock(fd,fcntl.LOCK_UN);os.close(fd)

def apply(source,action,*,source_hash,expected_revision,operation_id,note='',root=None,review=None):
    """Defer/restore one known held source; append a receipt without changing it."""
    if action not in {'defer','restore'}:raise ValueError('Unsupported radar disposition')
    if not isinstance(source,str) or not source or source.startswith('/') or '\\' in source or any(p in {'','.','..'} for p in source.split('/')):raise ValueError('Invalid source identity')
    if not isinstance(source_hash,str) or not re.fullmatch('[a-f0-9]{64}',source_hash):raise ValueError('Exact reviewed source hash required')
    if type(expected_revision) is not int or expected_revision<0:raise ValueError('Exact radar decision revision required')
    try:valid_operation=str(uuid.UUID(operation_id))==operation_id
    except (ValueError,TypeError,AttributeError):valid_operation=False
    if not valid_operation:raise ValueError('Canonical operation ID required')
    if not isinstance(note,str) or len(note)>400:raise ValueError('Decision note must be at most 400 characters')
    root=Path(root or state_root())
    if review is None:
        from api.rag_review_projection import review_snapshot
        review=review_snapshot(root)
    current=review.get('rows',{}).get(source,{})
    if not review.get('available') or current.get('outcome') not in {'review_required','parked_owner_decision'}:raise ValueError('Current source-review hold is required; refresh the radar')
    if current.get('review_source_hash')!=source_hash or current.get('review_version_qualified') is not True:raise ValueError('Source version changed or is unqualified; refresh the radar')
    request={'source':source,'action':action,'source_hash':source_hash,'expected_revision':expected_revision,'operation_id':operation_id,'note':note}
    fingerprint=hashlib.sha256(json.dumps(request,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    with _locked(root):
        data=_load(root);prior=data['operations'].get(operation_id)
        if prior:
            if prior['fingerprint']!=fingerprint:raise ValueError('Operation ID belongs to a different radar decision')
            return prior['receipt']
        entry=data['entries'].get(source,{})
        if entry.get('revision',0)!=expected_revision:raise ValueError('Radar decision changed; refresh before applying it')
        if len(data['history'])>=MAX_EVENTS:raise ValueError('Radar decision history is full; preserved evidence requires review')
        at=datetime.now(timezone.utc).isoformat();revision=expected_revision+1;disposition='deferred' if action=='defer' else 'active'
        record={'source_hash':source_hash,'disposition':disposition,'revision':revision,'at':at,'note':note}
        receipt={'ok':True,'source':source,'action':action,'radar_disposition':disposition,'source_hash':source_hash,'revision':revision,'operation_id':operation_id,'readiness_changed':False,'source_preserved':True,'queued':False,'at':at}
        data['revision']+=1;data['entries'][source]=record;data['history'].append({'sequence':data['revision'],'source':source,**record,'operation_id':operation_id})
        data['operations'][operation_id]={'fingerprint':fingerprint,'receipt':receipt}
        raw=json.dumps(data,indent=2).encode()
        if len(raw)>MAX_BYTES:raise ValueError('Radar decision history exceeds capacity; no evidence was removed')
        fd,temporary=tempfile.mkstemp(prefix='.radar-disposition-',dir=root)
        try:
            with os.fdopen(fd,'wb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
            os.replace(temporary,root/'radar-dispositions.json')
        finally:
            if os.path.exists(temporary):os.unlink(temporary)
        # Verify the persisted source record and operation receipt before reporting success.
        saved=_load(root)
        if saved['entries'].get(source)!=record or saved['operations'].get(operation_id,{}).get('receipt')!=receipt:raise ValueError('Radar decision readback did not match; refresh before retrying')
        return receipt
