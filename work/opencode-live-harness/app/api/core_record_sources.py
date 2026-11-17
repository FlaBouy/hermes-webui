"""Read-only canonical task tools. Core chooses the source; callers never infer it."""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from api.pa_planner_passive_cache import _safe_path


@dataclass(frozen=True)
class RecordSourceBinding:
    # These values come from authenticated server configuration, never the model.
    namespace: str
    profile: str
    session_id: str
    database: Path
    qualified: bool


def _authorize(action, arg1, arg2, dbname, trigger):
    if action == sqlite3.SQLITE_PRAGMA:
        return sqlite3.SQLITE_OK if arg1 == 'table_info' and arg2 in {'tasks','notes','folders','operations'} else sqlite3.SQLITE_DENY
    return sqlite3.SQLITE_OK if action in {
        sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION,
        sqlite3.SQLITE_TRANSACTION} else sqlite3.SQLITE_DENY


def read_records(binding: RecordSourceBinding, request: dict, *, verify_disposition: Callable, clock=None):
    """Execute a qualified Core read against existing Office Planner or Workspace.

    No constructor, mkdir, DDL, mutation, NLP source selection, title matching or
    model call. The server's verifier must correlate the disposition with its
    existing native journal before this tool opens a source. WAL requires a
    separately qualified consistent snapshot; it is never ignored as immutable.
    """
    if (not isinstance(binding, RecordSourceBinding) or binding.qualified is not True
            or binding.namespace not in {'office_planner', 'workspace_task','biggy_notes'}
            or not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', binding.profile)
            or not binding.session_id):
        raise ValueError('record_source_binding_unqualified')
    allowed = {'request_id', 'session_id', 'profile', 'namespace', 'operation_id',
               'record_id', 'expected_revision', 'limit', 'status'}
    if (not isinstance(request, dict) or set(request)-allowed
            or any(request.get(k) != getattr(binding, k) for k in ['namespace', 'profile', 'session_id'])
            or any(not isinstance(request.get(k), str) or not request[k].strip() for k in ['request_id','operation_id'])
            or not callable(verify_disposition)):
        raise ValueError('record_request_binding_invalid')
    limit = request.get('limit', 50)
    if type(limit) is not int or not 1 <= limit <= 100:
        raise ValueError('record_limit_invalid')
    ident = request.get('record_id')
    revision = request.get('expected_revision')
    if ident is not None and (not isinstance(ident, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', ident)
                             or type(revision) is not int or not 1 <= revision <= 9007199254740991):
        raise ValueError('record_identity_revision_required')
    if ident is None and revision is not None:
        raise ValueError('record_identity_revision_required')
    status = request.get('status')
    if status is not None and (not isinstance(status, str) or len(status)>40):
        raise ValueError('record_status_invalid')
    if verify_disposition(dict(request)) is not True:
        raise ValueError('record_disposition_unverified')
    path = binding.database
    _safe_path(path)
    before = path.stat()
    if not path.is_file() or before.st_size > 64 * 1024 * 1024:
        raise ValueError('record_database_invalid')
    with path.open('rb') as handle:
        header = handle.read(100)
    if header[:16] != b'SQLite format 3\x00' or header[18:20] != b'\x01\x01':
        raise ValueError('record_snapshot_required')
    with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True,timeout=.25)) as db:
        db.execute('PRAGMA query_only=ON')
        db.execute('PRAGMA trusted_schema=OFF')
        db.set_authorizer(_authorize)
        db.execute('BEGIN')
        table='notes' if binding.namespace=='biggy_notes' else 'tasks'
        if db.execute("SELECT type FROM sqlite_master WHERE name=?",(table,)).fetchone() != ('table',):
            raise ValueError('record_schema_unqualified')
        columns = {row[1] for row in db.execute('PRAGMA table_info('+table+')')}
        if binding.namespace in {'office_planner','biggy_notes'}:
            if columns != ({'id','payload'} if binding.namespace=='biggy_notes' else {'id','payload','parent'}):
                raise ValueError('record_schema_unqualified')
            sql = 'SELECT id,payload FROM '+table + (' WHERE id=?' if ident else '') + ' ORDER BY id LIMIT ?'
            if binding.namespace=='biggy_notes':
                sql='SELECT id,payload FROM notes'+(' WHERE id=?' if ident else '')+' ORDER BY id'
                params=[ident] if ident else []
            else:
                params = ([ident] if ident else [])+[limit+1]
            rows=[];bounded=False
            for dbid, raw in db.execute(sql, params):
                if not isinstance(raw,str) or len(raw.encode())>(600000 if binding.namespace=='biggy_notes' else 32768):
                    raise ValueError('record_payload_invalid')
                row=json.loads(raw)
                if not isinstance(row,dict) or row.get('id') != dbid:
                    raise ValueError('record_payload_identity_mismatch')
                if binding.namespace=='biggy_notes':
                    row.update(status='trashed' if row.get('deleted_at') else 'active',source='Biggy Notes')
                    if row['status']=='trashed' and status!='trashed': continue
                    if status is not None and row['status']!=status: continue
                    if len(rows)>=limit+1 or sum(len(json.dumps(x,ensure_ascii=False).encode()) for x in rows)+len(raw.encode())>1500000:
                        bounded=True;break
                    rows.append(row);continue
                rows.append({k:row.get(k) for k in ['id','title','status','priority','notes','source','waiting_on',
                            'project','review_project_id','due','timezone','created','updated','version']})
        else:
            fields=['id','project_id','title','status','priority','notes','revision','created_at','updated_at','provenance','source_key']
            required=set(fields+['deleted_at'])
            if not required <= columns:
                raise ValueError('record_schema_unqualified')
            sql='SELECT '+','.join(fields)+' FROM tasks WHERE deleted_at IS NULL'+(' AND id=?' if ident else '')+' ORDER BY id LIMIT ?'
            rows=[dict(zip(fields,row,strict=True)) for row in db.execute(sql,([ident] if ident else [])+[limit+1])]
        complete=len(rows)<=limit and not locals().get("bounded",False)
        rows=rows[:limit]
        for row in rows:
            if (not isinstance(row.get('id'),str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}',row['id'])
                    or len(json.dumps(row,ensure_ascii=False).encode())>(600000 if binding.namespace=='biggy_notes' else 32768)):
                raise ValueError('record_row_bounds_invalid')
            native_revision=row.get('version' if binding.namespace in {'office_planner','biggy_notes'} else 'revision')
            if (type(native_revision) is not int or not 1<=native_revision<=9007199254740991
                    or not isinstance(row.get('title'),str) or not isinstance(row.get('status'),str)):
                raise ValueError('record_revision_or_fields_unqualified')
            if ident and native_revision != revision:
                raise ValueError('record_revision_conflict')
            row['source_id']=f'{binding.namespace}:{binding.profile}:{row["id"]}'
            row['record_revision']=native_revision
            # A waiting task is not an owner approval proposal.
            row['owner_approval_state']='unqualified'
        if ident and not rows:
            raise ValueError('record_not_found')
        if status is not None:
            rows=[row for row in rows if row['status']==status]
        observed=(clock or (lambda:datetime.now(timezone.utc)))()
        if not isinstance(observed,datetime) or observed.tzinfo is None:
            raise ValueError('record_clock_unqualified')
        after=path.stat()
        if (before.st_dev,before.st_ino)!=(after.st_dev,after.st_ino):
            raise ValueError('record_database_identity_changed')
    packet={'schema':'core.canonical-record-read.v1','namespace':binding.namespace,'profile':binding.profile,
            'session_id':binding.session_id,'request_id':request['request_id'],'operation_id':request['operation_id'],
            'source_observed_at':observed.astimezone(timezone.utc).isoformat(),'complete':complete,
            'rows':rows,'gaps':[] if complete else ['row_limit'],
            'owner_approval_coverage':'not_an_approval_queue'}
    packet['source_revision']=hashlib.sha256(json.dumps(rows,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
    return packet
