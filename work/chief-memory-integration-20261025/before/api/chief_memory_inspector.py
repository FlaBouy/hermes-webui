"""Authenticated read-only continuity inspector. No model, write or Chief send."""
from __future__ import annotations

import hashlib
import json
import os
import stat
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import parse_qs
from urllib.request import Request

RELEASE = 'chief-memory-20261025.1'
ROOT = Path('/Users/rick/Mounts/Z/DATA/Memory Stores')
FILES = {'readme': ('README.md', 'semantic'), 'index': ('INDEX.md', 'semantic'),
         'protocol': ('WORKER_PROTOCOL.md', 'semantic'),
         'handoff': ('CURRENT_HANDOFF.md', 'episodic'),
         'decisions': ('DECISIONS.md', 'decision'),
         'workspace-rag': ('projects/workspace-rag/STATUS.md', 'semantic')}
VIEWS = {'working', 'episodic', 'semantic', 'procedural', 'decision'}
MAX_FILE = 2_000_000
MAX_RESPONSE = 512_000


def now():
    return datetime.now(timezone.utc).isoformat()


def read_source(source_id, *, root=ROOT, start=1, end=25):
    if source_id not in FILES or type(start) is not int or type(end) is not int or not 1 <= start <= end or end-start >= 200:
        raise ValueError('invalid_source_or_range')
    relative, kind = FILES[source_id]
    base = Path(root).resolve()
    target = base / relative
    # Reject symlinks at each component, then hold the final descriptor while
    # hashing and extracting the same bytes. Paths never originate in a request.
    for part in [target, *list(target.parents)[:len(Path(relative).parts)-1]]:
        if part.is_symlink():
            return {'result': 'UNAVAILABLE', 'source_id': source_id, 'reason': 'source_link_refused'}
    try:
        fd = os.open(target, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'rb') as handle:
            before = os.fstat(handle.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_FILE:
                return {'result': 'UNAVAILABLE', 'source_id': source_id, 'reason': 'source_size_or_type'}
            data = handle.read(MAX_FILE+1)
            after = os.fstat(handle.fileno())
        if len(data)>MAX_FILE or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
            return {'result':'UNAVAILABLE','source_id':source_id,'reason':'source_changed_during_read'}
        lines=data.decode('utf-8-sig').splitlines()
        if start>len(lines):
            raise ValueError('invalid_range')
        return {'result':'OK','excerpt':'\n'.join(lines[start-1:end]),'action_authority':False,
            'citation':{'source_id':source_id,'uri':str(target),'sha256':hashlib.sha256(data).hexdigest(),
                'source_at':None,'observed_at':now(),'storage_modified_at':datetime.fromtimestamp(after.st_mtime,timezone.utc).isoformat(),
                'status':'UNKNOWN','authority':'UNKNOWN','freshness':'UNKNOWN','kind':kind,
                'lines':[start,min(end,len(lines))],'total_lines':len(lines),'superseded_by':[],
                'metadata_note':'Dated decisions may appear in this excerpt; per-claim authority and supersession have not been curated.'}}
    except (OSError,UnicodeError):
        return {'result':'UNAVAILABLE','source_id':source_id,'reason':'source_unreadable'}


def workspace_working():
    """Read using the existing Workspace owner-session bridge; never expose it."""
    from api import biggy_workspace_embed as embed
    origin=embed.load_upstream_origin()
    if not origin:
        return {'result':'UNAVAILABLE','complete':False,'reason':'workspace_not_configured'}
    try:
        token=embed._owner_session_token()
        request=Request(origin+'/api/v1/chief-coordination/snapshot',
            headers={'Cookie':'biggy_owner_session='+token,'Accept':'application/json'},method='GET')
        with embed._upstream_opener().open(request,timeout=8) as response:
            raw=response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:
            raise ValueError('snapshot_too_large')
        snapshot=json.loads(raw)
        if snapshot.get('schema')!='armory.lifecycle-view.v1' or not isinstance(snapshot.get('tasks'),list):
            raise ValueError('unsupported_snapshot')
        # Pass only the established read-only projection, never raw messages,
        # cookies, arbitrary upstream keys or alleged permission grants.
        keys=('task_id','revision','state','display_state','native_task_id','job_key',
              'worker_id','heartbeat_at','dependencies','evidence_refs','uncertain_request_ids','timestamp')
        tasks=[{key:row.get(key) for key in keys} for row in snapshot['tasks'][:50] if isinstance(row,dict)]
        observed=snapshot.get('observed_at')
        try:
            dt=datetime.fromisoformat(observed.replace('Z','+00:00'))
            if dt.tzinfo is None:raise ValueError('timezone')
            age=(datetime.now(timezone.utc)-dt).total_seconds()
            freshness='FRESH' if 0<=age<=300 else 'STALE_OR_FUTURE'
        except (ValueError,TypeError,AttributeError):freshness='UNKNOWN'
        return {'result':'OK','freshness':freshness,'complete':snapshot.get('truncated') is False,
            'action_authority':False,'snapshot':{'source':snapshot.get('source'),'observed_at':observed,
              'tasks':tasks,'workers':[],'live_acceptance':'unverified','truncated':snapshot.get('truncated',True)}}
    except HTTPError as error:
        return {'result':'UNAVAILABLE','complete':False,'reason':'workspace_snapshot_http_'+str(error.code)}
    except Exception:
        return {'result':'UNAVAILABLE','complete':False,'reason':'workspace_snapshot_unavailable'}


def snapshot(view, *, root=ROOT, working=workspace_working):
    if view not in VIEWS:
        raise ValueError('invalid_view')
    rows=[]
    if view=='working':
        return {'release':RELEASE,'observed_at':now(),'view':view,'working':working(),'read_only':True}
    if view=='procedural':
        # No adoption or skill installation is inferred from a source package.
        return {'release':RELEASE,'observed_at':now(),'view':view,'rows':[],
                'reason':'No adopted content-pinned Chief procedures are registered in this production reader.',
                'complete':False,'read_only':True}
    for sid,(_,kind) in FILES.items():
        if kind==view:rows.append(read_source(sid,root=root))
    return {'release':RELEASE,'observed_at':now(),'view':view,'rows':rows,'complete':False,'read_only':True}


def handle(handler,parsed,respond):
    from api.profiles import get_active_profile_name
    if get_active_profile_name()!='biggy':
        return respond(handler,{'error':'Biggy profile required'},status=403)
    if parsed.path=='/chief-memory/':
        payload=(Path(__file__).resolve().parents[1]/'static'/'chief-memory.html').read_bytes()
        handler.send_response(200);handler.send_header('Content-Type','text/html; charset=utf-8')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'self'; base-uri 'none'")
        handler.send_header('Content-Length',str(len(payload)));handler.end_headers();handler.wfile.write(payload)
        return True
    query=parse_qs(parsed.query,keep_blank_values=True)
    if any(len(v)!=1 for v in query.values()) or set(query)-{'view','source','start','end'}:
        return respond(handler,{'error':'Invalid inspector query'},status=400)
    try:
        if 'source' in query:
            value=read_source(query['source'][0],start=int(query.get('start',['1'])[0]),end=int(query.get('end',['25'])[0]))
        else:value=snapshot(query.get('view',['semantic'])[0])
        handler.send_response(200)
        payload=json.dumps(value,ensure_ascii=False,allow_nan=False).encode('utf-8')
        handler.send_header('Content-Type','application/json; charset=utf-8')
        handler.send_header('Cache-Control','no-store')
        handler.send_header('Content-Length',str(len(payload)));handler.end_headers();handler.wfile.write(payload)
        return True
    except (ValueError,TypeError):
        return respond(handler,{'error':'Invalid inspector query'},status=400)
