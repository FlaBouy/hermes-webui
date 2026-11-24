"""Read-only, source/hash-bound projection; never rewrites producer history."""
from __future__ import annotations
import collections,json,os,sqlite3
from pathlib import Path

def review_snapshot(registry=None,cohort=None):
    """Memoized (api/rag_snapshot_cache.py): reused until the registry, cohort or attention files change."""
    from api.rag_snapshot_cache import memo
    root=Path(registry or os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')
    policy=Path(cohort or root/'backlog-cohort.json')
    paths=[root/'generations.sqlite3',root/'generations.sqlite3-wal',policy,root/'review-attention.json']
    return memo('review_snapshot',(str(root),str(policy)),paths,lambda:_review_snapshot_uncached(registry,cohort),
                keep=lambda v:bool(v.get('available')))

def _review_snapshot_uncached(registry=None,cohort=None):
    root=Path(registry or os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')
    policy=Path(cohort or root/'backlog-cohort.json')
    try:
        spec=json.loads(policy.read_text());assert spec['schema']=='argus.review.backlog.v1' and spec['collection']=='jarvis_kb'
        expected={r['source']:r for r in spec['sources']};assert len(expected)==len(spec['sources'])
        uri=(root/'generations.sqlite3').absolute().as_uri()+'?mode=ro'
        # Project only small receipt fields; never materialize page text/bboxes for status polling.
        with sqlite3.connect(uri,uri=True) as db:
            raw=db.execute("""SELECT key,active,json_object(
                'state',json_extract(record,'$.state'),
                'manifest',json_object('source_hash',json_extract(record,'$.manifest.source_hash')),
                'active_generation',json_extract(record,'$.active_generation'),
                'chunks',json_extract(record,'$.chunks'),
                'canary',json_object('passed',CASE WHEN json_type(record,'$.canary.passed')='true' THEN 1 ELSE 0 END),
                'published_at',json_extract(record,'$.published_at'),
                'error',json_extract(record,'$.error')) FROM documents""").fetchall()
        records={json.loads(k)[1]:(a,json.loads(r)) for k,a,r in raw if json.loads(k)[0]=='jarvis_kb'}
    except (OSError,ValueError,KeyError,TypeError,AssertionError,sqlite3.Error):
        return {'available':False,'reason':'Project-review registry/cohort unavailable or unqualified','counts':{},'rows':{}}
    # Optional source-bound display evidence; never changes readiness or registry records.
    try:
        attention=json.loads((root/'review-attention.json').read_text())
        attention=attention['rows'] if isinstance(attention,dict) and attention.get('schema')=='argus.review.attention.v1' else {}
        if not isinstance(attention,dict):attention={}
    except (OSError,ValueError,KeyError,TypeError):attention={}
    counts=collections.Counter();rows={}
    for source,bound in expected.items():
        active,r=records.get(source,(None,{}));manifest=r.get('manifest') or {};h=manifest.get('source_hash');state=r.get('state','UNVERIFIED');disposition=bound.get('disposition')
        if disposition=='obsolete_excluded' and h==bound.get('source_hash') and active is None:
            outcome='obsolete_excluded'
        elif disposition=='test_only_excluded' and active is None:
            # Explicit owner/repository exclusion is an intake policy, not a fidelity or current-file pass.
            outcome='test_only_excluded'
        elif disposition=='parked_owner_decision':outcome='parked_owner_decision'
        elif state=='READY' and active and active==r.get('active_generation') and h==bound.get('source_hash') and type(r.get('chunks')) is int and r['chunks']>0 and r.get('canary',{}).get('passed') == 1:
            outcome='verified_generation'
        elif state in {'INGESTING','OCR_RUNNING','INDEXING','VALIDATING','RETRYING'}:outcome='processing'
        elif state=='FAILED':outcome='failed'
        else:outcome='review_required'
        counts[outcome]+=1
        rows[source]={'outcome':outcome,'registry_state':state,'source_hash':h,'published_at':r.get('published_at'),'generation':active,'reason':r.get('error') or '', 'cohort':bound['cohort'],'review_source_hash':bound.get('source_hash'),'review_version_qualified':h is None or h==bound.get('source_hash')}
        note=attention.get(source,{})
        if isinstance(note,dict) and note.get('source_hash')==bound.get('source_hash') and note.get('outcome')==outcome and (h is None or h==bound.get('source_hash')) and outcome in {'review_required','parked_owner_decision'}:
            for field in ('required_action','reviewed_at','source_id'):
                if isinstance(note.get(field),str):rows[source][field]=note[field][:1024]
    counts['total']=len(expected)
    return {'available':True,'scope':'216-source project-review cohort; separate from global Library ledger','counts':dict(counts),'rows':rows,'registry_counts':dict(collections.Counter(r.get('state','UNVERIFIED') for a,r in records.values()))}

def qualify_global_row(row,snapshot):
    """Return presentation copy; the old global row and registry remain intact."""
    p=snapshot.get('rows',{}).get(row['source'])
    if not p:return row
    out=dict(row);out['project_review_outcome']=p['outcome'];out['retained_global_phase']=row['phase']
    if p['outcome']=='verified_generation':
        out.update(state='complete',phase='indexed',resolution='project_review_generation',reason='Verified Project Review generation; prior global phase retained in evidence')
    elif p['outcome'] in {'review_required','failed','parked_owner_decision'}:
        out.update(state='parked' if p['outcome']=='parked_owner_decision' else 'issue',phase='failed' if p['outcome']=='failed' else 'project_review_required',reason=p['reason'] or 'Project Review source requires validation; retained global phase is not a live job')
    elif p['outcome'] in {'obsolete_excluded','test_only_excluded'}:
        out.update(state='complete',phase='resolved',resolution=p['outcome'],reason='Excluded from production backlog; retained original receipt; not an ingestion pass')
    for field in ('required_action','reviewed_at','source_id','review_source_hash','review_version_qualified'):
        if field in p:out[field]=p[field]
    return out

def source_exclusion(source,snapshot,collection='jarvis_kb'):
    from pathlib import PurePosixPath
    if collection!='jarvis_kb':return None
    if any(part.casefold()=='void' for part in PurePosixPath(source).parts[:-1]):
        return {'disposition':'obsolete_excluded','reason':'Owner-designated obsolete revision in a Void folder; preserved, excluded from production readiness.'}
    row=snapshot.get('rows',{}).get(source,{})
    if row.get('outcome') in {'obsolete_excluded','test_only_excluded'}:
        return {'disposition':row['outcome'],'reason':'Source-bound exclusion policy; original receipt preserved; not an ingestion pass.'}
    return None
