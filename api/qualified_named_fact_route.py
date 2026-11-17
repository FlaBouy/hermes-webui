"""Narrow normal-composer Library facts; qualified source quotations, never a model answer."""
from __future__ import annotations
import hashlib
import json
import re
import time
from pathlib import PurePosixPath
from urllib.parse import quote
from urllib.request import Request, ProxyHandler, build_opener, HTTPRedirectHandler

_ENDPOINT = 'http://127.0.0.1:5004/rag'
_MAX_REPLY = 2 * 1024 * 1024
_ABSTAIN = 'I do not have sufficient grounded information from the requested source.'
_NAMED_FACT = re.compile(r'^\s*(?:according\s+to|from|in)\s+["“]?(?P<title>[^\n?]+?\.(?:pdf|docx?|xlsx))["”]?\s*[,;:]?\s+(?P<question>(?:what|which|where|when|why|how|is|are|does|do|can)\b.+?)\s*$', re.I)
_CODING = re.compile(r'\b(?:implement|refactor|debug|write\s+(?:a\s+)?(?:script|code|function|program)|unit\s+tests?|python|javascript|typescript|git|commit|repository|parser|rename|delete|ingest|re[- ]?index|deploy)\b', re.I)
_RELATION = re.compile(r'\b(?:pair(?:ing|ed|s)?|compatible|compatibility|mate(?:s|d)?|interconnect(?:s|ed|ion)?|works with|connect(?:s|ed)? to|goes with|mate to|interchange(?:able|s)? with)\b', re.I)
_PART = re.compile(r'\b(?:[a-z]{2,}-\d+[a-z0-9]*|1756[-\s]?[a-z0-9]+|\d{4}-[a-z]{2,}\d*)\b', re.I)


def _named_source(value):
    if isinstance(value, str) and PurePosixPath(value).suffix.lower() == '.xlsx':
        # XLSX is a separate, locally admitted fact format. Preserve the global
        # core-document format gate and its canonical Library path protections.
        if (not 0 < len(value) <= 2048 or value != value.strip()
                or any(c in value for c in "\\%?#:")
                or any(ord(c) < 32 or ord(c) == 127 for c in value)
                or value.startswith('/') or PurePosixPath(value).as_posix() != value
                or any(part in {'', '.', '..'} for part in value.split('/'))):
            raise ValueError('workbook source is not canonical')
        from api.smedley_document_route import library_relpath_from_source
        if library_relpath_from_source(value) != value:
            raise ValueError('workbook source is not canonical')
        return value
    from api.core_document_source import _source
    return _source(value)


def _xlsx_question_locator(prompt):
    if not isinstance(prompt, str):
        return None
    named = _NAMED_FACT.fullmatch(prompt)
    question = named.group('question') if named else prompt
    match = re.fullmatch(r'(?:what|which)\b.+?\bat\s+([^!\n?]{1,31})!([A-Z]{1,3})([1-9][0-9]{0,6})\s*\??', question, re.I)
    if not match:
        return None
    sheet, letters, row = match.groups()
    if (sheet != sheet.strip() or any(c in sheet for c in '[]:*?/\\')
            or any(ord(c) < 32 or ord(c) == 127 for c in sheet)):
        return None
    column = 0
    for letter in letters.upper():
        column = column * 26 + ord(letter) - ord('A') + 1
    if column > 16384 or int(row) > 1048576:
        return None
    return sheet + '!' + letters.upper() + row


def _validate_xlsx_cell(cite, prompt):
    expected = _xlsx_question_locator(prompt)
    locator = cite.get('source_locator')
    if (not expected or not isinstance(locator, str) or locator.casefold() != expected.casefold()
            or cite.get('source_format') != 'xlsx'
            or cite.get('pdf_page') is not None or cite.get('printed_page') is not None):
        raise ValueError('workbook sheet/cell authority is incomplete')
    items = cite.get('items')
    if not isinstance(items, list) or len(items) != 1 or not isinstance(items[0], dict):
        raise ValueError('workbook citation must identify one stored cell')
    cell = items[0]
    required = {'cell_formula', 'cell_cached_value', 'cached_error_literal', 'raw_v', 'cell_type'}
    if (not required <= cell.keys() or cell.get('label') != 'xlsx_cell'
            or cell.get('content_layer') != 'source' or cell.get('source_locator') != locator
            or cell.get('text') != cite.get('support')):
        raise ValueError('workbook cell provenance is incomplete')
    if (cell['cell_type'] == 'e' and (not isinstance(cell['cached_error_literal'], str)
            or cell['cached_error_literal'] != cell['raw_v']
            or cell['cached_error_literal'] != cell['cell_cached_value'])):
        raise ValueError('workbook cached error literal is inconsistent')
    if re.search(r'\bformula\b', prompt, re.I) and cell['cell_formula'] is None:
        raise ValueError('requested cell has no stored formula')


