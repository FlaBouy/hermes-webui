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
REGISTRY_LIBRARY_ALIAS_ROOT = Path('/Users/rick/Mounts/ArgusProjectReview/Library')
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

def _library_file_digest(source):
    """Bounded read of the current Library file; fail closed when missing/unreadable."""
    from api import argus_world as world

    rel = world._safe_rag_rel(str(source or ""))
    if not rel:
        return None, False
    root = world.resolve_rag_library_root()
    if root is None:
        return None, False
    path = (root / rel).resolve()
    try:
        path.relative_to(root.resolve())
    except ValueError:
        return None, False
    if not path.is_file() or path.is_symlink():
        return None, False
    try:
        return _hash(path), True
    except (OSError, ValueError):
        return None, False


def _owner_presentation_blocked(source, row, ctx, digest):
    review = ctx.get("review_rows", {}).get(source, {})
    if review.get("outcome") in {"review_required", "parked_owner_decision"}:
        return True
    if row.get("state") in {"parked", "deferred"}:
        return True
    decision = ctx.get("decisions", {}).get(source)
    if decision and decision.get("state") == "deferred" and digest and decision.get("hash") == digest:
        return True
    previous = ctx.get("disposition_entries", {}).get(source, {})
    return (
        previous.get("disposition") == "deferred"
        and previous.get("source_hash") == review.get("review_source_hash")
    )

def _retry_format_supported(path,source_hash):
    if path.suffix.lower()=='.pdf':return True
    if path.suffix.lower()=='.docx':
        sys.path.insert(0,str(ROOT/'runtime/argus-rag'))
        from review_docx import supported
        return supported(path,source_hash)
    if path.suffix.lower()=='.xlsx':
        sys.path.insert(0,str(ROOT/'runtime/argus-rag'))
        try:
            from review_readiness import NotReady
            from review_xlsx_provenance import selection
        except ImportError:
            return False
        try:
            return selection(path) is not None
        except NotReady:
            return False
    return False

def served_acceptance_snapshot():
    """Memoized (api/rag_snapshot_cache.py): reused until the receipts, generations db or reader change."""
    from api.rag_snapshot_cache import memo
    paths=[STATE/'served-retrieval-acceptance.json',STATE/'generations.sqlite3',STATE/'generations.sqlite3-wal',ROOT/'api/smedley_rag_retrieval.py']
    return memo('served_acceptance_snapshot',str(STATE),paths,_served_acceptance_snapshot_uncached)

def _served_acceptance_snapshot_uncached():
    """Qualify explicit served-query receipts against exact current generations.

    A READY ingestion canary remains a separate fact. This file is written by
    the reviewed verification workflow, never by a monitor refresh.
    """
    receipts=STATE/'served-retrieval-acceptance.json'
    if not receipts.is_file():return {}
    try:
        if receipts.stat().st_size>2000000:return {}
        data=json.loads(receipts.read_text())
        if data.get('schema')!='rag.served-acceptance.v1' or not isinstance(data.get('records'),list) or len(data['records'])>1000:return {}
        result={};seen=set()
        with sqlite3.connect((STATE/'generations.sqlite3').absolute().as_uri()+'?mode=ro',uri=True) as db:
            for entry in data['records']:
                source=entry.get('source')
                if not isinstance(source,str)or source in seen:return {}
                seen.add(source);checks=entry.get('checks')
                if entry.get('outcome')not in {'accepted','retrieval_attention'} or not isinstance(checks,list)or not checks:continue
                if not all(isinstance(c,dict)and type(c.get('passed'))is bool and c.get('kind')in {'content','negative'} and isinstance(c.get('evidence_sha256'),str)and len(c['evidence_sha256'])==64 and all(x in '0123456789abcdef'for x in c['evidence_sha256'])for c in checks):continue
                passed=all(c['passed']for c in checks)
                if (entry['outcome']=='accepted')!=passed:continue
                if passed and ({c['kind']for c in checks}!={'content','negative'}or entry.get('reader_sha256')!=_hash(ROOT/'api/smedley_rag_retrieval.py')):continue
                key=json.dumps([entry.get('collection'),source],separators=(',',':'))
                row=db.execute("SELECT active,json_extract(record,'$.state'),json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.canary.passed') FROM documents WHERE key=?",(key,)).fetchone()
                if row and row[0]and row[0]==row[2]==entry.get('generation')and row[1]=='READY'and row[3]==entry.get('source_hash')and row[4]==1:result[source]=entry
        return result
    except (OSError,ValueError,TypeError,sqlite3.Error):return {}


def apply_served_acceptance(row, receipt):
    """Keep owner deferrals/parked decisions; do not rewrite ingest job receipts."""
    if not receipt or row.get('state')in {'deferred','parked'}:return row
    row=dict(row);row['served_acceptance']={k:receipt[k]for k in ('source_hash','generation','outcome')}
    if receipt['outcome']=='retrieval_attention':
        row.update(state='issue',phase='retrieval_attention',resolution='',reason='Indexed generation exists; source-bound served-content/relevance verification failed. Reader repair and re-verification required; re-ingestion is not automatically indicated.')
    return row



def corrected_content_verification_pending(job,audit,acceptance):
    if not audit or not job or job.get('state')!='READY':return False
    try:result=json.loads(job['result'])if isinstance(job['result'],str)else job['result'];generation=result['active_generation']
    except (KeyError,ValueError,TypeError):return True
    return not(acceptance and acceptance.get('outcome')=='accepted'and acceptance.get('generation')==generation and acceptance.get('source_hash')==job['hash'])

_STALE_LEDGER_PHASES=frozenset({'needs_review','failed','quarantined','quarantine','error'})

