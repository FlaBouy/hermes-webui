"""Source-bound, reversible RAG radar decisions and one-attempt ingestion jobs.

Uses the installed generation pipeline: old index points and active generations
are retained. This is ingestion plumbing, never a Hermes worker dispatcher.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
STATE = Path(os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')
PYTHON = '/Users/rick/jarvis-rag/docling-venv/bin/python'
TERMINAL = {'READY', 'NEEDS_REVIEW', 'FAILED', 'BLOCKED', 'UNCERTAIN'}
_HASH_CACHE = {}

def connect():
    STATE.mkdir(parents=True, exist_ok=True)
    db=sqlite3.connect(STATE/'problem-actions.sqlite3',timeout=10)
    db.row_factory=sqlite3.Row
    db.execute('PRAGMA journal_mode=WAL')
    db.executescript('''
      CREATE TABLE IF NOT EXISTS decisions(source TEXT PRIMARY KEY, hash TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL, at REAL NOT NULL, note TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS operations(id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, receipt TEXT NOT NULL);
      CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, source TEXT NOT NULL, hash TEXT NOT NULL, path TEXT NOT NULL, state TEXT NOT NULL, queued REAL NOT NULL, started REAL, ended REAL, result TEXT, pid INTEGER);
      CREATE UNIQUE INDEX IF NOT EXISTS one_pending_source ON jobs(source) WHERE state IN ('QUEUED','RUNNING');
      CREATE TABLE IF NOT EXISTS worker(id INTEGER PRIMARY KEY CHECK(id=1), pid INTEGER, token TEXT);
    ''')
    return db

def _hash(path):
    info=os.stat(path);key=(str(path),info.st_size,info.st_mtime_ns,info.st_ctime_ns,info.st_ino)
    if key in _HASH_CACHE:return _HASH_CACHE[key]
    h=hashlib.sha256()
    with open(path,'rb') as f:
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
        final=os.fstat(f.fileno())
    if (final.st_size,final.st_mtime_ns,final.st_ctime_ns,final.st_ino)!=key[1:]:raise ValueError('Source changed while hashing')
    if len(_HASH_CACHE)>1000:_HASH_CACHE.clear()
    _HASH_CACHE[key]=h.hexdigest()
    return h.hexdigest()

def current(source, *, inspect_file=True):
    from api import argus_world as world
    from api import jarvis_rag_ingest_events as events
    from api.rag_review_projection import review_snapshot
    source=world._safe_rag_rel(source)
    if not source:raise ValueError('Exact Library source required')
    ledger=events.load_ledger().get('files',{})
    row=next((r for r in ledger.values() if isinstance(r,dict) and world._canonical_source(r.get('source') or r.get('path'))==source),{})
    review=review_snapshot().get('rows',{}).get(source,{})
    if not row and not review:raise ValueError('Source is not in the authoritative Library/review inventory')
    held=review.get('outcome') in {'review_required','parked_owner_decision'}
    phase=str(row.get('phase','unknown')).lower()
    problem=phase in {'needs_review','failed','quarantined','quarantine','error'} or review.get('outcome') in {'failed','review_required','parked_owner_decision'}
    root=world.resolve_rag_library_root()
    if root is None:raise ValueError('Library root unavailable')
    path=(root/source).resolve()
    try:path.relative_to(root.resolve())
    except ValueError:raise ValueError('Source escapes Library')
    exists=path.is_file()
    digest=_hash(path) if inspect_file and exists else (row.get('sha256') or review.get('review_source_hash') or review.get('source_hash'))
    reason=review.get('required_action') or review.get('reason') or row.get('reason') or ''
    with connect() as db:
        d=db.execute('SELECT * FROM decisions WHERE source=?',(source,)).fetchone()
        job=db.execute('SELECT * FROM jobs WHERE source=? ORDER BY queued DESC LIMIT 1',(source,)).fetchone()
    deferred=bool(d and d['state']=='deferred' and d['hash']==digest)
    # Existing owner decisions remain exclusions independently of this new UI.
    from api.rag_radar_disposition import snapshot
    previous=snapshot().get('entries',{}).get(source,{})
    old_deferred=previous.get('disposition')=='deferred' and previous.get('source_hash')==review.get('review_source_hash')
    return dict(source=source,file=Path(source).name,path=str(path),source_hash=digest,
                available=exists,problem=problem,phase=phase,held=held or old_deferred,
                hold_reason=str(reason) if held or old_deferred else '',reason=str(reason),
                disposition='deferred' if deferred or old_deferred else 'active',
                revision=d['revision'] if d else 0,job=dict(job) if job else None,
                retry_allowed=bool(problem and exists and not held and not old_deferred and not deferred and path.suffix.lower()=='.pdf'))

def perform(source, action, *, source_hash=None, expected_revision=None, operation_id=None, note='', launch=True):
    if action=='inspect':return {'ok':True,'current':current(source)}
    if action not in {'defer','restore','retry'}:raise ValueError('Unsupported problem-file action')
    try:assert str(uuid.UUID(operation_id))==operation_id
    except (ValueError,TypeError,AssertionError):raise ValueError('Canonical operation ID required')
    request=dict(source=source,action=action,source_hash=source_hash,expected_revision=expected_revision,note=note)
    fingerprint=hashlib.sha256(json.dumps(request,sort_keys=True).encode()).hexdigest()
    with connect() as db:
        old=db.execute('SELECT * FROM operations WHERE id=?',(operation_id,)).fetchone()
    if old:
        if old['fingerprint']!=fingerprint:raise ValueError('Operation ID already used for another action')
        return json.loads(old['receipt'])
    item=current(source)
    if not item['problem']:raise ValueError('Source is no longer a problem file; refresh before acting')
    if not source_hash or source_hash!=item['source_hash']:raise ValueError('Source version changed or is unavailable; refresh before acting')
    if type(expected_revision) is not int or expected_revision!=item['revision']:raise ValueError('Disposition revision changed; refresh before acting')
    if not isinstance(note,str) or len(note)>400:raise ValueError('Note must be at most 400 characters')
    if item['job'] and item['job']['state']=='UNCERTAIN':raise ValueError('Previous ingestion outcome uncertain; registry reconciliation required before retry')
    if action=='restore' and item['held']:raise ValueError('Existing owner hold remains controlled by its original review workflow')
    at=time.time()
    with connect() as db:
        db.execute('BEGIN IMMEDIATE')
        old=db.execute('SELECT * FROM operations WHERE id=?',(operation_id,)).fetchone()
        if old:
            if old['fingerprint']!=fingerprint:raise ValueError('Operation ID conflict')
            return json.loads(old['receipt'])
        saved=db.execute('SELECT revision FROM decisions WHERE source=?',(item['source'],)).fetchone()
        if (saved['revision'] if saved else 0)!=expected_revision:raise ValueError('Disposition changed; refresh')
        if action=='retry':
            if not item['retry_allowed']:raise ValueError(item['hold_reason'] or 'Source is held, deferred, missing or unsupported; not queued')
            job=db.execute("SELECT * FROM jobs WHERE source=? AND state IN ('QUEUED','RUNNING')",(item['source'],)).fetchone()
            if job:
                if job['hash']!=source_hash:raise ValueError('Another source version is already queued; reconcile it first')
                job_id=job['id']
            else:
                job_id=operation_id
                db.execute('INSERT INTO jobs(id,source,hash,path,state,queued) VALUES (?,?,?,?,?,?)',(job_id,item['source'],source_hash,item['path'],'QUEUED',at))
            receipt=dict(ok=True,source=item['source'],source_hash=source_hash,action=action,job_id=job_id,state='QUEUED',queued=True,at=at,source_preserved=True)
        else:
            if item['job'] and item['job']['state'] in {'QUEUED','RUNNING'}:raise ValueError('Ingestion is already queued/running; reconcile before deferring')
            state='deferred' if action=='defer' else 'active'
            db.execute('INSERT INTO decisions VALUES (?,?,?,?,?,?) ON CONFLICT(source) DO UPDATE SET hash=excluded.hash,revision=excluded.revision,state=excluded.state,at=excluded.at,note=excluded.note',(item['source'],source_hash,expected_revision+1,state,at,note))
            receipt=dict(ok=True,source=item['source'],source_hash=source_hash,action=action,disposition=state,revision=expected_revision+1,queued=False,at=at,readiness_changed=False,source_preserved=True)
        receipt['operation_id']=operation_id
        db.execute('INSERT INTO operations VALUES (?,?,?)',(operation_id,fingerprint,json.dumps(receipt)))
    with connect() as db:
        check=db.execute('SELECT receipt FROM operations WHERE id=?',(operation_id,)).fetchone()
    if not check or json.loads(check['receipt'])!=receipt:raise ValueError('Saved result uncertain; inspect before retry')
    if action=='retry' and launch:start_worker()
    return receipt

def projection(rows):
    """Add action receipts without changing the original ledger or owner holds."""
    if not (STATE/'problem-actions.sqlite3').exists():return rows
    with connect() as db:
        decisions={r['source']:dict(r) for r in db.execute('SELECT * FROM decisions')}
        jobs={r['source']:dict(r) for r in db.execute('SELECT * FROM jobs ORDER BY queued')}
    result={}
    for source,original in rows.items():
        row=dict(original);d=decisions.get(source);job=jobs.get(source)
        bound=False
        identity=(job or d)
        if identity:
            try:
                from api.argus_world import resolve_rag_library_root
                path=(resolve_rag_library_root()/source).resolve()
                bound=_hash(path)==identity['hash']
            except FileNotFoundError:bound=(row.get('review_source_hash') or row.get('source_hash'))==identity['hash']
            except (OSError,TypeError,ValueError):bound=False
        if d and d['state']=='deferred' and bound and d['hash']==identity['hash'] and row.get('state')=='issue':
            row.update(state='deferred',radar_disposition='deferred',radar_disposition_revision=d['revision'],problem_action_source_hash=d['hash'])
        if job and bound:
            row['reingest_job']={k:job[k] for k in ('id','state','queued','started','ended','result')}
            if row.get('state')=='deferred':pass
            elif job['state']=='READY':row.update(state='complete',phase='indexed',resolution='verified_generation_retry',reason='Re-ingestion passed generation validation and retrieval canary; original evidence retained')
            elif job['state'] in {'QUEUED','RUNNING'}:row.update(state='ingesting',phase=job['state'].lower(),reason='Explicit re-ingestion '+job['state'].lower())
            elif job['state'] in TERMINAL:row.update(state='issue',reason=job['result'] or job['state'])
        result[source]=row
    return result

def start_worker():
    # An exclusive SQLite worker token prevents two drainers. The child claims
    # it before doing ingestion. No process is treated as a successful ingest.
    subprocess.Popen([PYTHON,'-m','api.rag_problem_actions','--drain'],cwd=ROOT,
                     stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                     start_new_session=True)

def drain():
    import fcntl
    with open(STATE/'problem-actions-worker.lock','a') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:return
        with connect() as db:
            # No unknown submission is replayed after a drain interruption.
            db.execute("UPDATE jobs SET state='UNCERTAIN',ended=?,result='Previous ingestion worker ended without a terminal receipt; inspect registry before retry' WHERE state='RUNNING'",(time.time(),))
        while True:
            with connect() as db:job=db.execute("SELECT * FROM jobs WHERE state='QUEUED' ORDER BY queued LIMIT 1").fetchone()
            if not job:return
            job=dict(job);log=STATE/('retry-'+job['id']+'.log')
            try:
                item=current(job['source'])
                if not item['available'] or item['source_hash']!=job['hash'] or item['held'] or item['disposition']=='deferred':raise ValueError('Source missing, changed, held or deferred since queue snapshot')
                if item['phase'] in {'detected','queued','extracting','indexing','embedding'}:raise ValueError('Existing producer owns this source; no duplicate ingestion started')
                with connect() as db:db.execute("UPDATE jobs SET state='RUNNING',started=?,pid=? WHERE id=? AND state='QUEUED'",(time.time(),os.getpid(),job['id']))
                command=[PYTHON,'-m','api.rag_problem_actions','--one',job['source'],job['path'],job['hash']]
                with log.open('w') as output:
                    run=subprocess.run(command,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT,timeout=600)
                records=[line[len('RETRY_RESULT='):] for line in log.read_text(errors='replace').splitlines() if line.startswith('RETRY_RESULT=')]
                if not records:raise ValueError('Ingestion returned no terminal receipt; see '+str(log))
                receipt=json.loads(records[-1]);state=receipt.get('state','FAILED')
                if state not in TERMINAL:state='FAILED'
                with connect() as db:db.execute('UPDATE jobs SET state=?,ended=?,result=? WHERE id=?',(state,time.time(),json.dumps(receipt),job['id']))
            except subprocess.TimeoutExpired:
                with connect() as db:db.execute("UPDATE jobs SET state='UNCERTAIN',ended=?,result=? WHERE id=?",(time.time(),'Ingestion timed out; old generation retained. Reconcile registry before retry.',job['id']))
            except Exception as exc:
                with connect() as db:db.execute("UPDATE jobs SET state='BLOCKED',ended=?,result=? WHERE id=?",(time.time(),str(exc),job['id']))

def one(source,path,expected_hash):
    sys.path.insert(0,str(ROOT/'runtime/argus-rag'))
    os.environ['ARGUS_REVIEW_STATE_DIR']=str(STATE)
    from review_readiness import ingest
    from review_adjudication import extract_reviewed as extract_pdf
    from jarvis_rag_poc import COLLECTION,embed,qd
    from api.argus_world import resolve_rag_library_root
    # The supported generation writer retains old points and old active pointer.
    # It publishes only after source-hash, payload and retrieval-canary checks.
    try:
        item=current(source)
        if item['held'] or item['path']!=str(Path(path).resolve()) or _hash(path)!=expected_hash:raise ValueError('Source changed or held before writer start')
        project=source.split('/')[2] if source.startswith('Projects/Projects - 2026/') else None
        result=ingest(path,source=source,project=project,collection=COLLECTION,extract_fn=extract_pdf,embed_fn=embed,qd_fn=qd)
        receipt={k:result.get(k) for k in ('state','source','chunks','active_generation','canary','published_at')}
    except Exception as exc:receipt={'source':source,'state':getattr(exc,'state','FAILED'),'reason':str(exc),'old_index_preserved':True}
    print('RETRY_RESULT='+json.dumps(receipt),flush=True)

if __name__=='__main__':
    if sys.argv[1:] == ['--drain']:drain()
    elif len(sys.argv)==5 and sys.argv[1]=='--one':one(*sys.argv[2:])