def named_fact_target(prompt, body):
    if not isinstance(prompt, str) or len(prompt) > 4000 or not isinstance(body, dict):
        return None
    if any(body.get(k) for k in ('attachments', 'project', 'source', 'workspace_discussion', 'original_directory_recovery', 'voice_transport', 'biggy_local_voice', 'ptt_owned_tts')):
        return None
    if any(k in body for k in ('workspace_discussion', 'original_directory_recovery', 'project', 'source')):
        return None
    if prompt.startswith('/') or '<retrieved_library_context>' in prompt:
        return None
    from api.specialist_document import is_antigravity_task
    if is_antigravity_task(prompt) or _CODING.search(prompt):
        return None
    lower = prompt.lower()
    # Keep the established engineering, pairing and project contracts in charge.
    if ('clearance' in lower and 'hole' in lower) or ('ifm' in lower and re.search(r'1756[-\s]?[a-z0-9]+', lower)):
        return None
    if _RELATION.search(prompt) and (_PART.search(prompt) or re.search(r'\b\d{2}-\d{2,}[a-z0-9]*\b|\b0\d{4}(?:-[a-z0-9]+)?\b', prompt, re.I)):
        return None
    if re.search(r'\b(?:project|projects|specification|specifications)\b', prompt, re.I):
        return None
    match = _NAMED_FACT.fullmatch(prompt)
    if not match:
        return None
    target = match.group('title').strip()
    if len(re.findall(r'\.(?:pdf|docx?|xlsx)\b', target, re.I)) != 1:
        return None
    try:
        _named_source(target)
    except ValueError:
        return None
    if target.casefold().startswith('projects/'):
        return None
    if target.lower().endswith('.xlsx') and _xlsx_question_locator(prompt) is None:
        return None
    return target


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError('qualified reader redirect refused')


def read_qualified_reply(prompt):
    # Fixed installed local owner, no configurable URL and no auth/cookies forwarded.
    body = json.dumps({'query': prompt, 'speak': False}).encode()
    req = Request(_ENDPOINT, body, {'Content-Type': 'application/json'}, method='POST')
    with build_opener(ProxyHandler({}), _NoRedirect()).open(req, timeout=15) as response:
        if response.status != 200 or response.headers.get_content_type() != 'application/json':
            raise ValueError('qualified reader response invalid')
        raw = response.read(_MAX_REPLY + 1)
    if len(raw) > _MAX_REPLY:
        raise ValueError('qualified reader response too large')
    return json.loads(raw), hashlib.sha256(raw).hexdigest()


def validate_qualified_reply(payload, target, *, prompt=None):
    if not isinstance(payload, dict) or payload.get('answer_mode') != 'source_quotations' or payload.get('model_used', 'missing') is not None:
        raise ValueError('unqualified answer mode')
    citations = payload.get('citations') or []
    if not isinstance(citations, list) or len(citations) > 3:
        raise ValueError('invalid citations')
    if not citations:
        if payload.get('links') or payload.get('answer_plain') != _ABSTAIN:
            raise ValueError('unsupported response is not an honest abstention')
        return _ABSTAIN, []
    if target.lower().endswith('.xlsx') and len(citations) != 1:
        raise ValueError('workbook lookup must return exactly one cell citation')
    sources = set()
    for cite in citations:
        if not isinstance(cite, dict):
            raise ValueError('invalid citation')
        source = _named_source(cite.get('source'))
        if source.casefold().startswith('projects/'):
            raise ValueError('project source requires its project contract')
        expected = target.casefold()
        if (source.casefold() if '/' in target else PurePosixPath(source).name.casefold()) != expected:
            raise ValueError('citation is outside the exact requested source')
        sources.add(source)
        if (not re.fullmatch(r'[a-f0-9]{64}', str(cite.get('source_hash') or ''))
                or not re.fullmatch(r'[a-f0-9]{32}', str(cite.get('generation') or ''))
                or cite.get('quality_state') != 'verified'
                or not str(cite.get('support') or '').strip()
                or cite.get('quotation_kind') != 'source_chunk'):
            raise ValueError('citation authority is incomplete')
        if source.lower().endswith('.pdf') and (type(cite.get('pdf_page')) is not int or cite['pdf_page'] < 1):
            raise ValueError('PDF source page is unavailable')
        if source.lower().endswith('.xlsx'):
            _validate_xlsx_cell(cite, prompt)
    if len(sources) != 1:
        raise ValueError('requested title is ambiguous')
    answer = '\n\n'.join(c['support'] for c in citations)
    if payload.get('answer_plain') != answer:
        raise ValueError('answer is not the actual source quotations')
    # Never trust upstream generated URLs; bind links to validated source/page.
    links = []
    for cite in citations:
        if cite['source'].lower().endswith('.xlsx'):
            links.append(PurePosixPath(cite['source']).name + ' · sheet/cell '
                         + cite['source_locator'] + ' · Workbook preview unavailable here.')
            continue
        url = '/api/biggy/rag/preview/' + quote(cite['source'], safe='/')
        page = cite.get('pdf_page')
        if type(page) is int:
            url += '#page=' + str(page)
        title = PurePosixPath(cite['source']).name.replace('\\', '\\\\').replace('[', '\\[').replace(']', '\\]')
        links.append(f'[{title}' + (f' · PDF page {page}' if type(page) is int else '') + f']({url})')
    return '**Verified source quotations — no model used.**\n\n' + answer + '\n\n**Sources:**\n' + '\n'.join(links), citations