def acceptance_bound_resolved(*,acceptance,digest,held,deferred,old_deferred,verification_pending,job=None):
    if not acceptance or acceptance.get('outcome')!='accepted'or acceptance.get('source_hash')!=digest:return False
    if held or deferred or old_deferred or verification_pending:return False
    if job:
        st=job.get('state')
        if st in {'QUEUED','RUNNING','UNCERTAIN','FAILED','BLOCKED','NEEDS_REVIEW'}:return False
        if st=='READY':
            try:
                result=json.loads(job['result'])if isinstance(job['result'],str)else job['result']
                if result.get('active_generation')!=acceptance.get('generation'):return False
            except (KeyError,ValueError,TypeError):return False
    return True


def _registry_only_problem_inventory(source, root):
    """Source-bound inventory view, including our supported job's real lifecycle."""
    from api import argus_world as world
    from api.rag_radar_disposition import snapshot
    if any(part.casefold() == 'void' for part in Path(source).parts[:-1]):
        raise ValueError('Registry source remains owner-excluded')
    try:
        control_path = STATE.parent / 'control.json'
        if control_path.is_symlink(): raise ValueError('control symlink')
        excluded = json.loads(control_path.read_text())['excluded_sources']
        if not isinstance(excluded, list) or any(not isinstance(v, str) for v in excluded):
            raise ValueError('invalid exclusions')
        excluded = {world._safe_rag_rel(world._canonical_source(v)) for v in excluded}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise ValueError('Registry-only intake requires qualified owner exclusions') from exc
    if source in excluded:
        raise ValueError('Registry source remains owner-excluded')
    root = root.resolve()
    lexical_path = root / source
    path = lexical_path.resolve()
    try: path.relative_to(root)
    except ValueError as exc: raise ValueError('Registry source escapes Library') from exc
    if lexical_path.is_symlink() or path.suffix.lower() != '.pdf' or not path.is_file():
        raise ValueError('Registry source is missing, symlinked or unsupported')
    db_path = STATE / 'generations.sqlite3'
    if db_path.is_symlink() or not db_path.is_file():
        raise ValueError('Registry inventory unavailable')
    key = json.dumps(['jarvis_kb', source], separators=(',', ':'))
    try:
        with sqlite3.connect(db_path.absolute().as_uri() + '?mode=ro', uri=True) as db:
            db.execute('PRAGMA query_only=ON')
            record = db.execute("""SELECT active,json_object(
                'source',json_extract(record,'$.source'),
                'path',json_extract(record,'$.path'),
                'collection',json_extract(record,'$.collection'),
                'state',json_extract(record,'$.state'),
                'active_generation',json_extract(record,'$.active_generation'),
                'chunks',json_extract(record,'$.chunks'),
                'canary_passed',json_extract(record,'$.canary.passed'),
                'source_hash',json_extract(record,'$.manifest.source_hash'),
                'source_version',json_extract(record,'$.manifest.source_version'),
                'source_readable',json_extract(record,'$.manifest.source_readable'),
                'reason',json_extract(record,'$.error')) FROM documents WHERE key=?""", (key,)).fetchone()
    except (sqlite3.Error, OSError) as exc:
        raise ValueError('Registry inventory unavailable') from exc
    if not record:
        raise ValueError('Source is not in the authoritative Library/review/registry inventory')
    active, raw = record
    item = json.loads(raw)
    actual = _hash(path)
    own_job = None
    jobs_path = STATE / 'problem-actions.sqlite3'
    if jobs_path.is_symlink(): raise ValueError('Job inventory is unqualified')
    if jobs_path.is_file():
        try:
            with sqlite3.connect(jobs_path.absolute().as_uri() + '?mode=ro', uri=True) as db:
                db.execute('PRAGMA query_only=ON')
                db.row_factory = sqlite3.Row
                job = db.execute('SELECT * FROM jobs WHERE source=? ORDER BY queued DESC LIMIT 1', (source,)).fetchone()
                operation = db.execute('SELECT receipt FROM operations WHERE id=?', (job['id'],)).fetchone() if job else None
            receipt = json.loads(operation['receipt']) if operation else {}
            if (job and job['hash'] == actual and str(Path(job['path']).resolve()) == str(path)
                    and receipt.get('ok') is True and receipt.get('action') == 'retry'
                    and receipt.get('source') == source and receipt.get('source_hash') == actual
                    and receipt.get('job_id') == job['id'] and receipt.get('operation_id') == job['id']):
                own_job = dict(job)
        except (sqlite3.Error, OSError, ValueError, TypeError) as exc:
            raise ValueError('Job inventory is unqualified') from exc
    pending = bool(own_job and own_job['state'] in {'QUEUED', 'RUNNING'})
    state = item.get('state')
    terminal = state in {'FAILED', 'NEEDS_REVIEW'}
    processing = state in {'DETECTED', 'INGESTING', 'OCR_RUNNING', 'INDEXING', 'VALIDATING', 'RETRYING'}
    if item.get('source') != source or (item.get('collection') != 'jarvis_kb'
            and not (pending and state == 'DETECTED' and item.get('collection') is None)):
        raise ValueError('Registry source identity conflicts')
    if item.get('path') and str(Path(item['path']).resolve()) != str(path):
        # The historical review Registry names the mounted ArgusProjectReview
        # Library, while the current API's Library is the RAG_Pool mount. Only
        # the exact source-relative path under that known mount is admitted,
        # and its bytes must agree with the current source before any action.
        alias = REGISTRY_LIBRARY_ALIAS_ROOT / source
        try:
            alias.resolve().relative_to(REGISTRY_LIBRARY_ALIAS_ROOT.resolve())
            alias_ok = (str(Path(item['path'])) == str(alias)
                        and not alias.is_symlink() and alias.is_file()
                        and _hash(alias) == actual)
        except (OSError, ValueError):
            alias_ok = False
        if not alias_ok:
            raise ValueError('Registry source path conflicts')
    expected = item.get('source_hash')
    if expected is not None:
        if (not isinstance(expected, str) or len(expected) != 64
                or any(v not in '0123456789abcdef' for v in expected)
                or item.get('source_version') != expected or item.get('source_readable') not in (True, 1)):
            raise ValueError('Registry source byte identity is incomplete')
        if actual != expected:
            raise ValueError('Registry source bytes changed; refresh before acting')
    elif not (pending and processing):
        raise ValueError('Registry source byte identity is incomplete')
    ready = state == 'READY'
    if ready:
        if (not active or item.get('active_generation') != active
                or type(item.get('chunks')) is not int or item['chunks'] < 1
                or item.get('canary_passed') not in (True, 1) or not own_job):
            raise ValueError('Registry READY source lacks its qualified retry job')
        if not pending:
            try: result = json.loads(own_job['result'])
            except (ValueError, TypeError) as exc: raise ValueError('Retry READY receipt is unqualified') from exc
            if (own_job['state'] != 'READY' or result.get('state') != 'READY'
                    or result.get('source') != source or result.get('active_generation') != active
                    or result.get('chunks') != item['chunks'] or result.get('canary', {}).get('passed') is not True):
                raise ValueError('Retry READY receipt conflicts with active generation')
    elif not ((terminal or (pending and processing)) and not active and not item.get('active_generation')):
        raise ValueError('Registry source is not an inactive terminal problem or our active retry')
    previous = next((v for k, v in snapshot().get('entries', {}).items()
        if world._safe_rag_rel(world._canonical_source(k)) == source), {})
    if previous.get('disposition') == 'deferred' and previous.get('source_hash') == actual:
        raise ValueError('Existing owner deferral remains controlled by its original workflow')
    return {'state': state, 'source_hash': actual,
            'retry_eligible': terminal and not pending,
            'reason': str(item.get('reason') or ('Generation validated; served acceptance remains separate' if ready else 'Registered retry lifecycle observed'))}


