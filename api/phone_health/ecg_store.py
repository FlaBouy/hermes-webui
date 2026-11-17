"""Owner-scoped local Samsung CSV waveform intake; no clinical interpretation.

No network collection, HTTP upload or new identity is provided. Explicit local
intake discards patient/classification/clinical headers before private storage.
"""
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
import csv
import hashlib
import io
import json
import math
import os
from pathlib import Path
import re
import stat
import uuid

from .store import reject

DIRECTORY = 'ecg-waveforms-v1'
MAX_BYTES = 1024 * 1024
MAX_SAMPLES = 60000
MAX_RECORDINGS = 256
MAX_PAGE = 5000
HEX = re.compile(r'[0-9a-f]{64}')
LABELS = ['Name','Date of birth','Created time','Average heart rate',
          'Classification','Symptoms','Software version','Device','Sampling rate']


def _identifier(value):
    if not isinstance(value,str) or not HEX.fullmatch(value):
        reject('ecg_identifier_rejected',400)
    return value


def _private(fd,directory=False):
    info=os.fstat(fd)
    if (not (stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode))
            or info.st_uid!=os.getuid() or stat.S_IMODE(info.st_mode)&0o077):
        reject('ecg_private_store_rejected',503)
    return info


@contextmanager
def _base(path):
    # Reject symlinks at every component; retain checked descriptors through use.
    path=Path(path)
    if not path.is_absolute() or '..' in path.parts:reject('ecg_path_rejected',503)
    fd=os.open('/',os.O_RDONLY|os.O_DIRECTORY)
    try:
        for component in path.parts[1:]:
            new=os.open(component,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=fd)
            os.close(fd);fd=new
        _private(fd,True)
        yield fd
    finally:os.close(fd)