def handle_named_fact(handler, session, body, prompt, *, send, bad, session_lock, reader=read_qualified_reply):
    # HTTP senders intentionally return None. Report ownership independently,
    # so a completed/error response can never fall through to model dispatch.
    def sent(payload):
        send(handler, payload)
        return True

    def rejected(message, status):
        bad(handler, message, status)
        return True

    text_only = body.get('text_only') is True or body.get('suppress_speech') is True
    if 'text_only' in body and type(body['text_only']) is not bool:
        return rejected('text_only must be a boolean', 400)
    if text_only and (body.get('speak') is not False or body.get('suppress_speech') is not True):
        return rejected('Text-only request is missing its speech suppression contract', 400)
    target = named_fact_target(prompt, body)
    eligible = getattr(session, 'profile', None) == 'biggy' and getattr(session, 'agent_runtime', None) == 'opencode' and target is not None
    if not eligible:
        if text_only:
            # The normal OpenCode client prepared this exact request before
            # POST. Close only its unstarted reservation; retain its draft.
            from api.opencode_start_gate import identity, session_fence, store
            sid, rid, digest = identity(body)
            if sid == session.session_id and getattr(session, 'agent_runtime', None) == 'opencode':
                with session_lock(sid), session_fence(getattr(session, 'profile', None) or 'default', sid):
                    fence = store(getattr(session, 'profile', None) or 'default')
                    row = fence.observe(getattr(session, 'profile', None) or 'default', rid)
                    if (row and row['state'] == 'prepared' and row['session_id'] == sid
                            and row['payload_digest'] == digest):
                        fence.cancel_prepared(getattr(session, 'profile', None) or 'default', sid, rid, digest)
            return rejected('Text-only next-send is available for explicit Library document fact questions. Nothing was dispatched.', 400)
        return False
    from api.opencode_start_gate import identity, session_fence, store
    sid, rid, digest = identity(body)
    if sid != session.session_id:
        return rejected('Source question session does not match', 409)
    admission = 'library-quotes-' + str(rid)
    with session_lock(sid), session_fence('biggy', sid):
        fence = store('biggy')
        row = fence.observe('biggy', rid)
        if not row or row['session_id'] != sid or row['payload_digest'] != digest:
            return rejected('Source question reservation does not match', 409)
        if row['state'] != 'prepared':
            return rejected('Source question was already consumed; inspect saved history before sending again', 409)
        if getattr(session, 'active_stream_id', None) or getattr(session, 'pending_user_message', None) or getattr(session, 'is_streaming', False):
            return rejected('Finish the active response before requesting a source quotation', 409)
        fence.start_guarded('biggy', sid, rid, digest, admission)
        receipt = {'request_id': rid, 'target': target, 'backend': 'qualified_library_reader', 'model_used': None}
        try:
            payload, response_sha = reader(prompt)
            reply, citations = validate_qualified_reply(payload, target, prompt=prompt)
            receipt.update(response_sha256=response_sha, retrieval_route=payload.get('retrieval_route'), citations=citations)
        except Exception as exc:
            # Once claimed, an unavailable reader is a saved non-answer, never a
            # fallback to an ungrounded model or a second source read.
            reply, citations = _ABSTAIN, []
            receipt.update(fail_closed_reason=type(exc).__name__)
        stamp = time.time()
        assistant = {'role': 'assistant', 'content': reply, 'timestamp': stamp + .001,
                     'request_id': rid, 'document_route': True, 'answer_mode': 'source_quotations',
                     'model_used': None, 'backend': 'qualified_library_reader',
                     'citations': citations, 'rag_evidence': {'citations': citations},
                     'retrieval_receipt': receipt, 'suppress_speech': text_only,
                     'spoken_text': '' if text_only else reply}
        session.messages.extend([{'role': 'user', 'content': prompt, 'timestamp': stamp, 'request_id': rid}, assistant])
        if not str(getattr(session, 'title', '') or '').strip() or session.title in {'Untitled', 'New chat', 'New Chat'}:
            session.title = prompt[:64]
        try:
            session.save()
        except Exception:
            # The consumed fence remains held. No completion or retry is claimed.
            return rejected('Source result delivery is uncertain; check saved history before sending again', 503)
        fence.settle('biggy', rid, admission, verified=True)
        return sent({'session_id': sid, 'request_id': rid, 'stream_id': None,
                     'document_route': True, 'qualified_source_quotations': True,
                     'answer_mode': 'source_quotations', 'model_used': None,
                     'backend': 'qualified_library_reader', 'reply': reply,
                     'citations': citations, 'retrieval_receipt': receipt,
                     'suppress_speech': text_only, 'tts_server_handled': text_only,
                     'title': session.title, 'session': session.compact() | {'messages': session.messages}})
