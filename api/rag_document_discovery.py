"""Bounded current-Library part discovery; targets are internal transport data only."""
from __future__ import annotations
import hashlib,json,math,os,re,sqlite3,time
from pathlib import Path
from api.rag_document_location import _safe_source,_page_text,_verified_reader,is_location_request

class DiscoveryRefused(ValueError):pass

SOURCE_FILE_BYTES=100*1024*1024
SOURCE_TOTAL_BYTES=200*1024*1024

def discovery_intent(text):
    if not isinstance(text,str) or not 1<=len(text)<=1000:return None
    if re.search(r'\.pdf\b',text,re.I):return None  # Exact named-file path remains unchanged.
    direct=re.sub(r'^\s*(?:hey\s+)?biggy\b\s*[:,]?\s*','',text,flags=re.I)
    delegated=bool(re.search(r'\b(?:ask|have|tell)\s+(?:argus|jarvis)\b|^\s*(?:argus|jarvis)\b',text,re.I))
    if not delegated and not re.search(r'^\s*(?:please\s+)?(?:find|pull|open|show|locate|display|get|retrieve)\b',direct,re.I):return None
    if not re.search(r'\b(?:pull|find|locate|open|show|display|get|retrieve)\b',text,re.I):return None
    if not re.search(r'\b(?:schematics?|wiring|diagrams?|manuals?|datasheets?|documents?)\b',text,re.I):return None
    # Negative web instructions still belong to the Library lane. A genuinely
    # affirmative web request is left to its existing governed web route.
    scope_text=re.sub(r"\b(?:do\s+not|don't|not|never|no)\s+(?:(?:use|search|look|go|from|on|fetch|download)\s+)?(?:(?:from|on|to|for)\s+)?(?:the\s+)?(?:web|internet|online|website)\b",'',text,flags=re.I)
    if re.search(r'\b(?:web|website|internet|online)\b',scope_text,re.I):return None
    parts={p.upper() for p in re.findall(r'(?<![A-Z0-9-])([A-Z0-9]{2,16}(?:-[A-Z0-9]{1,16}){1,4})(?![A-Z0-9-])',text,re.I) if any(c.isdigit() for c in p) and any(c.isalpha() for c in p)}
    reason='part_identifier_required' if not parts else 'part_identifier_ambiguous' if len(parts)!=1 else None
    if re.search(r'\b(?:email|publish|delete|modify|configure|calculate|explain|interpret|should|must|connect|wire)\b',text,re.I):reason='unsupported_discovery_scope'
    return {'part':next(iter(parts)) if len(parts)==1 else None,'original_text_sha256':hashlib.sha256(text.encode()).hexdigest(),'wiring':bool(re.search(r'\b(?:wiring|schematics?|diagrams?)\b',text,re.I)),'refusal_reason':reason}

def _check_deadline(deadline):
    if time.monotonic()>deadline:raise DiscoveryRefused('discovery_time_budget_exceeded')