@contextmanager
def _child(parent,name,create=False):
    if create:
        try:os.mkdir(name,0o700,dir_fd=parent)
        except FileExistsError:pass
    fd=os.open(name,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
    try:
        _private(fd,True)
        yield fd
    finally:os.close(fd)


@contextmanager
def _owner(root,who,create=False):
    who.require()
    with _base(root) as base:
        with _child(base,DIRECTORY,create) as folder:
            with _child(folder,who.owner,create) as directory:
                yield directory


def _read(directory,name):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
    try:
        before=_private(fd)
        if before.st_size>4*MAX_BYTES:reject('ecg_file_bound_rejected',503)
        chunks=[];size=0
        while True:
            part=os.read(fd,min(65536,4*MAX_BYTES+1-size))
            if not part:break
            chunks.append(part);size+=len(part)
            if size>4*MAX_BYTES:reject('ecg_file_bound_rejected',503)
        after=os.fstat(fd)
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            reject('ecg_store_busy',503)
        return b''.join(chunks)
    finally:os.close(fd)


def _clock(value):
    if (not isinstance(value,str) or not re.fullmatch(
            r'\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})?',value)):
        reject('ecg_clock_rejected')
    try:dt=datetime.fromisoformat(value)
    except ValueError:reject('ecg_clock_rejected')
    if not 2000<=dt.year<=2100:reject('ecg_clock_rejected')
    if dt.tzinfo is None:
        return {'recorded_at':None,'recorded_local':dt.isoformat(),'time_basis':'timezone_unknown'}
    return {'recorded_at':dt.astimezone(timezone.utc).isoformat(),
            'recorded_local':None,'time_basis':'offset_provided'}


def parse_csv(raw):
    if not isinstance(raw,bytes) or not 0<len(raw)<=MAX_BYTES:reject('ecg_file_bound_rejected')
    try:
        text=raw.decode('utf-8-sig')
        if '\x00' in text:reject('ecg_csv_rejected')
        rows=list(csv.reader(io.StringIO(text,newline=''),strict=True))
    except (UnicodeError,csv.Error):reject('ecg_csv_rejected')
    if len(rows)<16 or len(rows)>MAX_SAMPLES+20:reject('ecg_sample_bound_rejected')
    if any(len(rows[i])!=2 or rows[i][0]!=label for i,label in enumerate(LABELS)):
        reject('ecg_format_rejected')
    blank=lambda row: all(not value.strip() for value in row)
    if (not blank(rows[9]) or not blank(rows[10]) or rows[11]!=['Lead','Lead I']
            or rows[12]!=['Unit','mV'] or not blank(rows[13])
            or rows[8][1].strip() not in ('500.000 Hz','500 Hz')):
        reject('ecg_technical_schema_rejected')
    data=rows[14:]
    while data and blank(data[-1]):data.pop()
    if not 2<=len(data)<=MAX_SAMPLES:reject('ecg_sample_bound_rejected')
    samples=[]
    for row in data:
        if len(row)!=1 or not re.fullmatch(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?',row[0].strip()):
            reject('ecg_sample_rejected')
        value=float(row[0])
        if not math.isfinite(value) or abs(value)>1e6:reject('ecg_sample_rejected')
        samples.append(value)
    return {'schema':'biggy.local-ecg-waveform.v1','id':hashlib.sha256(raw).hexdigest(),
            **_clock(rows[2][1].strip()),'sample_rate_hz':500,'unit':'mV','lead':'I',
            'samples':samples}


def _validate(value,recording):
    expected={'schema','id','recorded_at','recorded_local','time_basis','sample_rate_hz','unit','lead','samples','ingested_at'}
    qualified=isinstance(value,dict) and value.get('schema')=='biggy.local-ecg-waveform.v2'
    if not isinstance(value,dict) or set(value)!=(expected|{'clock_qualification'} if qualified else expected) or value['schema'] not in {'biggy.local-ecg-waveform.v1','biggy.local-ecg-waveform.v2'} or value['id']!=recording:
        reject('ecg_store_schema_rejected',503)
    if value['sample_rate_hz']!=500 or type(value['sample_rate_hz'])is not int or value['unit']!='mV' or value['lead']!='I':reject('ecg_store_schema_rejected',503)
    clock=_clock(value['recorded_at'] or value['recorded_local'])
    if any(value[k]!=v for k,v in clock.items()):reject('ecg_store_clock_rejected',503)
    ingested=_clock(value['ingested_at'])
    if ingested['time_basis']!='offset_provided':reject('ecg_store_clock_rejected',503)
    imported=datetime.fromisoformat(ingested['recorded_at'])
    if qualified and value['time_basis']!='timezone_unknown':
        reject('ecg_store_clock_rejected',503)
    if value['recorded_at']:
        if datetime.fromisoformat(value['recorded_at'])>=imported:reject('ecg_historical_clock_required')
    elif qualified:
        # An owner-exported local timestamp remains offset-unknown. Reject clocks
        # future even at the earliest possible UTC instant without storing an offset.
        if value['clock_qualification']!='owner_export_offset_unknown' or datetime.fromisoformat(
                value['recorded_local']).replace(tzinfo=timezone(timedelta(hours=14)))>=imported:
            reject('ecg_historical_clock_required')
    elif datetime.fromisoformat(value['recorded_local']).date()>=imported.date()-timedelta(days=1):
        reject('ecg_historical_clock_required')
    samples=value['samples']
    if (not isinstance(samples,list) or not 2<=len(samples)<=MAX_SAMPLES
            or any(type(v)not in(int,float) or not math.isfinite(v) or abs(v)>1e6 for v in samples)):
        reject('ecg_store_samples_rejected',503)
    return value


def _load(directory,recording):
    try:
        def pairs(items):
            result={}
            for key,value in items:
                if key in result:reject('ecg_store_schema_rejected',503)
                result[key]=value
            return result
        value=json.loads(_read(directory,recording+'.json'),object_pairs_hook=pairs,
                         parse_constant=lambda _:reject('ecg_store_schema_rejected',503))
    except (ValueError,UnicodeError,RecursionError):reject('ecg_store_schema_rejected',503)
    return _validate(value,recording)


def metadata(value):
    return {key:value[key] for key in ('id','recorded_at','recorded_local','time_basis','sample_rate_hz','unit','lead','ingested_at')} | {
        'label':'Samsung Health Monitor ECG','historical':True,
        'source_label':'Samsung Health Monitor CSV export','sample_count':len(value['samples']),
        'duration_seconds':(len(value['samples'])-1)/500,
        'view_path':'/api/biggy/health/phone/ecg/waveforms/'+value['id']}


def ingest(root,who,raw,*,now=None,qualified_export=False):
    """Local explicit operator action only; never exposed through HTTP."""
    who.require();value=parse_csv(raw);checked=now or datetime.now(timezone.utc)
    if checked.tzinfo is None:reject('ecg_ingest_clock_rejected')
    value['ingested_at']=checked.astimezone(timezone.utc).isoformat()
    if qualified_export and value['time_basis']=='timezone_unknown':
        value['schema']='biggy.local-ecg-waveform.v2'
        value['clock_qualification']='owner_export_offset_unknown'
    _validate(value,value['id'])
    with _owner(root,who,True) as directory:
        name=value['id']+'.json'
        try:
            previous=_load(directory,value['id'])
            return {'duplicate':True,'recording':metadata(previous)}
        except FileNotFoundError:pass
        if len(os.listdir(directory))>=MAX_RECORDINGS:reject('ecg_recording_bound_rejected',409)
        temporary='.'+uuid.uuid4().hex+'.tmp'
        fd=os.open(temporary,os.O_WRONLY|os.O_CREAT|os.O_EXCL|os.O_NOFOLLOW,0o600,dir_fd=directory)
        try:
            data=json.dumps(value,separators=(',',':'),allow_nan=False).encode()
            with os.fdopen(fd,'wb') as stream:
                stream.write(data);stream.flush();os.fsync(stream.fileno())
            try:os.link(temporary,name,src_dir_fd=directory,dst_dir_fd=directory,follow_symlinks=False)
            except FileExistsError:
                previous=_load(directory,value['id'])
                return {'duplicate':True,'recording':metadata(previous)}
            os.fsync(directory)
        finally:os.unlink(temporary,dir_fd=directory)
    return {'duplicate':False,'recording':metadata(value)}


def catalog(root,who):
    who.require()
    try:
        with _owner(root,who) as directory:
            names=os.listdir(directory)
            if len(names)>MAX_RECORDINGS:reject('ecg_recording_bound_rejected',503)
            # Atomic intake may stage a private owned temp while readers run.
            temporary=[name for name in names if re.fullmatch(r'\.[0-9a-f]{32}\.tmp',name)]
            for name in temporary:
                fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=directory)
                try:_private(fd)
                finally:os.close(fd)
            names=[name for name in names if name not in temporary]
            if any(not re.fullmatch(r'[0-9a-f]{64}\.json',name) for name in names):reject('ecg_store_schema_rejected',503)
            records=[metadata(_load(directory,name[:-5])) for name in names]
    except FileNotFoundError:return {'state':'empty','recordings':[]}
    # Sort within explicit clock bases; do not imply UTC/local comparability.
    records.sort(key=lambda r:(r['time_basis'],r['recorded_at'] or r['recorded_local'],r['id']),reverse=True)
    newest=max(records,key=lambda item:item['ingested_at'])['id'] if records else None
    return {'state':'available' if records else 'empty','recordings':records,'latest_imported_id':newest}


def waveform(root,who,recording,*,start=0,count=MAX_PAGE):
    who.require();_identifier(recording)
    if type(start)is not int or type(count)is not int or start<0 or not 1<=count<=MAX_PAGE:reject('ecg_page_bound_rejected')
    try:
        with _owner(root,who) as directory:value=_load(directory,recording)
    except FileNotFoundError:reject('ecg_recording_unavailable',404)
    if start>=len(value['samples']):reject('ecg_page_bound_rejected')
    samples=value['samples'][start:start+count]
    return {'recording':metadata(value),'start_sample':start,'sample_rate_hz':500,'unit':'mV',
            'samples':samples,'time_origin':'relative_seconds','has_more':start+len(samples)<len(value['samples'])}
