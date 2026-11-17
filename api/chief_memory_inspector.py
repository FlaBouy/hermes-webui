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

RELEASE = 'chief-memory-20261025.2'
ROOT = Path('/Users/rick/Mounts/Z/DATA/Memory Stores')
FILES = {'readme': ('README.md', 'semantic'), 'index': ('INDEX.md', 'semantic'),
         'protocol': ('WORKER_PROTOCOL.md', 'semantic'),
         'handoff': ('CURRENT_HANDOFF.md', 'episodic'),
         'decisions': ('DECISIONS.md', 'decision'),
         'workspace-rag': ('projects/workspace-rag/STATUS.md', 'semantic')}
VIEWS = {'working', 'episodic', 'semantic', 'procedural', 'decision', 'index', 'library'}
MAX_FILE = 2_000_000
MAX_RESPONSE = 512_000


def now():
    return datetime.now(timezone.utc).isoformat()


def source_blob(source_id, root):
    """One descriptor for full canonical search; no path comes from a request."""
    relative, _ = FILES[source_id]
    target = Path(root).resolve() / relative
    for part in [target, *list(target.parents)[:len(Path(relative).parts)-1]]:
        if part.is_symlink():
            raise ValueError('source_link_refused')
    fd = os.open(target, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
    with os.fdopen(fd, 'rb') as handle:
        before = os.fstat(handle.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size > MAX_FILE:
            raise ValueError('source_size_or_type')
        data = handle.read(MAX_FILE+1)
        after = os.fstat(handle.fileno())
    if len(data)>MAX_FILE or (before.st_size,before.st_mtime_ns)!=(after.st_size,after.st_mtime_ns):
        raise ValueError('source_changed_during_read')
    return data, str(target), after.st_mtime


def search(query, *, root=ROOT):
    """Use the POC broker against a bounded, coherent canonical-byte snapshot."""
    import re
    from api.chief_memory_broker import Broker, Source, Status
    if not isinstance(query, str) or not 1 <= len(query.strip()) <= 1000:
        raise ValueError('bounded_query_required')
    blobs, sources, errors = {}, [], []
    for sid, (_, kind) in FILES.items():
        try:
            data, uri, modified = source_blob(sid, root)
            data.decode('utf-8-sig')
            blobs[sid] = (data, modified)
            sources.append(Source(sid, uri, hashlib.sha256(data).hexdigest(), None,
                'UNKNOWN', Status.UNKNOWN, sid, kind=kind))
        except (OSError, ValueError, UnicodeError):
            errors.append({'source_id':sid,'result':'UNAVAILABLE'})
    tokens = re.findall(r'[\w-]+', query.lower())[:16]
    def retrieve(text, limit):
        ranked=[]
        for sid,(data,_) in blobs.items():
            lines=data.decode('utf-8-sig').splitlines()
            score,negative=max(((sum(t in line.lower() for t in tokens)
                +3*(text.lower().strip() in line.lower()),-i) for i,line in enumerate(lines)),default=(0,0))
            if score:ranked.append((score,sid,-negative))
        for _,sid,index in sorted(ranked,reverse=True)[:limit]:
            yield {'source_id':sid,'start':max(1,index-3),'end':index+12}
    broker=Broker(sources,lambda s:blobs[s.id][0],retrieve=retrieve)
    result=broker.search(query,now(),20)
    rows=result.pop('hits')
    for row in rows:
        if row.get('result')=='OK':
            citation=row['citation'];sid=citation['source_id']
            citation['total_lines']=len(blobs[sid][0].decode('utf-8-sig').splitlines())
            citation['storage_modified_at']=datetime.fromtimestamp(blobs[sid][1],timezone.utc).isoformat()
    return dict(result,release=RELEASE,observed_at=now(),rows=rows,source_errors=errors,
                read_only=True,backend='canonical lexical search; no ingestion or model call')


def procedures(root=None):
    root = Path(root) if root else Path(__file__).resolve().parent/'coordinator_armory_skills'
    names=('executive-briefing','failure-recovery','mission-planning','operational-continuity',
           'verification-acceptance','worker-command')
    rows=[]
    for name in names:
        path=root/('armory-'+name)/'SKILL.md'
        if not path.exists():continue
        try:
            if path.is_symlink() or path.parent.is_symlink():raise ValueError('linked_skill')
            with path.open('rb') as handle:data=handle.read(64001)
            if len(data)>64000:raise ValueError('oversize_skill')
            sha=hashlib.sha256(data).hexdigest()
            rows.append({'result':'OK','excerpt':data.decode('utf-8-sig'),'action_authority':False,
                'citation':{'source_id':'skill:armory-'+name,'uri':str(path),'sha256':sha,
                    'version':'sha256:'+sha,'kind':'procedural','status':'PROPOSED','authority':'WORKER',
                    'source_at':None,'observed_at':now(),'freshness':'UNKNOWN','lines':[1,len(data.splitlines())],
                    'total_lines':len(data.splitlines()),'superseded_by':[],
                    'metadata_note':'Installed content version is not owner adoption or execution authority.'}})
        except (OSError,ValueError,UnicodeError):
            rows.append({'result':'UNAVAILABLE','source_id':'skill:armory-'+name})
    return {'release':RELEASE,'observed_at':now(),'view':'procedural','rows':rows,
            'reason':'No adopted procedures are inferred. Installed Armory content remains PROPOSED.' if rows
                     else 'No adopted content-pinned Chief procedures are registered in this production reader.',
            'complete':False,'read_only':True,'adoption_implied':False}


def armory_projection(home=None):
    try:
        if home is None:
            from api.profiles import get_active_hermes_home
            home=get_active_hermes_home()
        from api.coordinator_armory import memory_projection
        result=memory_projection(Path(home))
        if result.get('read_only') is not True:raise ValueError('not_read_only')
        return result
    except Exception:
        return {'records':None,'read_only':True,'complete':False,'reason':'Armory projection unavailable'}


def library_contract():
    return {'release':RELEASE,'view':'library','observed_at':now(),'rows':[],
            'status':'core_admission_required','retrieval_executed':False,'read_only':True,
            'reason':'Library questions use the existing Biggy conversation and Core admission. '
                     'The retired direct reader is not enabled by Memory Inspector.'}


def compact_index(*,root=ROOT,working=None):
    entries=[]
    for sid in FILES:
        result=read_source(sid,root=root,start=1,end=1)
        entries.append({'source_id':sid,'result':result['result'],'citation':result.get('citation')})
    return {'schema':'chief.memory-handoff.v1','release':RELEASE,'generated_at':now(),
            'entries':entries,'working':(working or workspace_working)(),
            'historical_handoff_policy':'PRESERVE_ORIGINAL','action_authority':False,'read_only':True}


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
        except (ValueError,TypeError,AttributeError):freshness='UNKNOWN';age=None
        return {'result':'OK','freshness':freshness,'complete':snapshot.get('truncated') is False,
            'age_seconds':age,'collected_at':now(),
            'coverage':'Latest coordination records only; not the complete Chief desk or worker fleet.',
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
    if view=='index':return compact_index(root=root,working=working)
    if view=='library':return library_contract()
    if view=='procedural':
        return procedures()
    for sid,(_,kind) in FILES.items():
        if kind==view:rows.append(read_source(sid,root=root))
    return {'release':RELEASE,'observed_at':now(),'view':view,'rows':rows,'complete':False,'read_only':True,
            'armory':armory_projection() if view=='episodic' else None}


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
    if any(len(v)!=1 for v in query.values()) or set(query)-{'view','source','start','end','q'}:
        return respond(handler,{'error':'Invalid inspector query'},status=400)
    try:
        if 'q' in query:
            if set(query)!={'q'}:raise ValueError('conflicting_query')
            value=search(query['q'][0])
        elif 'source' in query:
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
