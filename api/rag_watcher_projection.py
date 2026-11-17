"""Consumer-only historical watcher projection. Does not clear or rewrite producer state."""
from __future__ import annotations
import copy
import json

ENDPOINT = '/api/biggy/rag/ingest-status'
PROJECTION_FIELDS = frozenset({'acceptance_bound','historical_ledger_phase','watcher_display'})


def project_ingest_status_body(path, method, status, body, *, enrich=None):
    """Call from the existing authenticated 8790 sidecar consumer after bounded read.

    Route/auth/network handling remains owned by routes.py. This helper is inert
    for every other response. Failure keeps original history and adds an explicit
    unavailable diagnostic; it never claims resolution on its own.
    """
    if path != ENDPOINT or method != 'GET' or status != 200:
        return body
    try:
        payload = json.loads(body)
    except (ValueError, TypeError, UnicodeError):
        return body
    if not isinstance(payload,dict) or not isinstance(payload.get('queue'),list):
        return body
    queue = payload['queue']
    # Producer currently caps24; reject unexpected expansion rather than traverse.
    if len(queue)>24:
        payload['watcher_projection']={'state':'unavailable','reason':'queue_bound_exceeded'}
        return (json.dumps(payload,ensure_ascii=False)+'\n').encode('utf-8')
    try:
        if enrich is None:
            from api.rag_problem_actions import enrich_ingest_watcher_queue
            enrich = enrich_ingest_watcher_queue
        projected = enrich(copy.deepcopy(queue))
        if not isinstance(projected,list) or len(projected)!=len(queue):
            raise ValueError('projection_changed_row_count')
        for before,after in zip(queue,projected):
            if not isinstance(before,dict):
                if after!=before: raise ValueError('projection_changed_raw_row')
                continue
            if not isinstance(after,dict): raise ValueError('projection_changed_raw_row')
            if {k:v for k,v in before.items() if k not in PROJECTION_FIELDS}!={k:v for k,v in after.items() if k not in PROJECTION_FIELDS}:
                raise ValueError('projection_changed_historical_evidence')
        payload['queue']=projected
        payload['watcher_projection']={'state':'available','policy':'source_hash_generation_served_acceptance_bound','rows':len(projected)}
    except Exception:
        # Never leak internal paths/exceptions into UI; original history survives.
        payload['watcher_projection']={'state':'unavailable','reason':'guarded_enrichment_unavailable'}
    return (json.dumps(payload,ensure_ascii=False)+'\n').encode('utf-8')
