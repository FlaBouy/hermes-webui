"""Read-only exact-document navigation, separate from engineering answers.

Only current READY source bytes support figure/content lookup. Navigation never
interprets wiring or upgrades readiness. Existing file-serving guards still apply.
"""
from __future__ import annotations

import json
import importlib.util
import sys
import threading
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import urllib.parse

ABSTAIN = 'I do not have sufficient grounded information from the requested source.'
_NAV = re.compile(r'^\s*(?:please\s+)?(?:open|show|find|locate|display|pull)\b', re.I)
_INTERPRET = re.compile(r'\b(?:how|why|should|must|connect|wire|calculate|compatible|compatibility|pairing|clearance|diameter|explain|interpret)\b', re.I)
_STOP = set('a an and at for from in me of on original pdf file manual document page printed physical figure fig the to please show find locate display open pull schematic schematics diagram diagrams drawing drawings'.split())


_VERIFIED_READER = None
_READER_LOCK = threading.Lock()


def _verified_reader():
    # Reuse the installed strict reader without changing the WebUI import path.
    global _VERIFIED_READER
    with _READER_LOCK:
        if _VERIFIED_READER is None:
            name = '_argus_document_location_verified_reader'
            path = Path('/Users/rick/bin/verified_library_reader.py')
            spec = importlib.util.spec_from_file_location(name, path)
            if spec is None or spec.loader is None:
                raise ValueError('verified_reader_unavailable')
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            try:
                spec.loader.exec_module(module)
            except Exception:
                sys.modules.pop(name, None)
                raise
            _VERIFIED_READER = module
        return _VERIFIED_READER


def location_query(query):
    if not isinstance(query, str):
        return ''
    return re.sub(r'^\s*(?:ask\s+(?:argus|jarvis)\s*(?::|to\b)|have\s+(?:argus|jarvis)(?:\s+to)?\b)\s*', '', query, flags=re.I)


def is_location_request(body):
    query = location_query(body.get('query'))
    return (isinstance(query, str) and bool(_NAV.search(query))
            and not _INTERPRET.search(query)
            and (bool(body.get('source')) or bool(re.search(r'\.pdf\b', query, re.I))))


def markdown_text(value):
    return re.sub(r'([\\`*_{}\[\]()#+.!<>|~-])', r'\\\1', str(value))


def _failure(reason):
    return {'rag_needed': True, 'answer': ABSTAIN, 'answer_plain': ABSTAIN,
            'status': 'NEEDS_REVIEW', 'answer_mode': 'document_location',
            'retrieval_route': 'document_location', 'retrieval': [],
            'fail_closed_reason': reason, 'links': [], 'citations': [],
            'chunks_found': 0, 'model_used': None}


