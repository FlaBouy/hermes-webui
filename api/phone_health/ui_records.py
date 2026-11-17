"""Read-only screen sightings under the existing verified owner/device admission.

This reader never creates the association, upgrades authentication, or inserts
chart samples. An ADB provenance hash is not an authenticated device identity.
"""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import sqlite3
import stat

from .store import reject

SOURCE='samsung_health_ui_observation'
PACKAGE='com.sec.android.app.shealth'


def _private(fd, directory=False):
    s=os.fstat(fd)
    if (not (stat.S_ISDIR(s.st_mode) if directory else stat.S_ISREG(s.st_mode))
            or s.st_uid!=os.getuid() or stat.S_IMODE(s.st_mode)&0o077):
        reject('observation_private_store_rejected',503)
    return s


@contextmanager
def _directory(path, parent=None):
    fd=os.open(path,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW,dir_fd=parent)
    try:
        _private(fd,True)
        yield fd
    finally:os.close(fd)


def _read(parent,name,maximum):
    fd=os.open(name,os.O_RDONLY|os.O_NOFOLLOW,dir_fd=parent)
    try:
        before=_private(fd)
        if before.st_size>maximum:reject('observation_file_bound_rejected',503)
        chunks=[];size=0
        while True:
            part=os.read(fd,min(65536,maximum+1-size))
            if not part:break
            chunks.append(part);size+=len(part)
            if size>maximum:reject('observation_file_bound_rejected',503)
        after=os.fstat(fd)
        if (before.st_size,before.st_mtime_ns,before.st_ctime_ns)!=(after.st_size,after.st_mtime_ns,after.st_ctime_ns):
            reject('observation_store_busy',503)
        return b''.join(chunks)
    finally:os.close(fd)


def read(root,who,*,maximum,now,admitted_devices):
    """Return up to maximum sightings and total count. No identity from HTTP input."""
    who.require()
    if not admitted_devices:return [],0
    try:
        with _directory(root)as parent:
            with _directory('ui-observations-staged',parent)as directory:
                # SQLite commits in DELETE mode. Do not copy an in-flight image.
                for sidecar in ('ui-observations-staged.sqlite3-journal','ui-observations-staged.sqlite3-wal'):
                    try:os.stat(sidecar,dir_fd=directory,follow_symlinks=False)
                    except FileNotFoundError:continue
                    reject('observation_store_busy',503)
                rawdb=_read(directory,'ui-observations-staged.sqlite3',16*1024*1024)
        db=sqlite3.connect(':memory:');db.row_factory=sqlite3.Row
        try:
            db.deserialize(rawdb);del rawdb
            db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
            if db.execute('PRAGMA quick_check').fetchone()[0]!='ok':reject('observation_store_rejected',503)
            if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='verified_captures'").fetchone():return [],0
            cutoff=datetime.fromtimestamp(now-29*86400,timezone.utc)
            selected=' OR '.join('(v.device=? AND v.admission_epoch=?)'for _ in admitted_devices)
            query=f''' FROM observations o JOIN captures c ON c.id=o.capture_id
                JOIN verified_captures v ON v.capture_id=c.id AND v.adb_provenance_sha256=c.binding_digest
                WHERE v.owner=? AND ({selected}) AND c.source_kind=? AND c.app=?
                AND c.captured_at>=? AND c.captured_at<=? AND c.displayed_date>=?
                AND o.utc_measurement_at IS NULL AND o.timezone_name IS NULL AND o.offset_minutes IS NULL
                AND o.state='observed_local_offset_unknown' AND o.metric='blood_pressure' AND o.unit='mmHg' '''
            pairs=[item for device,epoch in sorted(admitted_devices.items()) for item in (device,epoch)]
            args=[who.owner,*pairs,SOURCE,PACKAGE,cutoff.isoformat(),
                  datetime.fromtimestamp(now,timezone.utc).isoformat(),cutoff.date().isoformat()]
            count=db.execute('SELECT count(*)'+query,args).fetchone()[0]
            rows=[]
            for r in db.execute('SELECT o.*,c.captured_at,c.app,c.app_version,v.device,COUNT(*) OVER(PARTITION BY o.fingerprint) AS sightings'+query+' ORDER BY c.captured_at DESC,o.row_ordinal,o.id LIMIT ?',[*args,maximum]):
                value=json.loads(r['value'])
                if (set(value)!={'systolic','diastolic'}or any(type(v)not in(int,float)or not 1<=v<=500 for v in value.values())
                        or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}',r['displayed_local'])
                        or len(r['displayed_source'])>512):reject('observation_row_rejected',503)
                datetime.fromisoformat(r['displayed_local'])
                rows.append({'transport':SOURCE,'source_package':r['app'],'device_binding':r['device'],
                    'provider_device_id':None,'metric':'blood_pressure','unit':'mmHg','value':value,
                    'measurement_at':None,'measurement_end_at':None,'ingested_at':r['captured_at'],
                    'private_record_id':None,'revision':None,'observation_id':r['id'],
                    'displayed_local_datetime':r['displayed_local'],'displayed_source':r['displayed_source'],
                    'timezone':None,'offset_minutes':None,'time_precision':'minute',
                    'record_identity':'observation_sighting_only','charts_eligible':False,
                    'same_display_fingerprint_sightings':r['sightings'],
                    'provenance':SOURCE+' / '+r['app'],'state':r['state']})
            return rows,count
        finally:db.close()
    except FileNotFoundError:return [],0
    except (OSError,ValueError,TypeError,KeyError,sqlite3.Error):
        reject('observation_store_unavailable',503)