def current(source, *, inspect_file=True):
    from api import argus_world as world
    from api import jarvis_rag_ingest_events as events
    from api.rag_review_projection import review_snapshot
    source=world._safe_rag_rel(source)
    if not source:raise ValueError('Exact Library source required')
    ledger=events.load_ledger().get('files',{})
    row=next((r for r in ledger.values() if isinstance(r,dict) and world._canonical_source(r.get('source') or r.get('path'))==source),{})
    review=review_snapshot().get('rows',{}).get(source,{})
    registry_inventory = None
    if not row and not review:
        root = world.resolve_rag_library_root()
        if root is None: raise ValueError('Library root unavailable')
        registry_inventory = _registry_only_problem_inventory(source, root)
    held=review.get('outcome') in {'review_required','parked_owner_decision'}
    historical_ledger_phase=str(row.get('phase','unknown')).lower()
    phase=('registry_' + registry_inventory['state'].lower()) if registry_inventory else historical_ledger_phase
    problem=bool(registry_inventory and registry_inventory['state'] != 'READY') or phase in _STALE_LEDGER_PHASES or review.get('outcome') in {'failed','review_required','parked_owner_decision'}
    root=world.resolve_rag_library_root()
    if root is None:raise ValueError('Library root unavailable')
    path=(root/source).resolve()
    try:path.relative_to(root.resolve())
    except ValueError:raise ValueError('Source escapes Library')
    exists=path.is_file() and not path.is_symlink()
    actual_digest=None
    file_hashed=False
    if exists:
        try:
            actual_digest=_hash(path)
            file_hashed=True
        except (OSError,ValueError):
            actual_digest=None
            file_hashed=False
    if registry_inventory and (not file_hashed or actual_digest != registry_inventory['source_hash']):
        raise ValueError('Registry source bytes changed during inspection')
    digest=actual_digest if file_hashed else (row.get('sha256') or review.get('review_source_hash') or review.get('source_hash'))
    reason=review.get('required_action') or review.get('reason') or row.get('reason') or (registry_inventory or {}).get('reason') or ''
    with connect() as db:
        d=db.execute('SELECT * FROM decisions WHERE source=?',(source,)).fetchone()
        job=db.execute('SELECT * FROM jobs WHERE source=? ORDER BY queued DESC LIMIT 1',(source,)).fetchone()
        operation=db.execute('SELECT receipt FROM operations WHERE id=?',(job['id'],)).fetchone()if job else None
        correction_audit=json.loads(operation['receipt']).get('corrected_content_retry')if operation else None
    deferred=bool(d and d['state']=='deferred' and d['hash']==digest)
    # Existing owner decisions remain exclusions independently of this new UI.
    from api.rag_radar_disposition import snapshot
    previous=snapshot().get('entries',{}).get(source,{})
    old_deferred=previous.get('disposition')=='deferred' and previous.get('source_hash')==review.get('review_source_hash')
    acceptance=served_acceptance_snapshot().get(source)
    verification_pending=corrected_content_verification_pending(dict(job)if job else None,correction_audit,acceptance)
    retrieval_attention=bool(acceptance and file_hashed and actual_digest and acceptance['source_hash']==actual_digest and acceptance['outcome']=='retrieval_attention')or verification_pending
    acceptance_bound=False
    if file_hashed and actual_digest:
        acceptance_bound=acceptance_bound_resolved(acceptance=acceptance,digest=actual_digest,held=held,deferred=deferred,old_deferred=old_deferred,verification_pending=verification_pending,job=dict(job)if job else None)
    if acceptance_bound and acceptance:
        key=json.dumps(['jarvis_kb',source],separators=(',',':'))
        try:
            with sqlite3.connect((STATE/'generations.sqlite3').absolute().as_uri()+'?mode=ro',uri=True) as generations:
                row=generations.execute("SELECT active,json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.state') FROM documents WHERE key=?",(key,)).fetchone()
            if not row or row[0]!=acceptance.get('generation')or row[1]!=acceptance.get('generation')or row[2]!=actual_digest or row[3]!='READY':
                acceptance_bound=False
        except (OSError,sqlite3.Error):
            acceptance_bound=False
    if acceptance_bound:
        problem=False;phase='accepted'
        if historical_ledger_phase in _STALE_LEDGER_PHASES:
            reason=f"Served acceptance bound to generation {acceptance.get('generation')}; historical ledger phase was {historical_ledger_phase}."
        else:
            reason=f"Served acceptance bound to generation {acceptance.get('generation')}."
    elif retrieval_attention and not held and not old_deferred and not deferred:
        problem=True;phase='retrieval_attention';reason=('Corrected generation indexed; source-bound served-content verification is pending.'if verification_pending else'Indexed generation exists; served-content/relevance verification failed. Reader repair and re-verification required.')
    return dict(source=source,file=Path(source).name,path=str(path),source_hash=actual_digest if file_hashed else digest,
                available=exists and file_hashed,problem=problem,phase=phase,historical_ledger_phase=historical_ledger_phase,
                inventory_origin='registered_terminal_generation' if registry_inventory else 'library_or_review',
                registry_inventory_state=(registry_inventory or {}).get('state'),
                acceptance_bound=acceptance_bound,served_generation=acceptance.get('generation')if acceptance_bound else None,
                held=held or old_deferred,
                hold_reason=str(reason) if held or old_deferred else '',reason=str(reason),
                disposition='deferred' if deferred or old_deferred else 'active',
                revision=d['revision'] if d else 0,job=dict(job) if job else None,
                retry_allowed=bool(problem and not acceptance_bound and not retrieval_attention and exists and file_hashed and actual_digest and not held and not old_deferred and not deferred and not (registry_inventory and (not registry_inventory['retry_eligible'] or (job and job['state'] in {'QUEUED','RUNNING','UNCERTAIN'}))) and _retry_format_supported(path,actual_digest)))