def _safe_source(value):
    if (not isinstance(value, str) or not value or any(c in value for c in '\\%?#:')
            or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError('source_escape')
    rel = PurePosixPath(value)
    if value.startswith('/') or ':' in value or '..' in rel.parts or value != rel.as_posix():
        raise ValueError('source_escape')
    if rel.suffix.lower() != '.pdf':
        raise ValueError('pdf_source_required')
    return value


def _source_names(collection):
    root = Path(os.environ.get('ARGUS_REVIEW_STATE_DIR') or Path.home()/'.jarvis_rag_status/project-review/registry')
    with sqlite3.connect((root/'generations.sqlite3').resolve().as_uri()+'?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        keys = db.execute('SELECT key FROM documents').fetchall()
    return [source for (key,) in keys for coll, source in [json.loads(key)] if coll == collection]


def _page_text(page):
    # Captions and native text only; reviewed visual summaries are not synthesized.
    return '\n'.join(str(item.get('text') or '') for item in page.get('items', []) if isinstance(item, dict)) or str(page.get('text') or '')


def _terms(text):
    return {x for x in re.findall(r'[a-z0-9]+', text.lower()) if x not in _STOP}


def locate_document(body, *, collection, lib_root):
    """Return verified physical-page links or a specific fail-closed response."""
    reader = _verified_reader()
    load_ready_binding, _resolve_source_path = reader.load_ready_binding, reader._resolve_source_path
    VerifiedReaderError = reader.VerifiedReaderError
    # The existing repository shim establishes the deployed readiness runtime.
    from api import argus_review_contract  # noqa: F401
    from review_readiness import digest, is_obsolete_source
    query = location_query(body.get('query', ''))
    try:
        explicit = body.get('source')
        if explicit:
            sources = [_safe_source(explicit)]
            if '/' in query and not re.search(r'(?<![\w./\\-])'+re.escape(sources[0])+r'(?![\w./\\-])', query, re.I):
                return _failure('named_source_mismatch')
        else:
            if re.search(r'(?:^|[/\\\s])\.\.[/\\]|file://|[A-Za-z]:[/\\]', query):
                return _failure('source_escape')
            names = _source_names(collection)
            full = [s for s in names if re.search(r'(?<![\w./\\-])'+re.escape(s)+r'(?![\w./\\-])', query, re.I)]
            sources = full or [s for s in names if re.search(r'(?<![\w./\\-])'+re.escape(PurePosixPath(s).name)+r'(?![\w./\\-])', query, re.I)]
        if len(sources) != 1:
            return _failure('source_ambiguous' if sources else 'named_source_missing')
        source = _safe_source(sources[0])
        residual = query
        for name in (source, PurePosixPath(source).name):
            residual = re.sub(re.escape(name), '', residual, flags=re.I)
        if re.search(r'\.pdf\b', residual, re.I):
            return _failure('named_source_mismatch')
        if is_obsolete_source(collection, source):
            return _failure('obsolete_source')
        binding = load_ready_binding(collection, source)
        if binding is None:
            return _failure('unknown_or_unready_source')
        project = body.get('project')
        if project is not None and (not isinstance(project, str) or project != binding.record.get('project')):
            return _failure('project_mismatch')
        if source.startswith('Projects/') and not project:
            # An exact full canonical project path is an explicit navigation
            # scope. A basename cannot silently select a project.
            if source.casefold() not in query.casefold() or not binding.record.get('project'):
                return _failure('project_required')
            project = binding.record['project']
        path = _resolve_source_path(source, Path(lib_root))
        if not path.is_file():
            return _failure('source_file_missing')
        if digest(path) != binding.source_hash:
            return _failure('current_bytes_drift')
        pages = binding.manifest.get('pages') or []
        page_numbers = re.findall(r'\b(?:physical\s+|pdf\s+)?page\s+(\d+)\b', query, re.I)
        # Printed page labels require an explicit mapping, never assumed equal.
        if re.search(r'\bprinted\s+page\b', query, re.I):
            requested = re.search(r'\bprinted\s+page\s+(\S+)', query, re.I)
            pages = [p for p in pages if str(p.get('printed_page')) == requested[1]] if requested else []
        elif page_numbers:
            if len(set(page_numbers)) != 1:
                return _failure('page_ambiguous')
            pages = [p for p in pages if p.get('pdf_page') == int(page_numbers[0])]
        figure = re.search(r'\bfig(?:ure)?\.?\s*(\d+(?:[-.]\d+)+)\b', query, re.I)
        if figure:
            pattern = re.compile(r'\bFigure\s+'+re.escape(figure[1])+r'(?![\d.-])\s*[:.]', re.I)
            pages = [p for p in pages if pattern.search(_page_text(p))]
        elif not page_numbers and not re.search(r'\bprinted\s+page\b', query, re.I):
            rest = query
            for name in (source, PurePosixPath(source).name):
                rest = re.sub(re.escape(name), '', rest, flags=re.I)
            terms = _terms(rest)
            if terms:
                # Require all requested content terms on a caption-bearing page.
                pages = [p for p in pages if terms <= _terms(_page_text(p)) and re.search(r'\bFigure\s+\d', _page_text(p), re.I)]
            else:
                pages = [p for p in pages if p.get('pdf_page') == 1]
        if re.search(r'\b(?:wiring|schematic|pinout|connection\s+diagram)\b', query, re.I):
            pages = [p for p in pages if re.search(r'\b(?:wiring|schematic|pinout|connection\s+diagram)\b', _page_text(p), re.I)]
        if not pages:
            return _failure('page_or_figure_not_found')
        if figure and len(pages) != 1:
            return _failure('page_or_figure_ambiguous')
        if len(pages) > 5:
            return _failure('page_or_figure_ambiguous')
        citations, links = [], []
        for page in pages:
            n = page.get('pdf_page')
            if type(n) is not int or not 1 <= n <= binding.manifest.get('page_count', 0):
                return _failure('invalid_physical_page')
            url = '/api/biggy/rag-file?'+urllib.parse.urlencode({'path': source})+'#page='+str(n)
            labels = re.findall(r'\bFigure\s+\d+(?:[-.]\d+)+\s*:[^\n]+', _page_text(page))
            if figure:
                labels = [label for label in labels if re.match(r'Figure\s+'+re.escape(figure[1])+r'\s*:', label, re.I)]
            label = '; '.join(labels) if labels else PurePosixPath(source).name
            citation = {'source': source, 'source_hash': binding.source_hash, 'source_sha256': binding.source_hash,
                        'generation': binding.active_generation, 'quality_state': 'verified', 'pdf_page': n, 'physical_page': n,
                        'printed_page': page.get('printed_page'), 'support': label, 'project': binding.record.get('project'),
                        'citation_only': True, 'url': url}
            citations.append(citation)
            links.append({**citation, 'markdown': '['+markdown_text(PurePosixPath(source).name)+' — PDF page '+str(n)+']('+url+')'})
        plain = 'Located in the original document:\n'+'\n'.join(c['support']+' — PDF page '+str(c['pdf_page']) for c in citations)
        return {'rag_needed': True, 'answer': markdown_text(plain)+'\n\n'+'\n'.join(l['markdown'] for l in links),
                'answer_plain': plain, 'status': 'LOCATED', 'answer_mode': 'document_location',
                'engineering_answer_status': 'NOT_EVALUATED', 'retrieval_route': 'document_location',
                'retrieval': citations, 'citations': citations, 'links': links, 'chunks_found': len(citations),
                'collection': collection, 'model_used': None}
    except VerifiedReaderError as exc:
        return _failure(exc.reason)
    except (OSError, ValueError, sqlite3.Error) as exc:
        return _failure(str(exc) if isinstance(exc, ValueError) else type(exc).__name__)
