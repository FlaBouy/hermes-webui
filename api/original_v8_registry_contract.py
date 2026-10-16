"""Pure proposed wire producer only. No upstream imports, IO, grants or transport."""
import hashlib
import json
import re
from datetime import datetime
from urllib.parse import urlsplit

VENDOR_SHA = 'd1a904cb6907caba817b1e4ea7e4e1567744a02d56a8b3a0808a331fc33eb8f6'
NAMESPACE = 'original_armory_registry'
REGISTRY_ENDPOINT = 'https://registry.modelcontextprotocol.io/v0/servers'
SCOPE = 'qualified_original_armory_registry_discovery_only'
GAPS = {'registry_query_failed', 'registry_response_invalid', 'registry_response_limit', 'registry_retained_result_unavailable'}

def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)

def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()

def text(value, bound):
    return type(value) is str and 0 < len(value) <= bound and value == value.strip() and not any(ord(c)<32 for c in value)

def sha(value):
    return type(value) is str and len(value)==64 and all(c in '0123456789abcdef' for c in value)

def capability(profile, sid):
    if profile != 'biggy' or not text(sid,128): raise ValueError('registry_scope')
    return {'namespace':NAMESPACE,'profile':profile,'session_id':sid,'qualified':True,
            'description':'Read public original MCP registry discovery or exact retained selection; never connect, install or invoke tools',
            'operations':['search','detail'],'revision_field':'record_revision',
            'provenance_fields':['vendor_sha256','source_observed_at'],
            'max_result_bytes':2097152,'execution_supported':False,
            'inventory_scope':'original_v8_registry_bounded_discovery',
            'owner_approval_coverage':'not_an_approval_queue'}

def selection(value):
    if type(value) is not dict or value.get('namespace')!=NAMESPACE: raise ValueError('registry_selector')
    if value.get('operation')=='search':
        if set(value)!={'namespace','operation','query','limit'} or not text(value['query'],200) or type(value['limit']) is not int or value['limit']!=8:
            raise ValueError('registry_search_selector')
    elif value.get('operation')=='detail':
        if set(value)!={'namespace','operation','search_request_id','search_revision','candidate_id','candidate_revision'}:
            raise ValueError('registry_detail_selector')
        if not text(value['search_request_id'],128) or not sha(value['search_revision']) or not sha(value['candidate_revision']) or value['candidate_id']!='registry-'+value['candidate_revision']:
            raise ValueError('registry_detail_identity')
    else: raise ValueError('registry_operation')
    return value

def request(selector, *, profile, session_id, request_id, operation_id):
    selection(selector); capability(profile,session_id)
    if not text(request_id,128) or not text(operation_id,200): raise ValueError('registry_request_identity')
    return {'request_id':request_id,'operation_id':operation_id,'profile':profile,'session_id':session_id,**selector}

def candidate(value):
    if type(value) is not dict or set(value)!={'name','full_name','description','url','package','runner'}: raise ValueError('registry_candidate_keys')
    if not text(value['name'],256) or not text(value['full_name'],512): raise ValueError('registry_candidate_name')
    for key,bound in [('description',220),('url',2048),('package',256),('runner',3)]:
        if type(value[key]) is not str or len(value[key])>bound or any(ord(c)<32 for c in value[key]): raise ValueError('registry_candidate_text')
    if not value['url'] and not value['package']: raise ValueError('registry_candidate_missing_target')
    if value['url']:
        u=urlsplit(value['url'])
        if u.scheme!='https' or not u.hostname or u.username or u.password or u.fragment: raise ValueError('registry_candidate_url')
    if value['package'] and value['runner'] not in ('npx','uvx'): raise ValueError('registry_candidate_runner')
    if not value['package'] and value['runner']: raise ValueError('registry_candidate_runner')
    return value

def row(value):
    candidate(value)
    revision=digest(value)
    return {'id':'registry-'+revision,'record_revision':revision,'candidate':value,'vendor_sha256':VENDOR_SHA}