# Reviewed one-operation corrected-content admission. Ordinary retry denial remains.
CORRECTED_CONTENT_APPROVAL = 'corrected-content-retry-approval.json'

def _owned_corrected_json(name, limit):
    import stat
    if not isinstance(name,str)or not name or Path(name).name!=name:raise ValueError('Corrected-content evidence escaped state root')
    if STATE.is_symlink()or not STATE.is_dir()or STATE.stat().st_uid!=os.getuid():raise ValueError('Corrected-content state root is unqualified')
    fd=os.open(STATE/name,os.O_RDONLY|getattr(os,'O_NOFOLLOW',0))
    try:
        info=os.fstat(fd)
        if not stat.S_ISREG(info.st_mode)or info.st_uid!=os.getuid()or info.st_mode&0o022 or not 0<info.st_size<=limit:raise ValueError('Corrected-content evidence ownership/size is unqualified')
        with os.fdopen(fd,'rb',closefd=False)as stream:data=stream.read(limit+1)
        if len(data)>limit:raise ValueError('Corrected-content evidence is oversized')
        return json.loads(data),hashlib.sha256(data).hexdigest()
    finally:os.close(fd)

def qualify_corrected_content_retry(item,operation_id,*,db=None,allowed_job_id=None):
    """Admit only an owner-reviewed changed annotation, never an unchanged lookup retry.

    No HTTP request can create this receipt. Guarded deployment supplies its exact
    reviewed bytes; nonce, old generation and one-field before/after proof bind it.
    """
    import datetime
    from contextlib import closing
    try:approval,approval_sha=_owned_corrected_json(CORRECTED_CONTENT_APPROVAL,16384)
    except FileNotFoundError:return None
    if approval.get('schema')!='rag.corrected-content-retry-approval.v1':raise ValueError('Corrected-content approval schema invalid')
    if approval.get('source')!=item['source']or approval.get('operation_id')!=operation_id:return None
    try:
        if str(uuid.UUID(operation_id))!=operation_id:raise ValueError()
        approved=datetime.datetime.fromisoformat(approval['approved_at'].replace('Z','+00:00'))
        if approved.utcoffset()is None or approved.timestamp()>time.time()+5:raise ValueError()
    except (ValueError,KeyError,TypeError):raise ValueError('Corrected-content approval timestamp invalid')
    if not isinstance(approval.get('owner_approval_ref'),str)or not approval['owner_approval_ref'].strip():raise ValueError('Corrected-content owner approval reference missing')
    if type(approval.get('expected_revision'))is not int or approval['expected_revision']<0:raise ValueError('Corrected-content revision is unqualified')
    if (not item.get('problem')or item.get('phase')!='retrieval_attention'or item.get('held')or item.get('disposition')!='active'or not item.get('available')or approval.get('source_hash')!=item.get('source_hash')or approval.get('source_path')!=item.get('path')or approval.get('expected_revision')!=item.get('revision')):raise ValueError('Corrected-content source/version/hold/revision mismatch')
    if _hash(item['path'])!=approval['source_hash']or not _retry_format_supported(Path(item['path']),approval['source_hash']):raise ValueError('Corrected-content original source changed or unsupported')
    receipt=served_acceptance_snapshot().get(item['source'])
    if (not receipt or receipt.get('outcome')!='retrieval_attention'or receipt.get('generation')!=approval.get('generation')or hashlib.sha256(json.dumps(receipt,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=approval.get('served_receipt_sha256')):raise ValueError('Corrected-content served failure/generation evidence changed')
    failed=[c for c in receipt['checks']if not c['passed']]
    if not failed or any(c['kind']!='content'or c.get('name')not in approval.get('failed_content_checks',[])for c in failed)or any(c['kind']=='negative'and not c['passed']for c in receipt['checks']):raise ValueError('Corrected-content failure class is not approved source content')
    if receipt.get('reader_sha256')!=approval.get('reader_sha256')or _hash(ROOT/'api/smedley_rag_retrieval.py')!=approval.get('reader_sha256')or _hash(ROOT/'runtime/argus-rag/review_native_recovery.py')!=approval.get('extractor_sha256'):raise ValueError('Corrected-content reader/extractor preimage changed')
    key=json.dumps(['jarvis_kb',item['source']],separators=(',',':'))
    with closing(sqlite3.connect((STATE/'generations.sqlite3').absolute().as_uri()+'?mode=ro',uri=True))as generations:
        row=generations.execute("SELECT active,token,json_extract(record,'$.state'),json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.canary.passed') FROM documents WHERE key=?",(key,)).fetchone()
        if not row or row!=(approval.get('generation'),None,'READY',approval.get('generation'),approval['source_hash'],1):raise ValueError('Corrected-content generation is stale, non-ready or leased')
        if generations.execute('SELECT 1 FROM documents WHERE token IS NOT NULL LIMIT 1').fetchone():raise ValueError('Corrected-content index writer is active')
    close=db is None
    if close:db=sqlite3.connect((STATE/'problem-actions.sqlite3').absolute().as_uri()+'?mode=ro',uri=True);db.row_factory=sqlite3.Row
    try:
        decision=db.execute('SELECT revision,state,hash FROM decisions WHERE source=?',(item['source'],)).fetchone()
        if decision and (decision['revision']!=approval['expected_revision']or decision['state']=='deferred'or decision['hash']!=approval['source_hash']):raise ValueError('Corrected-content disposition changed or deferred')
        busy=db.execute("SELECT id,state FROM jobs WHERE state IN ('QUEUED','RUNNING','UNCERTAIN')").fetchall()
        if any(x['id']!=allowed_job_id or x['state']=='UNCERTAIN'for x in busy):raise ValueError('Corrected-content active or uncertain job exists')
        old=db.execute('SELECT * FROM jobs WHERE id=? AND source=?',(approval.get('previous_job_id'),item['source'])).fetchone()
        if not old or old['state']!='READY'or old['hash']!=approval['source_hash']:raise ValueError('Corrected-content prior job is not reconciled READY')
        prior=json.loads(old['result'])
        if prior.get('active_generation')!=approval['generation']:raise ValueError('Corrected-content prior job generation changed')
        latest=db.execute('SELECT * FROM jobs WHERE source=? ORDER BY queued DESC LIMIT 1',(item['source'],)).fetchone()
        expected=allowed_job_id or approval['previous_job_id']
        if not latest or latest['id']!=expected or (allowed_job_id and latest['state']not in {'QUEUED','RUNNING'}):raise ValueError('Corrected-content source job identity changed')
    finally:
        if close:db.close()
    before,before_sha=_owned_corrected_json(approval.get('selector_before_file'),1024*1024)
    after,after_sha=_owned_corrected_json('native-recovery-cohort.json',1024*1024)
    if before_sha!=approval.get('selector_before_sha256')or after_sha!=approval.get('selector_after_sha256')or before_sha==after_sha:raise ValueError('Corrected-content selector is unchanged or differs from reviewed change')
    path=approval.get('json_path')
    if not isinstance(path,list)or len(path)!=3 or path[0]!='raster_assets'or path[2]!='text'or not isinstance(path[1],str):raise ValueError('Corrected-content change is not one annotation')
    a=before.get('raster_assets',{}).get(path[1]);b=after.get('raster_assets',{}).get(path[1])
    if (not isinstance(a,dict)or not isinstance(b,dict)or a.get('source_scope')!=[approval['source_hash']]or b.get('source_scope')!=[approval['source_hash']]or a.get('identity')!=path[1]or b.get('identity')!=path[1]or a.get('text')!=approval.get('old_text')or b.get('text')!=approval.get('new_text')or not isinstance(b.get('text'),str)or not 0<len(b['text'])<=10000 or a['text']==b['text']):raise ValueError('Corrected-content annotation scope/value is unqualified')
    after['raster_assets'][path[1]]['text']=a['text']
    if after!=before:raise ValueError('Corrected-content change includes unrelated selector data')
    entry=before.get('sources',{}).get(item['path'])
    if not isinstance(entry,dict)or entry.get('source_hash')!=approval['source_hash']:raise ValueError('Corrected-content source selector binding changed')
    return {'approval_sha256':approval_sha,'operation_id':operation_id,'source':item['source'],'source_hash':approval['source_hash'],'previous_job_id':approval['previous_job_id'],'generation':approval['generation'],'served_receipt_sha256':approval['served_receipt_sha256'],'selector_before_sha256':before_sha,'selector_after_sha256':after_sha,'json_path':path,'owner_approval_ref':approval['owner_approval_ref']}

def validate_corrected_content_job(job,item):
    """Recheck queued approval at drain and actual writer entry; never clear failure."""
    from contextlib import closing
    with closing(connect())as db:row=db.execute('SELECT receipt FROM operations WHERE id=?',(job['id'],)).fetchone()
    audit=json.loads(row['receipt']).get('corrected_content_retry')if row else None
    if audit is None:
        if item.get('phase')=='retrieval_attention':raise ValueError('Unchanged served failure cannot enter ingestion writer')
        return
    current_audit=qualify_corrected_content_retry(item,job['id'],allowed_job_id=job['id'])
    if current_audit!=audit:raise ValueError('Corrected-content queued approval changed; no ingestion')

def _watcher_poll_context():
    """Single bounded snapshot for one ingest-status queue enrichment (no status recursion)."""
    from api.rag_review_projection import review_snapshot
    from api.rag_radar_disposition import snapshot as disposition_snapshot

    ctx = {
        "acceptances": served_acceptance_snapshot(),
        "review_rows": review_snapshot().get("rows", {}),
        "disposition_entries": disposition_snapshot().get("entries", {}),
        "decisions": {},
        "jobs": {},
        "correction_audits": {},
    }
    if not (STATE / "problem-actions.sqlite3").exists():
        return ctx
    with connect() as db:
        ctx["decisions"] = {r["source"]: dict(r) for r in db.execute("SELECT * FROM decisions")}
        for row in db.execute("SELECT * FROM jobs ORDER BY queued"):
            ctx["jobs"][row["source"]] = dict(row)
        for row in db.execute(
            "SELECT id,receipt FROM operations WHERE json_type(receipt,'$.corrected_content_retry')='object'"
        ):
            ctx["correction_audits"][row["id"]] = json.loads(row["receipt"])["corrected_content_retry"]
    return ctx


def _generations_ready_match(source: str, digest: str, generation: str) -> bool:
    key = json.dumps(["jarvis_kb", source], separators=(",", ":"))
    try:
        with sqlite3.connect((STATE / "generations.sqlite3").absolute().as_uri() + "?mode=ro", uri=True) as db:
            row = db.execute(
                "SELECT active,json_extract(record,'$.active_generation'),json_extract(record,'$.manifest.source_hash'),json_extract(record,'$.state') FROM documents WHERE key=?",
                (key,),
            ).fetchone()
        return bool(
            row
            and row[0] == generation
            and row[1] == generation
            and row[2] == digest
            and row[3] == "READY"
        )
    except (OSError, sqlite3.Error):
        return False


def _watcher_row_acceptance_view(row, ctx):
    from api import argus_world as world

    source = world._safe_rag_rel(str(row.get("source") or ""))
    if not source:
        return False, None, "UNKNOWN"
    actual_digest, file_ok = _library_file_digest(source)
    if not file_ok or not actual_digest:
        return False, None, "UNKNOWN"
    retained = row.get("sha256") or row.get("source_hash")
    if isinstance(retained, str) and len(retained) == 64 and retained != actual_digest:
        return False, None, "UNKNOWN"
    digest = actual_digest
    historical = str(row.get("phase") or "unknown").lower()
    review = ctx["review_rows"].get(source, {})
    held = review.get("outcome") in {"review_required", "parked_owner_decision"}
    decision = ctx["decisions"].get(source)
    job = ctx["jobs"].get(source)
    deferred = bool(decision and decision.get("state") == "deferred" and decision.get("hash") == digest)
    previous = ctx["disposition_entries"].get(source, {})
    old_deferred = (
        previous.get("disposition") == "deferred"
        and previous.get("source_hash") == review.get("review_source_hash")
    )
    acceptance = ctx["acceptances"].get(source)
    correction_audit = ctx["correction_audits"].get(job["id"]) if job else None
    verification_pending = corrected_content_verification_pending(
        job, correction_audit, acceptance
    )
    bound = acceptance_bound_resolved(
        acceptance=acceptance,
        digest=digest,
        held=held,
        deferred=deferred,
        old_deferred=old_deferred,
        verification_pending=verification_pending,
        job=job,
    )
    if bound and acceptance and not _generations_ready_match(source, digest, acceptance.get("generation")):
        bound = False
    if not bound:
        return False, historical if historical in _STALE_LEDGER_PHASES else None, None
    stamp = row.get("failed_at") or row.get("updated_at") or row.get("reconciled_at") or ""
    if isinstance(stamp, (int, float)):
        import datetime

        stamp = datetime.datetime.utcfromtimestamp(float(stamp)).strftime("%Y-%m-%d")
    label = f"Resolved · retained failure from {stamp or 'retained record'}"
    hist = historical if historical in _STALE_LEDGER_PHASES else None
    return True, hist, label


def enrich_ingest_watcher_queue(rows):
    if not isinstance(rows, list):
        return rows
    ctx = _watcher_poll_context()
    out = []
    for row in rows:
        if not isinstance(row, dict):
            out.append(row)
            continue
        item = dict(row)
        bound, hist, display = _watcher_row_acceptance_view(item, ctx)
        item["acceptance_bound"] = bound
        if hist:
            item["historical_ledger_phase"] = hist
        item["watcher_display"] = display
        out.append(item)
    return out


def enrich_ingest_watcher_row(row, *, acceptances=None, ctx=None):
    """Back-compat single-row enrich; prefer enrich_ingest_watcher_queue for polls."""
    if ctx is None:
        ctx = _watcher_poll_context()
    if not isinstance(row, dict):
        return row
    item = dict(row)
    bound, hist, display = _watcher_row_acceptance_view(item, ctx)
    item["acceptance_bound"] = bound
    if hist:
        item["historical_ledger_phase"] = hist
    item["watcher_display"] = display
    return item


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
            correction=None
            if not item['retry_allowed']:
                correction=qualify_corrected_content_retry(item,operation_id,db=db)
                if correction is None:raise ValueError(item['hold_reason'] or 'Source is held, deferred, missing or unsupported; not queued')
            job=db.execute("SELECT * FROM jobs WHERE source=? AND state IN ('QUEUED','RUNNING')",(item['source'],)).fetchone()
            if job:
                if job['hash']!=source_hash:raise ValueError('Another source version is already queued; reconcile it first')
                job_id=job['id']
            else:
                job_id=operation_id
                db.execute('INSERT INTO jobs(id,source,hash,path,state,queued) VALUES (?,?,?,?,?,?)',(job_id,item['source'],source_hash,item['path'],'QUEUED',at))
            receipt=dict(ok=True,source=item['source'],source_hash=source_hash,action=action,job_id=job_id,state='QUEUED',queued=True,at=at,source_preserved=True)
            if correction is not None:receipt['corrected_content_retry']=correction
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

def _radar_acceptance_bound(source, row, ctx, job, *, hash_bound, acceptance, digest):
    """Same authority as current() / watcher enrich for radar projection rows."""
    if not hash_bound or not acceptance or not digest:
        return False
    if acceptance.get("source_hash") != digest:
        return False
    review = ctx["review_rows"].get(source, {})
    held = review.get("outcome") in {"review_required", "parked_owner_decision"}
    if row.get("state") == "parked":
        held = True
    decision = ctx["decisions"].get(source)
    deferred = bool(decision and decision.get("state") == "deferred" and decision.get("hash") == digest)
    previous = ctx["disposition_entries"].get(source, {})
    old_deferred = (
        previous.get("disposition") == "deferred"
        and previous.get("source_hash") == review.get("review_source_hash")
    )
    correction_audit = ctx["correction_audits"].get(job["id"]) if job else None
    verification_pending = corrected_content_verification_pending(job, correction_audit, acceptance)
    bound = acceptance_bound_resolved(
        acceptance=acceptance,
        digest=digest,
        held=held,
        deferred=deferred,
        old_deferred=old_deferred,
        verification_pending=verification_pending,
        job=job,
    )
    if bound and not _generations_ready_match(source, digest, acceptance.get("generation")):
        bound = False
    return bound


def _mark_served_acceptance_complete(row, original):
    hist = str(original.get("phase") or "").lower()
    if hist in _STALE_LEDGER_PHASES:
        row["historical_ledger_phase"] = hist
    row.update(
        state="complete",
        phase="accepted",
        resolution="served_acceptance_bound",
        reason="Served retrieval acceptance matches READY generation and source hash.",
    )


def projection(rows):
    """Add action receipts without changing the original ledger or owner holds."""
    if not (STATE / "problem-actions.sqlite3").exists():
        return rows
    with connect() as db:
        decisions = {r["source"]: dict(r) for r in db.execute("SELECT * FROM decisions")}
        jobs = {}
        for row in db.execute("SELECT * FROM jobs ORDER BY queued"):
            jobs[row["source"]] = dict(row)
        correction_audits = {
            r["id"]: json.loads(r["receipt"])["corrected_content_retry"]
            for r in db.execute(
                "SELECT id,receipt FROM operations WHERE json_type(receipt,'$.corrected_content_retry')='object'"
            )
        }
    from api.rag_review_projection import review_snapshot
    from api.rag_radar_disposition import snapshot as disposition_snapshot

    ctx = {
        "review_rows": review_snapshot().get("rows", {}),
        "disposition_entries": disposition_snapshot().get("entries", {}),
        "decisions": decisions,
        "correction_audits": correction_audits,
    }
    acceptances = served_acceptance_snapshot()
    result = {}
    for source, original in rows.items():
        row = dict(original)
        d = decisions.get(source)
        job = jobs.get(source)
        actual_digest, file_ok = _library_file_digest(source)
        digest = actual_digest if file_ok else None
        hash_bound = False
        identity = job or d
        if file_ok and actual_digest:
            if identity:
                hash_bound = identity["hash"] == actual_digest
            else:
                hash_bound = True
        if d and d["state"] == "deferred" and hash_bound and digest and d["hash"] == digest and row.get("state") == "issue":
            row.update(
                state="deferred",
                radar_disposition="deferred",
                radar_disposition_revision=d["revision"],
                problem_action_source_hash=d["hash"],
            )
        acceptance = acceptances.get(source)
        if not hash_bound:
            acceptance = None
        elif acceptance:
            expect_hash = identity["hash"] if identity else digest
            if not expect_hash or acceptance.get("source_hash") != expect_hash:
                acceptance = None
        presentation_blocked = _owner_presentation_blocked(
            source, row, {**ctx, "decisions": decisions}, digest
        )
        acceptance_bound = _radar_acceptance_bound(
            source,
            row,
            {**ctx, "decisions": decisions},
            job,
            hash_bound=hash_bound,
            acceptance=acceptance,
            digest=digest,
        )
        if job and hash_bound and not presentation_blocked:
            row["reingest_job"] = {k: job[k] for k in ("id", "state", "queued", "started", "ended", "result")}
            if row.get("state") == "deferred":
                pass
            elif job["state"] in {"QUEUED", "RUNNING"}:
                row.update(state="ingesting", phase=job["state"].lower(), reason="Explicit re-ingestion " + job["state"].lower())
            elif job["state"] == "READY":
                if acceptance_bound:
                    _mark_served_acceptance_complete(row, original)
                else:
                    row.update(
                        state="complete",
                        phase="indexed",
                        resolution="verified_generation_retry",
                        reason="Re-ingestion passed generation validation and retrieval canary; original evidence retained",
                    )
            elif job["state"] in TERMINAL - {"READY"}:
                row.update(state="issue", reason=job["result"] or job["state"])
        row = apply_served_acceptance(row, acceptance)
        if hash_bound and row.get("state") not in {"deferred", "parked"} and corrected_content_verification_pending(
            job, correction_audits.get(job["id"]) if job else None, acceptance
        ):
            row.update(
                state="issue",
                phase="retrieval_attention",
                resolution="",
                reason="Corrected generation indexed; source-bound served-content verification is pending.",
                corrected_content_verification_pending=True,
            )
        elif acceptance_bound and not presentation_blocked and row.get("phase") != "retrieval_attention":
            if row.get("state") == "issue":
                _mark_served_acceptance_complete(row, original)
        result[source] = row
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
                validate_corrected_content_job(job,item)
                if not item['available'] or item['source_hash']!=job['hash'] or item['held'] or item['disposition']=='deferred':raise ValueError('Source missing, changed, held or deferred since queue snapshot')
                if item['phase'] in {'detected','queued','extracting','indexing','embedding'}:raise ValueError('Existing producer owns this source; no duplicate ingestion started')
                with connect() as db:db.execute("UPDATE jobs SET state='RUNNING',started=?,pid=? WHERE id=? AND state='QUEUED'",(time.time(),os.getpid(),job['id']))
                command=[PYTHON,'-m','api.rag_problem_actions','--one',job['source'],job['path'],job['hash']]
                with log.open('w') as output:
                    env=dict(os.environ,ARGUS_RAG_RETRY_JOB_ID=job['id'])
                    run=subprocess.run(command,cwd=ROOT,stdout=output,stderr=subprocess.STDOUT,timeout=600,env=env)
                records=[line[len('RETRY_RESULT='):] for line in log.read_text(errors='replace').splitlines() if line.startswith('RETRY_RESULT=')]
                if not records:raise ValueError('Ingestion returned no terminal receipt; see '+str(log))
                receipt=json.loads(records[-1]);state=receipt.get('state','FAILED')
                if state not in TERMINAL:state='FAILED'
                with connect() as db:db.execute('UPDATE jobs SET state=?,ended=?,result=? WHERE id=?',(state,time.time(),json.dumps(receipt),job['id']))
            except subprocess.TimeoutExpired:
                with connect() as db:db.execute("UPDATE jobs SET state='UNCERTAIN',ended=?,result=? WHERE id=?",(time.time(),'Ingestion timed out; old generation retained. Reconcile registry before retry.',job['id']))
            except Exception as exc:
                with connect() as db:db.execute("UPDATE jobs SET state='BLOCKED',ended=?,result=? WHERE id=?",(time.time(),str(exc),job['id']))

def record_completed_retry_ingest(source, path, expected_hash, result):
    """Emit the normal producer success event only after actual validated ingestion.

    This never registers intake or relaxes admission. A source that already has
    ledger inventory is skipped so its phase, reason and recent history remain exact.
    """
    manifest = result.get('manifest') or {}
    if (result.get('state') != 'READY' or result.get('source') != source
            or manifest.get('source_hash') != expected_hash
            or manifest.get('source_version') != expected_hash
            or result.get('canary', {}).get('passed') is not True
            or not result.get('active_generation')
            or type(result.get('chunks')) is not int or result['chunks'] < 1
            or _hash(path) != expected_hash):
        raise ValueError('Completed ingestion event requires exact READY source evidence')
    from api.jarvis_rag_ingest_events import record_file_event, load_ledger
    from api import argus_world as world
    real = str(Path(path).resolve())
    ledger = load_ledger()
    inventory = list(ledger.get('files', {}).items()) + [('', row) for row in ledger.get('recent', [])]
    for key, row in inventory:
        row = row if isinstance(row, dict) else {}
        recorded = world._canonical_source(row.get('source') or row.get('path') or key)
        recorded_path = row.get('path') or key
        if (recorded == source or str(recorded_path) == real
                or (isinstance(recorded_path, str) and recorded_path.startswith('/')
                    and str(Path(recorded_path).resolve()) == real)):
            return {'state': 'SKIPPED_EXISTING_HISTORY', 'source': source,
                    'source_hash': expected_hash,
                    'reason': 'Existing canonical source/path ledger inventory preserved byte-for-byte'}
    return record_file_event(path, 'indexed', chunks=result['chunks'],
        vectors=result['chunks'], sha256=expected_hash,
        quality_state='verified', extraction_mode=manifest.get('processing_options', {}).get('extraction_method'),
        page_count=manifest.get('page_count'),
        reconciliation_reason='Normal retry completed validated generation ' + result['active_generation'])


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
        job_id=os.environ.get('ARGUS_RAG_RETRY_JOB_ID')
        if job_id:validate_corrected_content_job({'id':job_id},item)
        elif item.get('phase')=='retrieval_attention':raise ValueError('Served failure requires a queued corrected-content approval; no direct writer')
        if item['held'] or item['path']!=str(Path(path).resolve()) or _hash(path)!=expected_hash:raise ValueError('Source changed or held before writer start')
        project=source.split('/')[2] if source.startswith('Projects/Projects - 2026/') else None
        result=ingest(path,source=source,project=project,collection=COLLECTION,extract_fn=extract_pdf,embed_fn=embed,qd_fn=qd)
        receipt={k:result.get(k) for k in ('state','source','chunks','active_generation','canary','published_at')}
        try:
            event = record_completed_retry_ingest(source, path, expected_hash, result)
            receipt['producer_event'] = (event if event.get('state') == 'SKIPPED_EXISTING_HISTORY' else {'phase': event['phase'], 'source': event['source'], 'sha256': event['sha256']})
        except Exception as event_exc:
            # An event-write failure cannot turn an already-published generation
            # into an ingestion failure or silently trigger another ingestion.
            receipt['producer_event'] = {'state': 'FAILED', 'reason': str(event_exc)}
    except Exception as exc:receipt={'source':source,'state':getattr(exc,'state','FAILED'),'reason':str(exc),'old_index_preserved':True}
    print('RETRY_RESULT='+json.dumps(receipt),flush=True)

if __name__=='__main__':
    if sys.argv[1:] == ['--drain']:drain()
    elif len(sys.argv)==5 and sys.argv[1]=='--one':one(*sys.argv[2:])