def _catalog_candidates(part,deadline):
    root=Path(os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')
    deadline=min(deadline,time.monotonic()+4)
    try:
        with sqlite3.connect((root/'generations.sqlite3').resolve().as_uri()+'?mode=ro',uri=True) as db:
            db.execute('PRAGMA query_only=ON');db.set_progress_handler(lambda:int(time.monotonic()>deadline),1000);db.execute('BEGIN')
            # Search actual indexed manifest text across the global collection,
            # never just an inferred filename family or first matching manual.
            rows=db.execute("SELECT key,active,length(record) FROM documents WHERE json_extract(key,'$[0]')=? AND lower(json_extract(key,'$[1]')) NOT LIKE 'projects/%' AND record LIKE ? ORDER BY key LIMIT 17",('jarvis_kb','%'+part+'%')).fetchall()
            if len(rows)>16 or sum(r[2] for r in rows)>64*1024*1024 or any(r[2]>16*1024*1024 for r in rows):raise DiscoveryRefused('catalog_search_budget_exceeded')
            result=[{'source':json.loads(k)[1],'active':active} for k,active,_ in rows];db.rollback();return result
    except sqlite3.OperationalError as error:
        raise DiscoveryRefused('catalog_time_budget_exceeded' if time.monotonic()>deadline else 'catalog_unavailable') from error

def _part_page(page,part,wiring):
    text=_page_text(page).replace('\\n','\n')
    exact=re.compile(r'(?<![A-Z0-9-])'+re.escape(part)+r'(?![A-Z0-9-])',re.I)
    if not exact.search(text):return None
    if page.get('quality_state')!='verified' or page.get('processed') is not True:raise DiscoveryRefused('matching_page_unverified')
    if re.search(r'\btable of contents\b',text,re.I):return None
    token=r'[A-Z0-9]{2,16}(?:-[A-Z0-9]{1,16}){1,4}'
    model_line=re.compile(token+r'(?:\s*,\s*'+token+r')*',re.I)
    diagram=re.compile(r'\b(?:simplified\s+schematic|connection\s+diagram|wiring\s+diagram(?!s)|terminal\s+(?:wiring|connections?)|nonisolated\s+wiring|isolated\s+wiring|pinout)\b',re.I)
    items=[]
    for item in page.get('items') or []:
        b=item.get('bbox') or {};value=str(item.get('text') or '').strip()
        if item.get('content_layer')!='source' or b.get('coord_origin')!='TOPLEFT':continue
        if not all(type(b.get(k)) in (int,float) and math.isfinite(b[k]) for k in ('l','t','r','b')):continue
        if not 0<=b['t']<b['b']<=100000 or b['l']>=b['r']:continue
        items.append((value,b))
    labels=[(v,b) for v,b in items if model_line.fullmatch(v)]
    if not labels:return None
    # Native geometry separates a part heading from a different variant's
    # schematic lower on the same page; text extraction order is insufficient.
    header_height=max(b['b']-b['t'] for _,b in labels)
    headers=[(v,b) for v,b in labels if b['b']-b['t']>=.8*header_height]
    supports=[]
    for heading,b in headers:
        if not exact.search(heading):continue
        bottom=min((other['t'] for value,other in headers if other['t']>b['t'] and not exact.search(value)),default=100000)
        anchors=[diagram.search(v) for v,box in items if b['t']<=box['t']<bottom and diagram.search(v)]
        if wiring and not anchors:continue
        supports.append((heading+' — '+anchors[0].group(0) if anchors else heading)[:240])
    return supports[0] if len(set(supports))==1 else None

def resolve_discovery(text,*,candidates=None,reader=None,lib_root=None,deadline=None):
    intent=discovery_intent(text)
    if intent is None:raise DiscoveryRefused('not_part_discovery')
    if intent['refusal_reason']:raise DiscoveryRefused(intent['refusal_reason'])
    deadline=time.monotonic()+8 if deadline is None else deadline;_check_deadline(deadline)
    candidates=_catalog_candidates(intent['part'],deadline) if candidates is None else candidates
    if not candidates:raise DiscoveryRefused('part_not_in_current_index')
    if len(candidates)>16:raise DiscoveryRefused('catalog_search_budget_exceeded')
    reader=_verified_reader() if reader is None else reader
    if lib_root is None:
        from api.argus_world import resolve_rag_library_root
        lib_root=resolve_rag_library_root()
    if lib_root is None:raise DiscoveryRefused('library_root_unavailable')
    hits=[];universe=[];page_budget=0;byte_budget=0
    for candidate in candidates:
        _check_deadline(deadline)
        source=_safe_source(candidate['source'])
        if source.lower().startswith('projects/'):raise DiscoveryRefused('project_scope_required')
        binding=reader.load_ready_binding('jarvis_kb',source)
        if binding is None or binding.active_generation!=candidate['active']:raise DiscoveryRefused('candidate_generation_unready_or_changed')
        if binding.record.get('project'):raise DiscoveryRefused('project_scope_required')
        path=reader._resolve_source_path(source,Path(lib_root));size=path.stat().st_size
        if size>SOURCE_FILE_BYTES or byte_budget+size>SOURCE_TOTAL_BYTES:raise DiscoveryRefused('source_read_budget_exceeded')
        digest=hashlib.sha256();file_bytes=0
        with path.open('rb') as stream:
            while True:
                _check_deadline(deadline)
                remaining=min(SOURCE_FILE_BYTES-file_bytes,SOURCE_TOTAL_BYTES-byte_budget)
                # Refuse at the boundary rather than read beyond either cap,
                # even when a source grows after stat. Exact-cap files abstain.
                if remaining<=0:raise DiscoveryRefused('source_read_budget_exceeded')
                block=stream.read(min(1024*1024,remaining))
                _check_deadline(deadline)
                if not block:break
                file_bytes+=len(block);byte_budget+=len(block)
                if file_bytes>SOURCE_FILE_BYTES or byte_budget>SOURCE_TOTAL_BYTES:raise DiscoveryRefused('source_read_budget_exceeded')
                digest.update(block)
        if digest.hexdigest()!=binding.source_hash:raise DiscoveryRefused('current_source_hash_changed')
        pages=binding.manifest.get('pages') or [];page_budget+=len(pages)
        if page_budget>4096:raise DiscoveryRefused('page_search_budget_exceeded')
        universe.append((source,binding.source_hash,binding.active_generation))
        for page in pages:
            _check_deadline(deadline)
            support=_part_page(page,intent['part'],intent['wiring'])
            if not support:continue
            n=page.get('pdf_page')
            if type(n)is not int or not 1<=n<=binding.manifest.get('page_count',0):raise DiscoveryRefused('invalid_native_page')
            hits.append({'source':source,'source_hash':binding.source_hash,'generation':binding.active_generation,'pdf_page':n,'support':support})
    unique={(h['source'],h['source_hash'],h['generation'],h['pdf_page']):h for h in hits}
    if len(unique)!=1:raise DiscoveryRefused('part_page_ambiguous' if unique else 'part_diagram_page_missing')
    _check_deadline(deadline)
    hit=next(iter(unique.values()));query='Open '+hit['source']+' PDF page '+str(hit['pdf_page'])
    if not is_location_request({'query':query}):raise DiscoveryRefused('derived_navigation_unqualified')
    return {**intent,**hit,'query':query,'catalog_binding_sha256':hashlib.sha256(json.dumps(sorted(universe),separators=(',',':')).encode()).hexdigest()}

def revalidate_discovery(text,expected,**ports):
    current=resolve_discovery(text,**ports)
    if current!=expected:raise DiscoveryRefused('discovery_authority_changed')
    return current