def packet(req, candidates, *, observed_at, gaps=()):
    select={k:v for k,v in req.items() if k not in ('profile','session_id','request_id','operation_id')}
    selection(select)
    if req != request(select, **{k:req[k] for k in ('profile','session_id','request_id','operation_id')}): raise ValueError('registry_request')
    if type(candidates) is not list or len(candidates)>(8 if select['operation']=='search' else 1): raise ValueError('registry_row_limit')
    if type(gaps) not in (list,tuple) or list(gaps)!=sorted(set(gaps)) or any(g not in GAPS for g in gaps): raise ValueError('registry_gaps')
    if not text(observed_at,40) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})', observed_at): raise ValueError('registry_clock')
    dt=datetime.fromisoformat(observed_at)
    if dt.tzinfo is None: raise ValueError('registry_clock')
    rows=[row(c) for c in candidates]
    if len({r['id'] for r in rows})!=len(rows): raise ValueError('registry_duplicate')
    if select['operation']=='detail' and (not gaps and (len(rows)!=1 or rows[0]['id']!=select['candidate_id'])): raise ValueError('registry_detail_unbound')
    if select['operation']=='detail' and gaps and list(gaps)!=['registry_retained_result_unavailable']: raise ValueError('registry_detail_gap')
    if select['operation']=='search' and 'registry_retained_result_unavailable' in gaps: raise ValueError('registry_search_gap')
    if gaps and rows: raise ValueError('registry_failed_partial_projection')
    value={'schema':'core.original-armory-registry.v1',**{k:req[k] for k in ('namespace','profile','session_id','request_id','operation_id','operation')},
           'selector_hash':digest(select),'source_observed_at':observed_at,'source_revision':digest(rows),'complete':not gaps,'rows':rows,'gaps':list(gaps),
           'vendor_sha256':VENDOR_SHA,'inventory_scope':'original_v8_registry_bounded_discovery','execution_supported':False,'owner_approval_coverage':'not_an_approval_queue'}
    if len(canonical(value).encode())>2097152: raise ValueError('registry_packet_size')
    return value

def validate_packet(value, req, admitted_capabilities):
    expected_cap=capability(req['profile'],req['session_id'])
    if canonical(admitted_capabilities)!=canonical([expected_cap]): raise ValueError('registry_capabilities')
    if type(value) is not dict: raise ValueError('registry_packet')
    rows=value.get('rows')
    if type(rows) is not list or any(type(r) is not dict or set(r)!={'id','record_revision','candidate','vendor_sha256'} for r in rows): raise ValueError('registry_rows')
    expected=packet(req,[r['candidate'] for r in rows],observed_at=value.get('source_observed_at'),gaps=value.get('gaps'))
    if canonical(value)!=canonical(expected): raise ValueError('registry_packet_binding')
    return value


def selected_candidate(search_packet, selector, *, retained_search_request, admitted_capabilities, profile, session_id):
    """Caller first loads actual saved Core chain + existing reservation; not client proof.

    No network fallback. Caller rejects expired/unqualified retention before lookup.
    """
    selection(selector)
    validate_packet(search_packet,retained_search_request,admitted_capabilities)
    if selector['operation']!='detail' or search_packet['operation']!='search' or search_packet['complete'] is not True or search_packet['gaps']:
        raise ValueError('registry_not_selectable')
    if (profile!='biggy' or retained_search_request['profile']!=profile
        or retained_search_request['session_id']!=session_id
        or selector['search_request_id']!=retained_search_request['request_id']
        or search_packet['source_revision']!=selector['search_revision']):
        raise ValueError('registry_retained_identity')
    matches=[r for r in search_packet['rows'] if r['id']==selector['candidate_id'] and r['record_revision']==selector['candidate_revision']]
    if len(matches)!=1: raise ValueError('registry_selection_not_retained')
    return matches[0]['candidate']
